"""Save generated mock tests as reusable templates and clone them into attempts."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fpsc import db


def _new_id(prefix: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"{prefix}-{stamp}-{uuid.uuid4().hex[:4]}"


def save_exam_as_template(conn, exam_id: str, title: str | None = None,
                          user_id: int | None = None) -> str:
    exam = conn.execute("SELECT * FROM mock_exams WHERE id=?", (exam_id,)).fetchone()
    if not exam:
        raise ValueError(f"Unknown exam: {exam_id}")
    template_id = _new_id("TPL")
    conn.execute(
        "INSERT INTO exam_templates(id, title, mode, difficulty, duration_minutes, "
        "total_marks, marks_per_question, config_json, user_id) VALUES(?,?,?,?,?,?,?,?,?)",
        (template_id, (title or "").strip() or f"Saved test {template_id[-5:]}",
         exam["mode"], exam["difficulty"], exam["duration_minutes"],
         exam["total_marks"], exam["marks_per_question"], exam["config_json"],
         user_id if user_id is not None else exam["user_id"]),
    )
    conn.execute(
        "INSERT INTO exam_template_questions(template_id, question_id, order_index, option_order_json) "
        "SELECT ?, question_id, order_index, option_order_json FROM exam_questions WHERE exam_id=?",
        (template_id, exam_id),
    )
    conn.commit()
    return template_id


def list_templates(conn, user_id: int | None = None) -> list[dict]:
    query = (
        "SELECT t.*, (SELECT COUNT(*) FROM exam_template_questions q WHERE q.template_id=t.id) "
        "AS questions FROM exam_templates t"
    )
    params: tuple = ()
    if user_id is not None:
        query += " WHERE t.user_id=?"
        params = (user_id,)
    rows = conn.execute(query + " ORDER BY t.created_at DESC", params).fetchall()
    return [dict(row) for row in rows]


def delete_template(conn, template_id: str) -> None:
    conn.execute("DELETE FROM exam_template_questions WHERE template_id=?", (template_id,))
    conn.execute("DELETE FROM exam_templates WHERE id=?", (template_id,))
    conn.commit()


def clone_template_to_exam(conn, template_id: str, user_id: int | None = None) -> str:
    """Create a fresh attempt from a saved test (answers are not shared)."""
    template = conn.execute("SELECT * FROM exam_templates WHERE id=?", (template_id,)).fetchone()
    if not template:
        raise ValueError(f"Unknown template: {template_id}")
    exam_id = _new_id("EXAM")
    try:
        conn.execute(
            "INSERT INTO mock_exams(id, mode, difficulty, duration_minutes, total_marks, "
            "marks_per_question, config_json, status, user_id) VALUES(?,?,?,?,?,?,?, 'ready', ?)",
            (exam_id, template["mode"], template["difficulty"], template["duration_minutes"],
             template["total_marks"], template["marks_per_question"], template["config_json"],
             user_id if user_id is not None else template["user_id"]),
        )
        conn.execute(
            "INSERT INTO exam_questions(exam_id, question_id, order_index, option_order_json) "
            "SELECT ?, question_id, order_index, option_order_json FROM exam_template_questions "
            "WHERE template_id=? ORDER BY order_index",
            (exam_id, template_id),
        )
        conn.execute(
            "INSERT INTO question_reservations(question_id, exam_id) "
            "SELECT question_id, ? FROM exam_template_questions WHERE template_id=?",
            (exam_id, template_id),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return exam_id
