"""Resumable ingestion: sync pages, OCR with cache, clean, chunk and embed."""

from __future__ import annotations

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

from fpsc import config, db
from fpsc.ingest import chunking, cleaning, ocr, scanner

SUPPORTED_EXT = scanner.SUPPORTED_IMAGE_EXT | scanner.PDF_EXT


@dataclass
class IngestStats:
    synced: int = 0
    pending: int = 0
    ocr_done: int = 0
    cached: int = 0
    failed: int = 0
    flagged: int = 0
    chunks: int = 0
    indexed: int = 0
    messages: list[str] = field(default_factory=list)


def _page_number(name: str) -> int | None:
    match = re.search(r"(\d+)", Path(name).stem)
    return int(match.group(1)) if match else None


def _mapping_folder(rel: Path) -> str:
    parts = rel.parts
    return "/".join(parts[:2]) if len(parts) >= 3 else parts[0]


def _topic_ids(folder: str, topic_map: dict) -> list[str]:
    for record in topic_map.get("mappings", []):
        if record["folder"] == folder:
            return list(record.get("topics", []))
    return []


def sync_pages(conn, progress=None) -> IngestStats:
    """Discover files, upsert page rows, reset changed files, mark removed ones."""
    stats = IngestStats()
    images_dir = config.images_dir()
    topic_map = config.topic_map() or {}
    files = [
        path for path in images_dir.rglob("*")
        if path.is_file() and path.suffix.lower() in SUPPORTED_EXT
    ]
    by_folder: dict[str, list[Path]] = {}
    for path in files:
        by_folder.setdefault(_mapping_folder(path.relative_to(images_dir)), []).append(path)

    for folder, paths in by_folder.items():
        conn.execute(
            "INSERT INTO source_folders(rel_path, top_folder, topics_json, confirmed) "
            "VALUES(?,?,?,1) ON CONFLICT(rel_path) DO UPDATE SET topics_json=excluded.topics_json",
            (folder, folder.split("/")[0], json.dumps(_topic_ids(folder, topic_map))),
        )
    conn.commit()

    existing = {row["rel_path"]: row for row in conn.execute("SELECT * FROM document_pages")}
    seen: set[str] = set()
    for folder, paths in by_folder.items():
        ordered = sorted(
            paths,
            key=lambda p: (_page_number(p.name) is None, _page_number(p.name) or 0, p.name.lower()),
        )
        for order, path in enumerate(ordered):
            rel = path.relative_to(images_dir).as_posix()
            seen.add(rel)
            stat = path.stat()
            page_number = _page_number(path.name)
            row = existing.get(rel)
            if row and row["file_size"] == stat.st_size and abs((row["file_mtime"] or 0) - stat.st_mtime) < 1:
                conn.execute(
                    "UPDATE document_pages SET order_index=?, page_number=?, book=? WHERE id=?",
                    (order, page_number, path.parent.name, row["id"]),
                )
                continue
            if row:
                old_ids = [
                    r["vector_id"] for r in conn.execute(
                        "SELECT vector_id FROM chunks WHERE page_id=?", (row["id"],)
                    ) if r["vector_id"]
                ]
                conn.execute("DELETE FROM chunks WHERE page_id=?", (row["id"],))
                if old_ids:
                    from fpsc.rag import store

                    store.delete_ids(old_ids)
            digest = ocr.file_sha256(path)
            conn.execute(
                "INSERT INTO document_pages(source_folder_id, rel_path, book, page_number, "
                "order_index, file_hash, file_size, file_mtime, flags_json, status) "
                "VALUES((SELECT id FROM source_folders WHERE rel_path=?),?,?,?,?,?,?,?, '[]', 'pending') "
                "ON CONFLICT(rel_path) DO UPDATE SET file_hash=excluded.file_hash, "
                "file_size=excluded.file_size, file_mtime=excluded.file_mtime, "
                "order_index=excluded.order_index, page_number=excluded.page_number, "
                "book=excluded.book, status='pending', ocr_text=NULL, ocr_confidence=NULL, "
                "flags_json='[]', updated_at=NULL",
                (folder, rel, path.parent.name, page_number, order, digest, stat.st_size, stat.st_mtime),
            )
            stats.synced += 1
            conn.commit()
    missing = [rel for rel in existing if rel not in seen]
    for rel in missing:
        conn.execute("UPDATE document_pages SET status='missing' WHERE rel_path=?", (rel,))
    conn.commit()
    if progress:
        progress(f"Synced {stats.synced} new/changed page(s); {len(missing)} missing.")
    return stats


def extract_pdf(path: Path, settings_version: int) -> ocr.OCRResult:
    """Text layer first, OCR only pages without usable text."""
    import pymupdf
    import pytesseract
    from PIL import Image
    from pytesseract import Output

    from fpsc.ingest.ocr import text_from_data

    doc = pymupdf.open(path)
    texts, confidences = [], []
    try:
        for page in doc:
            text = page.get_text("text").strip()
            if len(text) >= 40:
                texts.append(text)
                confidences.append(100.0)
                continue
            pix = page.get_pixmap(dpi=int(config.settings().get("ocr", {}).get("dpi", 300)))
            image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            data = pytesseract.image_to_data(image, output_type=Output.DICT)
            texts.append(text_from_data(data))
            values = [float(c) for c in data.get("conf", []) if str(c).strip() not in ("", "-1") and float(c) >= 0]
            confidences.append(sum(values) / len(values) if values else 0.0)
    finally:
        doc.close()
    text = "\n\n".join(texts)
    confidence = round(sum(confidences) / len(confidences), 1) if confidences else 0.0
    return ocr.OCRResult(
        text=text, confidence=confidence, word_count=len(text.split()),
        settings_version=settings_version, source_hash=ocr.file_sha256(path),
    )


def run_ocr(conn, *, workers: int | None = None, limit: int | None = None,
            progress=None) -> IngestStats:
    stats = IngestStats()
    ocr_cfg = config.settings().get("ocr", {})
    version = int(ocr_cfg.get("settings_version", 1))
    workers = workers or int(ocr_cfg.get("workers", 4))
    rows = conn.execute(
        "SELECT * FROM document_pages WHERE status IN ('pending','failed') ORDER BY id"
    ).fetchall()
    if limit:
        rows = rows[:limit]
    stats.pending = len(rows)
    if not rows:
        return stats
    images_dir = config.images_dir()

    def work(row):
        path = images_dir / row["rel_path"]
        cached = ocr.load_cached(row["file_hash"], version)
        if cached:
            return row, cached, True
        if path.suffix.lower() in scanner.PDF_EXT:
            result = extract_pdf(path, version)
        else:
            result = ocr.ocr_image(path, settings_version=version, source_hash=row["file_hash"])
        ocr.save_cached(result)
        return row, result, False

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(work, row): row for row in rows}
        for done, future in enumerate(as_completed(futures), 1):
            row = futures[future]
            try:
                _, result, was_cached = future.result()
                text = cleaning.clean_text(result.text)
                flags = cleaning.quality_flags(
                    text, result.confidence,
                    min_confidence=float(ocr_cfg.get("flag_confidence_below", 60)),
                    min_chars=int(ocr_cfg.get("flag_min_chars", 80)),
                )
                conn.execute(
                    "UPDATE document_pages SET ocr_text=?, ocr_confidence=?, ocr_settings_version=?, "
                    "flags_json=?, status=?, updated_at=? WHERE id=?",
                    (text, result.confidence, result.settings_version, json.dumps(flags),
                     "flagged" if flags else "ocr_done", db.now_iso(), row["id"]),
                )
                conn.commit()
                stats.ocr_done += 1
                stats.cached += int(was_cached)
                stats.flagged += int(bool(flags))
            except Exception as exc:  # noqa: BLE001 - one bad page must not stop the batch
                conn.execute(
                    "UPDATE document_pages SET status='failed', flags_json=?, updated_at=? WHERE id=?",
                    (json.dumps([f"error: {exc}"]), db.now_iso(), row["id"]),
                )
                conn.commit()
                stats.failed += 1
            if progress and done % 25 == 0:
                progress(f"OCR {done}/{len(rows)} (failed: {stats.failed})")
    if progress:
        progress(f"OCR finished: {stats.ocr_done} pages, {stats.cached} from cache, {stats.failed} failed.")
    return stats


def build_chunks(conn, progress=None) -> IngestStats:
    stats = IngestStats()
    rag_cfg = config.settings().get("rag", {})
    size = int(rag_cfg.get("chunk_size", 1200))
    overlap = int(rag_cfg.get("chunk_overlap", 150))
    rows = conn.execute(
        "SELECT p.id, p.ocr_text, p.ocr_confidence, sf.topics_json FROM document_pages p "
        "LEFT JOIN source_folders sf ON sf.id=p.source_folder_id "
        "WHERE p.ocr_text IS NOT NULL AND p.status = 'ocr_done' "
        "AND NOT EXISTS (SELECT 1 FROM chunks c WHERE c.page_id=p.id)"
    ).fetchall()
    for row in rows:
        pieces = chunking.chunk_text(row["ocr_text"], size, overlap)
        conn.executemany(
            "INSERT INTO chunks(page_id, chunk_index, text, topics_json, ocr_confidence, vector_id) "
            "VALUES(?,?,?,?,?,?)",
            [(row["id"], piece.index, piece.text, row["topics_json"] or "[]",
              row["ocr_confidence"], f"page{row['id']}-chunk{piece.index}") for piece in pieces],
        )
        stats.chunks += len(pieces)
    conn.commit()
    if progress:
        progress(f"Built {stats.chunks} chunk(s) from {len(rows)} page(s).")
    return stats


def index_chunks(conn, *, limit: int | None = None, progress=None) -> IngestStats:
    import json as _json
    import time

    from fpsc.rag import store

    settings = config.settings().get("indexing") or {}
    retries = max(1, int(settings.get("max_retries", 3)))
    stats = IngestStats()
    rows = conn.execute(
        "SELECT c.vector_id, c.text, c.ocr_confidence, c.topics_json, p.id AS page_id, "
        "p.rel_path, p.page_number FROM chunks c JOIN document_pages p ON p.id=c.page_id "
        "WHERE c.vector_id IS NOT NULL"
    ).fetchall()
    existing = store.existing_ids()
    todo = [row for row in rows if row["vector_id"] not in existing]
    if limit:
        todo = todo[:limit]
    payload = []
    for row in todo:
        topics = _json.loads(row["topics_json"] or "[]")
        payload.append({
            "id": row["vector_id"],
            "text": row["text"],
            "metadata": {
                "page_id": row["page_id"],
                "rel_path": row["rel_path"],
                "folder": "/".join(row["rel_path"].split("/")[:2]),
                "topic_primary": topics[0] if topics else "unassigned",
                "topics": ",".join(topics),
                "page_number": row["page_number"] or 0,
                "ocr_confidence": float(row["ocr_confidence"] or 0),
            },
        })
    failed: list[str] = []
    for start in range(0, len(payload), 64):
        batch = payload[start:start + 64]
        for attempt in range(1, retries + 1):
            try:
                store.upsert_chunks(batch)
                stats.indexed += len(batch)
                break
            except Exception as exc:  # noqa: BLE001 - retry, then record the batch
                if attempt == retries:
                    failed.extend(item["id"] for item in batch)
                    stats.messages.append(
                        f"Batch at {start} failed after {retries} attempts: {exc}"
                    )
                else:
                    time.sleep(min(2 ** attempt, 30))
        if progress:
            progress(f"Indexed {stats.indexed}/{len(payload)} chunk(s)...")
    stats.failed = len(failed)
    conn.execute(
        "INSERT INTO meta(key, value) VALUES('index_failed_ids', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (_json.dumps(failed),),
    )
    conn.execute(
        "INSERT INTO meta(key, value) VALUES('index_last_run', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (db.now_iso(),),
    )
    if not failed:
        conn.execute(
            "INSERT INTO meta(key, value) VALUES('index_last_success', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (db.now_iso(),),
        )
    conn.commit()
    if progress:
        progress(
            f"Indexed {stats.indexed} chunk(s)"
            + (f", {stats.failed} failed." if stats.failed else ".")
        )
    return stats


def index_status(conn) -> dict:
    """Integrity snapshot of the vector index for the dashboard."""
    import json as _json

    from fpsc.rag import store

    total = conn.execute(
        "SELECT COUNT(*) AS n FROM chunks WHERE vector_id IS NOT NULL"
    ).fetchone()["n"]
    try:
        existing = store.existing_ids()
        vector_error = ""
    except Exception as exc:  # noqa: BLE001 - the store may not exist yet
        existing = set()
        vector_error = str(exc)
    db_ids = {
        row["vector_id"] for row in conn.execute(
            "SELECT vector_id FROM chunks WHERE vector_id IS NOT NULL"
        )
    }
    indexed = len(db_ids & existing)
    failed = _json.loads(db.get_meta(conn, "index_failed_ids", "[]") or "[]")
    return {
        "total": total,
        "indexed": indexed,
        "missing": max(0, total - indexed),
        "failed": len(failed),
        "failed_ids": failed,
        "orphans": len(existing - db_ids),
        "last_run": db.get_meta(conn, "index_last_run"),
        "last_success": db.get_meta(conn, "index_last_success"),
        "vector_error": vector_error,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ingest Images-by-Topic into the RAG store.")
    parser.add_argument("--limit", type=int, default=None, help="Max pages to OCR this run")
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--skip-ocr", action="store_true")
    parser.add_argument("--skip-index", action="store_true")
    args = parser.parse_args(argv)
    conn = db.connect()
    db.init_db(conn)

    def progress(message: str) -> None:
        print(message, flush=True)

    sync_pages(conn, progress)
    if not args.skip_ocr:
        run_ocr(conn, workers=args.workers, limit=args.limit, progress=progress)
    build_chunks(conn, progress)
    if not args.skip_index:
        index_chunks(conn, progress=progress)
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
