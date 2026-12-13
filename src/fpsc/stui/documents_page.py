"""My Documents: upload, process, view, search and delete personal study material."""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from fpsc import db
from fpsc.ingest import document_topics, documents
from fpsc.stui.common import flash, job_owner, open_db, show_flash, table, user_id
from fpsc.ui import jobs

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}
ACCEPTED = ["pdf", "jpg", "jpeg", "png", "txt"]
DOC_HEADERS = ["ID", "Title", "Pages", "Chunks", "Status", "Created"]


def _uid() -> int:
    uid = user_id()
    if uid is None:
        st.error("Please sign in first.")
        st.stop()
    return uid


def _process_worker(document_ids: list[str], uid: int):
    def work(progress):
        conn = db.connect()
        try:
            processed = 0
            for position, document_id in enumerate(document_ids, start=1):
                doc = documents.get_document(conn, document_id, uid)
                if not doc:
                    continue
                progress(f"Processing {doc['title']} ({position}/{len(document_ids)})...")
                documents.process_document(conn, document_id, uid, progress=progress)
                documents.index_document(conn, document_id, uid, progress=progress)
                processed += 1
            return {
                "kind": "document",
                "message": f"{processed} document(s) processed and indexed.",
                "status": "done",
            }
        finally:
            conn.close()

    return work


@st.fragment(run_every=2)
def _job_poller() -> None:
    owner = job_owner()
    job = jobs.current(owner)
    if job is None or job.kind != "document":
        return
    if job.status == "running":
        st.info(f"⏳ {job.message}")
        if st.button("Cancel processing", key="cancel-doc-job"):
            jobs.request_cancel(owner)
            st.rerun()
        return
    flash("ok" if job.status == "done" else "error", job.message)
    jobs.consume(owner)
    st.rerun(scope="app")


def _document_rows(conn, uid: int) -> list[list]:
    return [
        [d["id"], d["title"], d["pages"], d["chunks"], d["status"], (d["created_at"] or "")[:16]]
        for d in documents.list_documents(conn, uid)
    ]


def _upload_section(uid: int) -> None:
    st.markdown("### Upload study material")
    st.caption("PDF, JPG, PNG or TXT. Files are processed page by page, OCR'd when needed, "
               "and indexed only for your account.")
    files = st.file_uploader(
        "Choose files", type=ACCEPTED, accept_multiple_files=True, key="doc-uploader"
    )
    if st.button("Upload and process", type="primary", disabled=not files):
        conn = open_db()
        created, errors = [], []
        try:
            for uploaded in files or []:
                try:
                    doc = documents.create_document(conn, uid, uploaded.name, uploaded.read())
                    created.append(doc["id"])
                except documents.DocumentError as exc:
                    errors.append(f"{uploaded.name}: {exc}")
        finally:
            conn.close()
        for error in errors:
            st.error(error)
        if created:
            jobs.start(_process_worker(created, uid), kind="document", owner=job_owner())
            st.rerun()


def _viewer_section(conn, uid: int) -> None:
    docs = documents.list_documents(conn, uid)
    if not docs:
        return
    st.markdown("### View a document")
    by_id = {d["id"]: d for d in docs}
    document_id = st.selectbox(
        "Document", list(by_id), format_func=lambda key: by_id[key]["title"], key="view-doc"
    )
    pages = documents.document_pages(conn, document_id)
    if not pages:
        st.caption("No pages yet - the document may still be processing.")
        return
    page_number = st.selectbox(
        "Page", [p["page_number"] for p in pages],
        format_func=lambda n: f"Page {n}", key="view-page",
    )
    page = pages[int(page_number) - 1]
    image_column, text_column = st.columns([1, 1])
    path = documents.uploaded_page_path(page["rel_path"])
    if path.suffix.lower() in IMAGE_SUFFIXES and path.exists():
        image_column.image(str(path), caption=f"Page {page_number}", width="stretch")
    else:
        image_column.caption(f"Text page ({path.name})")
    with text_column:
        st.caption(f"OCR confidence: {page['ocr_confidence']} · Flags: {page['flags_json']}")
        st.text_area("Extracted text", page["ocr_text"] or "", height=420, disabled=True)

    topics = document_topics.list_topics(conn, document_id)
    with st.expander(f"Topics extracted from this document ({len(topics)})", expanded=False):
        if topics:
            table(
                [[t["topic"], f"p. {t['page_start']}-{t['page_end']}", t["source"]] for t in topics],
                ["Topic", "Pages", "Source"],
            )
            st.caption("These topics appear in Question Bank → Build question bank.")
        else:
            st.caption("No topics extracted yet - process the document first.")


def _search_section(conn, uid: int) -> None:
    st.markdown("### Search your material")
    docs = documents.list_documents(conn, uid)
    labels = {"All documents": None} | {d["title"]: d["id"] for d in docs}
    query_col, scope_col = st.columns([3, 1])
    query = query_col.text_input("Search query", key="doc-search")
    scope = scope_col.selectbox("In", list(labels), key="doc-search-scope")
    if not query.strip():
        return
    hits = documents.search_documents(conn, uid, query, k=8, document_id=labels[scope])
    if not hits:
        st.caption("No matches yet - upload and index a document first.")
        return
    titles = {d["id"]: d["title"] for d in docs}
    for hit in hits:
        meta = hit["metadata"]
        with st.expander(
            f"{titles.get(meta.get('document_id'), meta.get('document_id'))} · "
            f"page {meta.get('page_number')} · score {1 - hit['distance']:.3f}"
        ):
            st.markdown(hit["text"][:1200])


def _delete_section(conn, uid: int) -> None:
    docs = documents.list_documents(conn, uid)
    if not docs:
        return
    with st.expander("Delete a document", expanded=False):
        by_id = {d["id"]: d for d in docs}
        document_id = st.selectbox(
            "Document to delete", list(by_id), format_func=lambda key: by_id[key]["title"],
            key="delete-doc",
        )
        confirmed = st.checkbox(
            "I understand the uploaded file, extracted text and index for this document "
            "will be deleted (the original file on my PC is not touched).",
            key="delete-confirm",
        )
        if st.button("Delete document", disabled=not confirmed, type="primary"):
            documents.delete_document(conn, document_id, uid)
            flash("ok", "Document deleted.")
            st.rerun()


def render() -> None:
    uid = _uid()
    show_flash()
    st.title("My Documents")
    st.caption("Your uploaded reading material - private to your account.")
    _job_poller()
    _upload_section(uid)
    conn = open_db()
    try:
        st.markdown("### Your documents")
        rows = _document_rows(conn, uid)
        if rows:
            table(rows, DOC_HEADERS)
        else:
            st.caption("No documents yet.")
        _viewer_section(conn, uid)
        _search_section(conn, uid)
        _delete_section(conn, uid)
    finally:
        conn.close()
