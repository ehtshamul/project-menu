"""Previous examinations and performance analytics tabs."""

from __future__ import annotations

import gradio as gr

from fpsc.analytics import stats
from fpsc.export import exporter, pdf as pdf_exporter
from fpsc.ui.common import notice, open_db

HISTORY_HEADERS = ["Exam", "Mode", "Difficulty", "Marks", "Obtained", "%", "Correct",
                   "Incorrect", "Unanswered", "Submitted"]
ACCURACY_HEADERS = ["Topic", "Total", "Correct", "Incorrect", "Unanswered", "Accuracy"]


def history_table() -> list[list]:
    conn = open_db()
    try:
        rows = stats.exam_history(conn)
    finally:
        conn.close()
    return [
        [r["id"], r["mode"], r["difficulty"], r["total_marks"], r["obtained_marks"],
         r["percentage"], r["correct"], r["incorrect"], r["unanswered"],
         (r["submitted_at"] or "")[:19].replace("T", " ")]
        for r in rows
    ]


def analytics_bundle():
    conn = open_db()
    try:
        summary = stats.overall_summary(conn)
        accuracy = stats.topic_accuracy(conn)
        recommendations = stats.study_recommendations(conn)
    finally:
        conn.close()
    if not summary.get("exams"):
        return ("No submitted exams yet. Take a mock test first.", [], "")
    summary_md = (
        f"**Submitted exams:** {summary['exams']} · **Average:** {summary['average']}% · "
        f"**Best:** {summary['best']}% · **Latest:** {summary['latest']}%"
    )
    rows = [
        [a["topic"], a["total"], a["correct"], a["incorrect"], a["unanswered"],
         f"{a['accuracy']}%" if a["accuracy"] is not None else "–"]
        for a in accuracy
    ]
    recs_md = "### Study recommendations\n" + (
        "\n".join(f"- {r}" for r in recommendations)
        if recommendations else "Not enough exam history yet to recommend topics."
    )
    return summary_md, rows, recs_md


def export_exam_json(exam_id: str | None) -> str:
    if not exam_id:
        return notice("warn", "Select an exam first.")
    conn = open_db()
    try:
        path = exporter.export_exam(conn, exam_id)
        return notice("ok", f"Saved to `{path}`")
    except Exception as exc:  # noqa: BLE001 - show failures in the UI
        return notice("error", str(exc))
    finally:
        conn.close()


def export_exam_pdf(exam_id: str | None):
    if not exam_id:
        return None, notice("warn", "Select an exam first.")
    conn = open_db()
    try:
        path = pdf_exporter.export_exam_pdf(conn, exam_id)
        return str(path), notice("ok", f"Saved to `{path}`")
    except Exception as exc:  # noqa: BLE001
        return None, notice("error", str(exc))
    finally:
        conn.close()


def build_history_tab() -> None:
    with gr.Tab("Previous Examinations"):
        refresh = gr.Button("Refresh")
        table = gr.Dataframe(headers=HISTORY_HEADERS, value=history_table(),
                             interactive=False, wrap=True)
        refresh.click(history_table, None, table)
        with gr.Row():
            exam_dd = gr.Dropdown(label="Exam", choices=[], value=None, scale=3)
            export_btn = gr.Button("Export exam (JSON)", scale=1)
            pdf_btn = gr.Button("Download assessment PDF", scale=1)
        export_status = gr.Markdown()
        pdf_file = gr.File(label="Assessment PDF", interactive=False)
        refresh.click(lambda: gr.update(choices=[row[0] for row in history_table()]),
                      None, exam_dd)
        export_btn.click(export_exam_json, exam_dd, export_status)
        pdf_btn.click(export_exam_pdf, exam_dd, [pdf_file, export_status])


def build_analytics_tab() -> None:
    with gr.Tab("Performance Analytics"):
        summary_md, accuracy_rows, recs_md = analytics_bundle()
        refresh = gr.Button("Refresh")
        summary = gr.Markdown(summary_md)
        accuracy = gr.Dataframe(headers=ACCURACY_HEADERS, value=accuracy_rows,
                                interactive=False, wrap=True)
        recommendations = gr.Markdown(recs_md)
        refresh.click(analytics_bundle, None, [summary, accuracy, recommendations])
