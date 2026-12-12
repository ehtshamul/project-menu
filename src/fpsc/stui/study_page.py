"""Study material management: ingestion runs, flagged pages and the topic map."""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

import streamlit as st

from fpsc import config, db
from fpsc.ingest import cleaning, ocr, pipeline
from fpsc.rag import store
from fpsc.stui.common import notice, open_db, table

FLAGGED_HEADERS = ["Page", "Confidence", "Flags", "Preview"]
ACTIONS = ["Rescan folder", "Run OCR", "Build chunks"]


def _study_overview() -> str:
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


def _index_dashboard(conn) -> None:
    status = pipeline.index_status(conn)
    total = status["total"] or 1
    progress = status["indexed"] / total
    st.markdown("### Vector index")
    cols = st.columns(4)
    cols[0].metric("Total chunks", status["total"])
    cols[1].metric("Indexed", status["indexed"])
    cols[2].metric("Missing", status["missing"])
    cols[3].metric("Failed", status["failed"])
    st.progress(min(1.0, progress), text=f"{round(progress * 100, 1)}% indexed")
    st.caption(
        f"Last run: {status['last_run'] or 'never'} · "
        f"Last success: {status['last_success'] or 'never'}"
        + (f" · Orphan vectors: {status['orphans']}" if status["orphans"] else "")
    )
    if status["vector_error"]:
        st.error(f"Vector store error: {status['vector_error']}")
    if status["failed_ids"]:
        with st.expander(f"Failed chunks ({len(status['failed_ids'])})"):
            st.code(", ".join(status["failed_ids"][:200]))

    index_col, rebuild_col = st.columns(2)
    if index_col.button("Index missing chunks", type="primary", width="stretch"):
        _run_action("Index embeddings", None)
    with rebuild_col:
        confirm = st.checkbox("I understand the index is rebuilt from scratch (backup first)")
        if st.button("Rebuild complete index", width="stretch", disabled=not confirm):
            _rebuild_index()


def _rebuild_index() -> None:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    vector_dir = config.project_path("data", "vector_store")
    backup_dir = config.project_path("data", "backups") / f"vector-{stamp}"
    if vector_dir.exists():
        backup_dir.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(vector_dir, backup_dir)
        st.info(f"Vector store backed up to `{backup_dir}` before rebuilding.")
    conn = open_db()
    status = st.empty()
    try:
        store.reset()
        with st.spinner("Rebuilding the complete vector index..."):
            stats = pipeline.index_chunks(
                conn, limit=None, progress=lambda m: status.info(str(m))
            )
        st.success(f"Rebuilt index: {stats.indexed} chunk(s) indexed, {stats.failed} failed.")
        st.markdown(_study_overview())
    except Exception as exc:  # noqa: BLE001 - show the failure in the UI
        st.error(str(exc))
    finally:
        conn.close()


def _run_action(action: str, limit: int | None) -> None:
    conn = open_db()
    db.init_db(conn)
    status = st.empty()
    try:
        batch = int(limit) if limit else None
        with st.spinner(f"{action}..."):
            if action == "Rescan folder":
                pipeline.sync_pages(conn, progress=lambda m: status.info(str(m)))
            elif action == "Run OCR":
                pipeline.run_ocr(conn, limit=batch, progress=lambda m: status.info(str(m)))
            elif action == "Build chunks":
                pipeline.build_chunks(conn, progress=lambda m: status.info(str(m)))
            else:
                stats = pipeline.index_chunks(
                    conn, limit=batch, progress=lambda m: status.info(str(m))
                )
                for message in stats.messages:
                    st.warning(message)
        st.success("Done.")
        st.markdown(_study_overview())
    except Exception as exc:  # noqa: BLE001 - show the failure in the UI
        st.error(str(exc))
    finally:
        conn.close()


def _flagged_paths() -> list[str]:
    conn = open_db()
    try:
        rows = conn.execute(
            "SELECT rel_path FROM document_pages WHERE status='flagged' ORDER BY rel_path LIMIT 300"
        ).fetchall()
    finally:
        conn.close()
    return [r["rel_path"] for r in rows]


def _flagged_rows() -> list[list]:
    conn = open_db()
    try:
        rows = conn.execute(
            "SELECT rel_path, ocr_confidence, flags_json, substr(ocr_text, 1, 100) AS preview "
            "FROM document_pages WHERE status='flagged' ORDER BY rel_path LIMIT 200"
        ).fetchall()
    finally:
        conn.close()
    return [[r["rel_path"], r["ocr_confidence"], r["flags_json"], r["preview"]] for r in rows]


def _load_page(rel_path: str | None):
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
    try:
        image_path = Path(config.images_dir()) / rel_path
    except Exception:  # noqa: BLE001 - IMAGES_DIR may be unset
        image_path = None
    return row["ocr_text"] or "", str(image_path) if image_path and image_path.exists() else None


def _reprocess_page(rel_path: str | None, psm: int) -> None:
    if not rel_path:
        st.warning("Select a page first.")
        return
    conn = open_db()
    try:
        row = conn.execute(
            "SELECT * FROM document_pages WHERE rel_path=?", (rel_path,)
        ).fetchone()
        if not row:
            st.error("Page not found.")
            return
        path = Path(config.images_dir()) / rel_path
        version = (row["ocr_settings_version"] or 1) + int(psm) * 100
        with st.spinner(f"Running OCR with psm {psm}..."):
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
        st.success(
            f"Reprocessed with psm {psm}: confidence {result.confidence}, "
            f"flags {flags or 'none'}. Rebuild chunks to apply."
        )
    except Exception as exc:  # noqa: BLE001
        st.error(str(exc))
    finally:
        conn.close()


def _force_include(rel_path: str | None) -> None:
    if not rel_path:
        st.warning("Select a page first.")
        return
    conn = open_db()
    try:
        conn.execute(
            "UPDATE document_pages SET status='ocr_done' WHERE rel_path=? AND status='flagged'",
            (rel_path,),
        )
        conn.commit()
    finally:
        conn.close()
    st.success("Page force-included. Rebuild chunks to apply.")


def _topic_map_json() -> str:
    return json.dumps(config.topic_map() or {"mappings": []}, indent=2)


def _save_topic_map(text: str) -> None:
    try:
        data = json.loads(text)
        if not isinstance(data.get("mappings"), list):
            raise ValueError("missing a 'mappings' list")
    except Exception as exc:  # noqa: BLE001
        st.error(f"Invalid topic map JSON: {exc}")
        return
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
    st.success("Topic map saved. Rebuild chunks and embeddings to apply it.")


def render() -> None:
    st.title("Study Material")
    st.caption(
        "The source folder is read-only: nothing here modifies your scans. "
        "OCR results are cached by file hash so reruns are cheap."
    )
    st.markdown(_study_overview())

    action_col, limit_col, run_col = st.columns([2, 1, 1])
    action = action_col.selectbox("Action", ACTIONS)
    limit = limit_col.number_input("Batch limit (0 = all)", min_value=0, value=20, step=1)
    if run_col.button("Run", type="primary", width="stretch"):
        _run_action(action, limit or None)

    conn = open_db()
    try:
        _index_dashboard(conn)
    finally:
        conn.close()

    st.markdown("### Flagged pages")
    st.caption(
        "Low confidence, short or garbled pages are excluded from generation until reviewed."
    )
    flagged = _flagged_paths()
    if not flagged:
        st.info("No flagged pages - nothing to review.")
    else:
        table(_flagged_rows(), FLAGGED_HEADERS, width="stretch")
        selected = st.selectbox("Page", flagged)
        page_text, page_image = _load_page(selected)
        text_col, image_col = st.columns(2)
        with text_col:
            st.text_area("Extracted text", value=page_text, height=320, disabled=True)
        with image_col:
            if page_image:
                st.image(page_image, caption=selected)
            else:
                st.caption("Scan image not available (check IMAGES_DIR).")
        psm_col, reprocess_col, include_col = st.columns([1, 1, 1])
        psm = psm_col.selectbox("Tesseract PSM", [3, 4, 6, 11])
        if reprocess_col.button("Reprocess selected page", width="stretch"):
            _reprocess_page(selected, int(psm))
        if include_col.button("Force-include page", width="stretch"):
            _force_include(selected)

    with st.expander("Topic map (editable JSON)"):
        text = st.text_area("topic_map.json", value=_topic_map_json(), height=360)
        if st.button("Save topic map"):
            _save_topic_map(text)
