"""Performance analytics and study recommendations."""

from __future__ import annotations

import streamlit as st

from fpsc.analytics import stats
from fpsc.stui.common import open_db, table, user_id

ACCURACY_HEADERS = ["Topic", "Total", "Correct", "Incorrect", "Unanswered", "Accuracy"]


def render() -> None:
    st.title("Performance Analytics")
    conn = open_db()
    try:
        uid = user_id()
        summary = stats.overall_summary(conn, uid)
        accuracy = stats.topic_accuracy(conn, uid)
        recommendations = stats.study_recommendations(conn, user_id=uid)
    finally:
        conn.close()

    if not summary.get("exams"):
        st.info("No submitted exams yet. Take a mock test first.")
        return

    cols = st.columns(4)
    cols[0].metric("Submitted exams", summary["exams"])
    cols[1].metric("Average", f"{summary['average']}%")
    cols[2].metric("Best", f"{summary['best']}%")
    cols[3].metric("Latest", f"{summary['latest']}%")

    st.markdown("### Topic accuracy")
    rows = [
        [a["topic"], a["total"], a["correct"], a["incorrect"], a["unanswered"],
         f"{a['accuracy']}%" if a["accuracy"] is not None else "–"]
        for a in accuracy
    ]
    table(rows, ACCURACY_HEADERS)

    st.markdown("### Study recommendations")
    if recommendations:
        for recommendation in recommendations:
            st.markdown(f"- {recommendation}")
    else:
        st.caption("Not enough exam history yet to recommend topics.")
