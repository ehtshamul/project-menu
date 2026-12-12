"""Streamlit application shell: navigation and shared setup."""

from __future__ import annotations

from datetime import datetime

import streamlit as st

from fpsc import config, db
from fpsc.stui import (
    analytics_page,
    bank_page,
    exam_page,
    history_page,
    settings_page,
    study_page,
)
from fpsc.stui.common import open_db

PAGES = {
    "Mock Test": exam_page.render,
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
    finally:
        conn.close()
    st.session_state["db_ready"] = True


def main() -> None:
    st.set_page_config(
        page_title="FPSC Library Assistant",
        page_icon="📚",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    st.markdown(f"<style>{CUSTOM_CSS}</style>", unsafe_allow_html=True)
    _bootstrap_db()
    try:
        from fpsc.export import backup

        backup.maybe_daily_backup()
    except Exception:  # noqa: BLE001 - a backup failure must never stop the app
        pass

    with st.sidebar:
        st.title("📚 FPSC Library Assistant")
        st.caption("Practice mock tests · English 20 + Professional 80")
        page = st.radio("Navigate", list(PAGES), label_visibility="collapsed")
        st.divider()
        st.caption(
            "Practice questions only - not official FPSC past papers. "
            "Your data stays on this machine."
        )

    PAGES[page]()
