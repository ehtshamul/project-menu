"""Study material management: ingestion runs, flagged pages, topic map."""

from __future__ import annotations

import json
from pathlib import Path

import gradio as gr

from fpsc import config, db
from fpsc.ingest import cleaning, ocr, pipeline
from fpsc.rag import store
from fpsc.ui.common import notice, open_db

FLAGGED_HEADERS = ["Page", "Confidence", "Flags", "Preview"]
ACTIONS = ["Rescan folder", "Run OCR", "Build chunks", "Index embeddings"]


def study_overview() -> str:
    conn = open_db()
    try:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS n FROM document_pages GROUP BY status"
        ).fetchall()
        chunks = conn.execute("SELECT COUNT(*) AS n FROM chunks").fetchone()["n"]
        try:
            vectors = store.count()
        except Exception as exc:  # noqa: BLE001
            vectors = f"error ({exc})"
    finally:
        conn.close()
    status = " · ".join(f"{r['status']}: {r['n']}" for r in rows) or "no pages yet"
    return f"**Pages:** {status}  \n**Chunks:** {chunks} · **Vectors:** {vectors}"


def run_action(action, limit, progress=gr.Progress()):
    conn = open_db()
    db.init_db(conn)
    try:
        batch = int(limit) if limit else None
        if action == "Rescan folder":
            pipeline.sync_pages(conn, progress=lambda m: progress(0.2, desc=m))
        elif action == "Run OCR":
            pipeline.run_ocr(conn, limit=batch, progress=lambda m: progress(0.5, desc=m))
        elif action == "Build chunks":
            pipeline.build_chunks(conn, progress=lambda m: progress(0.5, desc=m))
        else:
            pipeline.index_chunks(conn, limit=batch, progress=lambda m: progress(0.5, desc=m))
        return study_overview()
    except Exception as exc:  # noqa: BLE001 - show the failure in the UI
        return notice("error", str(exc))
    finally:
        conn.close()


def flagged_paths() -> list[str]:
    conn = open_db()
    try:
        rows = conn.execute(
            "SELECT rel_path FROM document_pages WHERE status='flagged' ORDER BY rel_path LIMIT 300"
        ).fetchall()
    finally:
        conn.close()
    return [r["rel_path"] for r in rows]


def flagged_rows() -> list[list]:
    conn = open_db()
    try:
        rows = conn.execute(
            "SELECT rel_path, ocr_confidence, flags_json, substr(ocr_text, 1, 100) AS preview "
            "FROM document_pages WHERE status='flagged' ORDER BY rel_path LIMIT 200"
        ).fetchall()
    finally:
        conn.close()
    return [[r["rel_path"], r["ocr_confidence"], r["flags_json"], r["preview"]] for r in rows]


def load_page(rel_path: str | None):
    if not rel_path:
        return "", None
    conn = open_db()
    try:
        row = conn.execute(
            "SELECT * FROM document_pages WHERE rel_path=?", (rel_path,)
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return "", None
    image_path = Path(config.images_dir()) / rel_path
    return row["ocr_text"] or "", str(image_path) if image_path.exists() else None


def reprocess_page(rel_path: str | None, psm: int) -> str:
    if not rel_path:
        return notice("warn", "Select a page first.")
    conn = open_db()
    try:
        row = conn.execute(
            "SELECT * FROM document_pages WHERE rel_path=?", (rel_path,)
        ).fetchone()
        if not row:
            return notice("error", "Page not found.")
        path = Path(config.images_dir()) / rel_path
        version = (row["ocr_settings_version"] or 1) + int(psm) * 100
        result = ocr.ocr_image(
            path, psm=int(psm), settings_version=version, source_hash=row["file_hash"]
        )
        ocr.save_cached(result)
        text = cleaning.clean_text(result.text)
        ocr_cfg = config.settings().get("ocr", {})
        flags = cleaning.quality_flags(
            text, result.confidence,
            min_confidence=float(ocr_cfg.get("flag_confidence_below", 60)),
            min_chars=int(ocr_cfg.get("flag_min_chars", 80)),
        )
        conn.execute(
            "UPDATE document_pages SET ocr_text=?, ocr_confidence=?, ocr_settings_version=?, "
            "flags_json=?, status=?, updated_at=? WHERE id=?",
            (text, result.confidence, version, json.dumps(flags),
             "flagged" if flags else "ocr_done", db.now_iso(), row["id"]),
        )
        conn.commit()
        return notice(
            "ok", f"Reprocessed with psm {psm}: confidence {result.confidence}, "
                  f"flags {flags or 'none'}. Rebuild chunks to apply."
        )
    except Exception as exc:  # noqa: BLE001
        return notice("error", str(exc))
    finally:
        conn.close()


def force_include(rel_path: str | None) -> str:
    if not rel_path:
        return notice("warn", "Select a page first.")
    conn = open_db()
    try:
        conn.execute(
            "UPDATE document_pages SET status='ocr_done' WHERE rel_path=? AND status='flagged'",
            (rel_path,),
        )
        conn.commit()
    finally:
        conn.close()
    return notice("ok", "Page force-included. Rebuild chunks to apply.")


def topic_map_json() -> str:
    return json.dumps(config.topic_map() or {"mappings": []}, indent=2)


def save_topic_map(text: str) -> str:
    try:
        data = json.loads(text)
        if not isinstance(data.get("mappings"), list):
            raise ValueError("missing a 'mappings' list")
    except Exception as exc:  # noqa: BLE001
        return notice("error", f"Invalid topic map JSON: {exc}")
    path = config.CONFIG_DIR / "topic_map.json"
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    conn = open_db()
    try:
        db.import_topic_map(conn, data)
        for record in data["mappings"]:
            conn.execute(
                "UPDATE source_folders SET topics_json=? WHERE rel_path=?",
                (json.dumps(record.get("topics", [])), record["folder"]),
            )
        conn.commit()
    finally:
        conn.close()
    return notice("ok", "Topic map saved. Rebuild chunks and embeddings to apply it.")


def build_study_tab() -> None:
    with gr.Tab("Study Material"):
        gr.Markdown(
            "## Images-by-Topic\n"
            "The source folder is read-only: nothing here modifies your scans. "
            "OCR results are cached by file hash so reruns are cheap."
        )
        overview = gr.Markdown(study_overview())
        with gr.Row():
            action = gr.Radio(ACTIONS, value="Rescan folder", label="Action")
            limit = gr.Number(label="Batch limit (blank = all)", value=20, precision=0)
            run_btn = gr.Button("Run", variant="primary")
        run_btn.click(run_action, [action, limit], overview, show_progress="full")

        gr.Markdown("### Flagged pages\nLow confidence, short or garbled pages are excluded from generation until reviewed.")
        with gr.Row():
            refresh = gr.Button("Refresh")
            page_dd = gr.Dropdown(label="Page", choices=flagged_paths(), value=None, scale=2)
            load_btn = gr.Button("Load page")
        table = gr.Dataframe(headers=FLAGGED_HEADERS, value=flagged_rows(), interactive=False)
        with gr.Row():
            page_text = gr.Textbox(label="Extracted text", lines=12)
            page_image = gr.Image(label="Scan", type="filepath", height=480)
        with gr.Row():
            psm = gr.Dropdown([3, 4, 6, 11], value=3, label="Tesseract PSM")
            reprocess_btn = gr.Button("Reprocess selected page")
            include_btn = gr.Button("Force-include page")
        page_status = gr.Markdown()

        refresh.click(lambda: (flagged_rows(), gr.update(choices=flagged_paths())),
                      None, [table, page_dd])
        load_btn.click(load_page, page_dd, [page_text, page_image])
        reprocess_btn.click(reprocess_page, [page_dd, psm], page_status)
        include_btn.click(force_include, page_dd, page_status)

        with gr.Accordion("Topic map (editable JSON)", open=False):
            topic_text = gr.Textbox(value=topic_map_json(), lines=16, max_lines=30)
            save_btn = gr.Button("Save topic map")
            topic_status = gr.Markdown()
            save_btn.click(save_topic_map, topic_text, topic_status)
