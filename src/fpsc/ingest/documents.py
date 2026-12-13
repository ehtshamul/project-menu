"""Per-user document uploads: storage, validation, page extraction and indexing."""

from __future__ import annotations

import hashlib
import json
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fpsc import config, db
from fpsc.ingest import chunking, cleaning, ocr

SUPPORTED = {".pdf", ".jpg", ".jpeg", ".png", ".txt"}
MAGIC = {".pdf": (b"%PDF",), ".png": (b"\x89PNG",), ".jpg": (b"\xff\xd8",), ".jpeg": (b"\xff\xd8",)}


class DocumentError(ValueError):
    """User-facing upload/processing error."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _settings() -> dict:
    return config.settings().get("uploads") or {}


def max_bytes() -> int:
    return int(_settings().get("max_file_mb", 100)) * 1024 * 1024


def max_pages() -> int:
    return int(_settings().get("max_pages", 500))


def documents_root(user_id: int) -> Path:
    return config.project_path("data", "users", str(user_id), "documents")


def document_dir(user_id: int, document_id: str) -> Path:
    return documents_root(user_id) / document_id


def uploaded_page_path(rel_path: str) -> Path:
    path = Path(rel_path)
    return path if path.is_absolute() else config.project_path() / path


def _new_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"DOC-{stamp}-{uuid.uuid4().hex[:4]}"


def _check_signature(ext: str, data: bytes) -> None:
    if ext == ".txt":
        for encoding in ("utf-8", "latin-1"):
            try:
                data[:4096].decode(encoding)
                return
            except UnicodeDecodeError:
                continue
        raise DocumentError("This file is not readable as text.")
    if not data.startswith(MAGIC.get(ext, (b"",))[0]):
        raise DocumentError(f"The file content does not look like a valid {ext} file.")


# -- document records ---------------------------------------------------------
def create_document(conn, user_id: int, filename: str, data: bytes,
                    title: str | None = None) -> dict:
    ext = Path(filename or "").suffix.lower()
    if ext not in SUPPORTED:
        raise DocumentError(f"Unsupported file type '{ext}'. Allowed: PDF, JPG, PNG, TXT.")
    if not data:
        raise DocumentError("The file is empty.")
    if len(data) > max_bytes():
        raise DocumentError(f"File is larger than {max_bytes() // (1024 * 1024)} MB.")
    _check_signature(ext, data)

    document_id = _new_id()
    folder = document_dir(user_id, document_id)
    folder.mkdir(parents=True, exist_ok=True)
    stored = folder / f"original{ext}"
    stored.write_bytes(data)
    rel = stored.relative_to(config.project_path()).as_posix()
    conn.execute(
        "INSERT INTO documents(id, user_id, title, original_name, mime, stored_path, "
        "file_hash, size_bytes, status, updated_at) VALUES(?,?,?,?,?,?,?,?, 'uploaded', ?)",
        (document_id, user_id, (title or Path(filename).stem or "Untitled").strip(),
         filename, ext, rel, hashlib.sha256(data).hexdigest(), len(data), _now()),
    )
    conn.commit()
    return get_document(conn, document_id, user_id)


def get_document(conn, document_id: str, user_id: int | None = None) -> dict | None:
    query = "SELECT * FROM documents WHERE id=?"
    params: list = [document_id]
    if user_id is not None:
        query += " AND user_id=?"
        params.append(user_id)
    row = conn.execute(query, params).fetchone()
    return dict(row) if row else None


def list_documents(conn, user_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM documents WHERE user_id=? ORDER BY created_at DESC", (user_id,)
    ).fetchall()
    return [dict(row) for row in rows]


def document_pages(conn, document_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM document_pages WHERE document_id=? ORDER BY order_index", (document_id,)
    ).fetchall()
    return [dict(row) for row in rows]


def delete_document(conn, document_id: str, user_id: int) -> bool:
    doc = get_document(conn, document_id, user_id)
    if not doc:
        return False
    from fpsc.rag import store

    ids = [
        row["vector_id"] for row in conn.execute(
            "SELECT c.vector_id FROM chunks c JOIN document_pages p ON p.id=c.page_id "
            "WHERE p.document_id=? AND c.vector_id IS NOT NULL", (document_id,)
        ) if row["vector_id"]
    ]
    if ids:
        try:
            store.user_collection(user_id).delete(ids=ids)
        except Exception:  # noqa: BLE001 - index may not exist yet
            pass
    conn.execute(
        "DELETE FROM chunks WHERE page_id IN (SELECT id FROM document_pages WHERE document_id=?)",
        (document_id,),
    )
    conn.execute("DELETE FROM document_pages WHERE document_id=?", (document_id,))
    conn.execute("DELETE FROM documents WHERE id=?", (document_id,))
    conn.commit()
    shutil.rmtree(document_dir(user_id, document_id), ignore_errors=True)
    return True


# -- page extraction ----------------------------------------------------------
def _flags(text: str, confidence: float) -> list[str]:
    ocr_cfg = config.settings().get("ocr", {})
    return cleaning.quality_flags(
        text, confidence,
        min_confidence=float(ocr_cfg.get("flag_confidence_below", 60)),
        min_chars=int(ocr_cfg.get("flag_min_chars", 80)),
    )


def _insert_page(conn, doc: dict, index: int, rel_path: str, file_hash: str,
                 text: str, confidence: float) -> None:
    flags = _flags(text, confidence)
    path = uploaded_page_path(rel_path)
    stat = path.stat() if path.exists() else None
    conn.execute(
        "INSERT INTO document_pages(document_id, rel_path, book, page_number, order_index, "
        "file_hash, file_size, file_mtime, ocr_text, ocr_confidence, ocr_settings_version, "
        "flags_json, status, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (doc["id"], rel_path, doc["title"], index + 1, index, file_hash,
         stat.st_size if stat else 0, stat.st_mtime if stat else 0, text, confidence,
         int((config.settings().get("ocr") or {}).get("settings_version", 1)),
         json.dumps(flags), "flagged" if flags else "ocr_done", _now()),
    )


def _process_txt(conn, doc: dict, folder: Path, progress) -> None:
    text = (folder / Path(doc["stored_path"]).name).read_text(encoding="utf-8", errors="replace")
    pages_dir = folder / "pages"
    pages_dir.mkdir(exist_ok=True)
    pieces = chunking.chunk_text(text, size=3000, overlap=0)
    for index, piece in enumerate(pieces):
        path = pages_dir / f"{index + 1:04d}.txt"
        path.write_text(piece.text, encoding="utf-8")
        rel = path.relative_to(config.project_path()).as_posix()
        _insert_page(conn, doc, index, rel, hashlib.sha256(piece.text.encode()).hexdigest(),
                     piece.text, 100.0)
        conn.commit()
        if progress:
            progress(f"{doc['title']}: page {index + 1}/{len(pieces)}")


def _process_image(conn, doc: dict, folder: Path, progress) -> None:
    original = Path(doc["stored_path"])
    path = uploaded_page_path(original.as_posix())
    result = ocr.ocr_image(path, source_hash=doc["file_hash"])
    text = cleaning.clean_text(result.text)
    _insert_page(conn, doc, 0, original.as_posix(), doc["file_hash"], text, result.confidence)
    conn.commit()
    if progress:
        progress(f"{doc['title']}: OCR confidence {result.confidence}")


def _process_pdf(conn, doc: dict, folder: Path, progress) -> None:
    import pymupdf

    original = uploaded_page_path(doc["stored_path"])
    pages_dir = folder / "pages"
    pages_dir.mkdir(exist_ok=True)
    pdf = pymupdf.open(original)
    try:
        if len(pdf) > max_pages():
            raise DocumentError(f"PDF has more than {max_pages()} pages.")
        for index, page in enumerate(pdf):
            text = page.get_text("text").strip()
            image_path = pages_dir / f"{index + 1:04d}.png"
            if not image_path.exists():
                page.get_pixmap(dpi=200).save(str(image_path))
            rel = image_path.relative_to(config.project_path()).as_posix()
            page_hash = hashlib.sha256(image_path.read_bytes()).hexdigest()
            if len(text) >= 40:
                cleaned, confidence = cleaning.clean_text(text), 100.0
            else:
                result = ocr.ocr_image(image_path, source_hash=page_hash)
                cleaned, confidence = cleaning.clean_text(result.text), result.confidence
            _insert_page(conn, doc, index, rel, page_hash, cleaned, confidence)
            conn.commit()
            if progress:
                progress(f"{doc['title']}: page {index + 1}/{len(pdf)}")
    finally:
        pdf.close()


def _build_chunks(conn, document_id: str) -> int:
    rag_cfg = config.settings().get("rag", {})
    size = int(rag_cfg.get("chunk_size", 1200))
    overlap = int(rag_cfg.get("chunk_overlap", 150))
    total = 0
    for page in document_pages(conn, document_id):
        if not page["ocr_text"]:
            continue
        exists = conn.execute("SELECT 1 FROM chunks WHERE page_id=? LIMIT 1", (page["id"],)).fetchone()
        if exists:
            continue
        pieces = chunking.chunk_text(page["ocr_text"], size, overlap)
        conn.executemany(
            "INSERT INTO chunks(page_id, chunk_index, text, topics_json, ocr_confidence, vector_id) "
            "VALUES(?,?,?,?,?,?)",
            [(page["id"], piece.index, piece.text, "[]", page["ocr_confidence"],
              f"doc{document_id}-p{page['id']}-c{piece.index}") for piece in pieces],
        )
        total += len(pieces)
    conn.commit()
    return total


def process_document(conn, document_id: str, user_id: int, progress=None) -> dict:
    doc = get_document(conn, document_id, user_id)
    if not doc:
        raise DocumentError("Document not found.")
    folder = document_dir(user_id, document_id)
    conn.execute("UPDATE documents SET status='processing', error=NULL WHERE id=?", (document_id,))
    conn.commit()
    try:
        old_ids = [
            row["vector_id"] for row in conn.execute(
                "SELECT c.vector_id FROM chunks c JOIN document_pages p ON p.id=c.page_id "
                "WHERE p.document_id=? AND c.vector_id IS NOT NULL", (document_id,)
            ) if row["vector_id"]
        ]
        if old_ids:
            try:
                from fpsc.rag import store

                store.user_collection(user_id).delete(ids=old_ids)
            except Exception:  # noqa: BLE001 - index may not exist yet
                pass
        conn.execute("DELETE FROM chunks WHERE page_id IN "
                     "(SELECT id FROM document_pages WHERE document_id=?)", (document_id,))
        conn.execute("DELETE FROM document_pages WHERE document_id=?", (document_id,))
        conn.commit()
        ext = Path(doc["stored_path"]).suffix.lower()
        if ext == ".txt":
            _process_txt(conn, doc, folder, progress)
        elif ext == ".pdf":
            _process_pdf(conn, doc, folder, progress)
        else:
            _process_image(conn, doc, folder, progress)
        chunks = _build_chunks(conn, document_id)
        conn.execute(
            "UPDATE documents SET status='ready', pages=(SELECT COUNT(*) FROM document_pages "
            "WHERE document_id=?), chunks=?, updated_at=? WHERE id=?",
            (document_id, chunks, _now(), document_id),
        )
        conn.commit()
        from fpsc.ingest import document_topics

        document_topics.extract_topics(conn, document_id)
        return get_document(conn, document_id, user_id)
    except Exception as exc:
        conn.execute(
            "UPDATE documents SET status='failed', error=?, updated_at=? WHERE id=?",
            (str(exc)[:500], _now(), document_id),
        )
        conn.commit()
        raise


def index_document(conn, document_id: str, user_id: int, progress=None) -> int:
    from fpsc.rag import store

    collection = store.user_collection(user_id)
    rows = conn.execute(
        "SELECT c.vector_id, c.text, c.ocr_confidence, p.id AS page_id, p.page_number, p.rel_path "
        "FROM chunks c JOIN document_pages p ON p.id=c.page_id WHERE p.document_id=?",
        (document_id,),
    ).fetchall()
    existing = set(collection.get(include=[])["ids"]) if collection.count() else set()
    payload = [
        {
            "id": row["vector_id"],
            "text": row["text"],
            "metadata": {
                "user_id": user_id, "document_id": document_id,
                "page_id": row["page_id"], "page_number": row["page_number"] or 0,
                "rel_path": row["rel_path"],
                "ocr_confidence": float(row["ocr_confidence"] or 0),
            },
        }
        for row in rows if row["vector_id"] and row["vector_id"] not in existing
    ]
    indexed = store.upsert_into(collection, payload) if payload else 0
    if progress:
        progress(f"Indexed {indexed} chunk(s) for {document_id}")
    return indexed


def search_documents(conn, user_id: int, query: str, k: int = 8,
                     document_id: str | None = None,
                     page_start: int | None = None,
                     page_end: int | None = None) -> list[dict]:
    from fpsc.rag import store

    collection = store.user_collection(user_id)
    total = collection.count()
    if total == 0 or not query.strip():
        return []
    conditions = []
    if document_id:
        conditions.append({"document_id": document_id})
    if page_start is not None and page_end is not None:
        conditions.append({"page_number": {"$gte": int(page_start)}})
        conditions.append({"page_number": {"$lte": int(page_end)}})
    where = None
    if len(conditions) == 1:
        where = conditions[0]
    elif conditions:
        where = {"$and": conditions}
    result = collection.query(
        query_texts=[query], n_results=min(k, total), where=where,
        include=["documents", "metadatas", "distances"],
    )
    return [
        {"text": text, "metadata": meta, "distance": dist}
        for text, meta, dist in zip(
            result["documents"][0], result["metadatas"][0], result["distances"][0]
        )
    ]
