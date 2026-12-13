"""Previous examinations: history table and per-exam exports."""

from __future__ import annotations

import streamlit as st

from fpsc.analytics import stats
from fpsc.export import exporter, pdf as pdf_exporter
from fpsc.stui.common import open_db, table, user_id

HISTORY_HEADERS = ["Exam", "Mode", "Difficulty", "Marks", "Obtained", "%", "Correct",
                   "Incorrect", "Unanswered", "Submitted", "State"]


def _history_rows() -> list[list]:
    conn = open_db()
    try:
        rows = stats.exam_history(conn, user_id=user_id())
    finally:
        conn.close()
    return [
        [r["id"], r["mode"], r["difficulty"], r["total_marks"], r["obtained_marks"],
         r["percentage"], r["correct"], r["incorrect"], r["unanswered"],
         (r["submitted_at"] or "")[:19].replace("T", " "),
         "Completed" if not r["unanswered"] else f"Partial ({r['unanswered']} unanswered)"]
        for r in rows
    ]


def render() -> None:
    st.title("Previous Examinations")
    rows = _history_rows()
    if not rows:
        st.info("No submitted exams yet. Take a mock test first.")
        return
    table(rows, HISTORY_HEADERS)

    exam_ids = [row[0] for row in rows]
    selected = st.selectbox("Exam", exam_ids)

    json_col, pdf_col = st.columns(2)
    if json_col.button("Export exam (JSON)", width="stretch"):
        conn = open_db()
        try:
            path = exporter.export_exam(conn, selected)
        except Exception as exc:  # noqa: BLE001 - show the failure in the UI
            st.error(str(exc))
            return
        finally:
            conn.close()
        st.success(f"Saved to `{path}`")
        st.download_button(
            "⬇ Save exam JSON", path.read_bytes(), file_name=path.name, mime="application/json"
        )
    if pdf_col.button("Download assessment PDF", width="stretch"):
        conn = open_db()
        try:
            path = pdf_exporter.export_exam_pdf(conn, selected)
        except Exception as exc:  # noqa: BLE001 - show the failure in the UI
            st.error(str(exc))
            return
        finally:
            conn.close()
        st.success(f"Saved to `{path}`")
        st.download_button(
            "⬇ Save assessment PDF", path.read_bytes(), file_name=path.name, mime="application/pdf"
        )
