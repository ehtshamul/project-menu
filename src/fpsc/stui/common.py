"""Shared helpers for the Streamlit interface."""

from __future__ import annotations

import uuid

import pandas as pd
import streamlit as st

from fpsc import db


def session_key() -> str:
    """Stable id for this browser session, used to scope background jobs."""
    if "job_session_id" not in st.session_state:
        st.session_state["job_session_id"] = uuid.uuid4().hex[:12]
    return st.session_state["job_session_id"]


def open_db():
    return db.connect()


def format_seconds(total: int) -> str:
    total = max(0, int(total))
    hours, rem = divmod(total, 3600)
    minutes, seconds = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


def nav_markdown(items: list[dict]) -> str:
    cells = [f"{'✅' if item['answered'] else '⬜'} {item['number']}" for item in items]
    rows = [" · ".join(cells[i:i + 10]) for i in range(0, len(cells), 10)]
    answered = sum(1 for item in items if item["answered"])
    return f"**Question map** ({answered}/{len(items)} answered)\n\n" + "  \n".join(rows)


def notice(kind: str, text: str) -> str:
    icon = {"ok": "✅", "warn": "⚠️", "error": "❌", "info": "ℹ️"}.get(kind, "")
    return f"{icon} {text}"


def flash(kind: str, text: str) -> None:
    """Remember a one-shot message to show after the next rerun."""
    st.session_state["_flash"] = (kind, text)


def show_flash() -> None:
    message = st.session_state.pop("_flash", None)
    if not message:
        return
    kind, text = message
    {"ok": st.success, "warn": st.warning, "error": st.error}.get(kind, st.info)(text)


def table(rows: list[list], columns: list[str], **kwargs) -> None:
    st.dataframe(pd.DataFrame(rows, columns=columns), hide_index=True, **kwargs)
