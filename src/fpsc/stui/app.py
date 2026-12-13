"""Streamlit application shell: navigation and shared setup."""

from __future__ import annotations

from datetime import datetime

import streamlit as st

from fpsc import config, db
from fpsc.stui import (
    analytics_page,
    auth_page,
    bank_page,
    chat_page,
    documents_page,
    exam_page,
    history_page,
    learning_page,
    practice_page,
    settings_page,
    study_page,
)
from fpsc.stui.common import open_db

PAGES = {
    "Mock Test": exam_page.render,
    "Learning Modes": learning_page.render,
    "Practice Questions": practice_page.render,
    "Chat with Documents": chat_page.render,
    "My Documents": documents_page.render,
    "Previous Examinations": history_page.render,
    "Performance Analytics": analytics_page.render,
    "Question Bank": bank_page.render,
    "Study Material": study_page.render,
    "Settings": settings_page.render,
}

CUSTOM_CSS = """
.block-container { max-width: 1180px; padding-top: 2.2rem; }
h1 { letter-spacing: -0.02em; }
h2, h3 { letter-spacing: -0.01em; }
"""


def _quarantine_db() -> None:
    """Move a corrupt database aside (never delete it) so a fresh one can be built."""
    path = config.data_path("db_path")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    for suffix in ("", "-wal", "-shm"):
        source = path.with_name(path.name + suffix)
        if source.exists():
            source.rename(path.parent / f"{path.name}.corrupt-{stamp}{suffix}")


def _bootstrap_db() -> None:
    if st.session_state.get("db_ready"):
        return
    conn = open_db()
    try:
        try:
            healthy = conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        except Exception:  # noqa: BLE001 - unreadable database counts as corrupt
            healthy = False
        if not healthy:
            conn.close()
            _quarantine_db()
            conn = open_db()
        db.init_db(conn)
        db.sync_topics(conn)
        topic_map = config.topic_map()
        if topic_map:
            db.import_topic_map(conn, topic_map)
        try:
            from fpsc.export import backup

            backup.auto_backup(conn)
        except Exception:  # noqa: BLE001 - a backup failure must not block the app
            pass
    finally:
        conn.close()
    st.session_state["db_ready"] = True


def main() -> None:
    from fpsc.logging_setup import configure_logging

    configure_logging()
    st.set_page_config(
        page_title="FPSC Library Assistant",
        page_icon="📚",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    st.markdown(f"<style>{CUSTOM_CSS}</style>", unsafe_allow_html=True)
    _bootstrap_db()
    if not auth_page.render():
        return
    user = st.session_state["user"]
    pages = dict(PAGES)
    if user["role"] != "admin":
        pages.pop("Study Material", None)

    with st.sidebar:
        st.title("📚 FPSC Library Assistant")
        st.caption(f"Signed in as **{user['username']}** ({user['role']})")
        page = st.radio("Navigate", list(pages), label_visibility="collapsed")
        if st.button("Sign out", width="stretch"):
            auth_page.sign_out()
            st.rerun()
        st.divider()
        st.caption(
            "Practice questions only - not official FPSC past papers. "
            "Your data stays on this machine."
        )

    pages[page]()
