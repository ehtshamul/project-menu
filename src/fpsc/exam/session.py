"""Mock exam lifecycle: create, start, autosave, resume, submit."""

from __future__ import annotations

import json
import random
import uuid
from datetime import datetime, timezone

from fpsc import db
from fpsc.generation.randomizer import LETTERS, build_exam_order, display_options


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse(ts: str | None) -> datetime | None:
    if not ts:
        return None
    value = datetime.fromisoformat(ts)
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def create_exam(
    conn,
    questions: list[dict],
    *,
    mode: str,
    difficulty: str,
    duration_minutes: int,
    marks_per_question: int = 1,
    rng: random.Random | None = None,
    config_json: dict | None = None,
    user_id: int | None = None,
) -> str:
    rng = rng or random.Random()
    exam_id = "EXAM-" + _now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    records = build_exam_order(questions, rng)
    try:
        conn.execute(
            "INSERT INTO mock_exams(id, mode, difficulty, duration_minutes, total_marks, "
            "marks_per_question, config_json, user_id) VALUES(?,?,?,?,?,?,?,?)",
            (
                exam_id, mode, difficulty, duration_minutes,
                len(questions) * marks_per_question, marks_per_question,
                json.dumps(config_json or {}), user_id,
            ),
        )
        conn.executemany(
            "INSERT INTO exam_questions(exam_id, question_id, order_index, option_order_json) "
            "VALUES(?,?,?,?)",
            [(exam_id, r["question_id"], r["order_index"], json.dumps(r["option_order"]))
             for r in records],
        )
        # Reserve the paper's questions atomically (one active reservation per question).
        conn.executemany(
            "INSERT INTO question_reservations(question_id, exam_id) VALUES(?,?)",
            [(r["question_id"], exam_id) for r in records],
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return exam_id


def start_exam(conn, exam_id: str) -> None:
    conn.execute(
        "UPDATE mock_exams SET status='in_progress', started_at=COALESCE(started_at, ?) "
        "WHERE id=? AND status IN ('ready','in_progress')",
        (db.now_iso(), exam_id),
    )
    conn.commit()


def exam_row(conn, exam_id: str):
    return conn.execute("SELECT * FROM mock_exams WHERE id=?", (exam_id,)).fetchone()


def record_exam_usage(conn, exam_id: str) -> None:
    """Convert an exam's reservations into completed usage (called on submission)."""
    ids = [
        row["question_id"]
        for row in conn.execute(
            "SELECT question_id FROM question_reservations WHERE exam_id=?", (exam_id,)
        )
    ]
    if not ids:
        # Legacy exam that recorded usage at start instead of reserving.
        ids = [
            row["question_id"]
            for row in conn.execute(
                "SELECT question_id FROM question_usage WHERE exam_id=?", (exam_id,)
            )
        ]
        return
    existing = {
        row["question_id"]
        for row in conn.execute(
            "SELECT question_id FROM question_usage WHERE exam_id=?", (exam_id,)
        )
    }
    stamp = db.now_iso()
    conn.executemany(
        "INSERT INTO question_usage(question_id, exam_id, used_at) VALUES(?,?,?)",
        [(qid, exam_id, stamp) for qid in ids if qid not in existing],
    )
    conn.executemany(
        "UPDATE questions SET usage_count=usage_count+1, last_used_at=? WHERE id=?",
        [(stamp, qid) for qid in ids if qid not in existing],
    )
    conn.execute("DELETE FROM question_reservations WHERE exam_id=?", (exam_id,))
    conn.commit()


def release_exam_usage(conn, exam_id: str) -> None:
    """Return an abandoned test's reserved and recorded questions to the pool."""
    conn.execute("DELETE FROM question_reservations WHERE exam_id=?", (exam_id,))
    ids = [
        row["question_id"]
        for row in conn.execute(
            "SELECT question_id FROM question_usage WHERE exam_id=?", (exam_id,)
        )
    ]
    if ids:
        conn.execute("DELETE FROM question_usage WHERE exam_id=?", (exam_id,))
        conn.executemany(
            "UPDATE questions SET usage_count=MAX(0, usage_count-1) WHERE id=?",
            [(qid,) for qid in ids],
        )
    conn.commit()


def remaining_seconds(conn, exam_id: str) -> int:
    row = exam_row(conn, exam_id)
    if not row or row["status"] not in ("ready", "in_progress"):
        return 0
    started = _parse(row["started_at"])
    if not started or row["status"] == "ready":
        # The clock has not started yet: show the full duration.
        return int(row["duration_minutes"] or 0) * 60
    elapsed = (_now() - started).total_seconds()
    return max(0, int((row["duration_minutes"] or 0) * 60 - elapsed))


def save_answer(conn, exam_id: str, question_id: str, selected: str | None) -> bool:
    row = exam_row(conn, exam_id)
    if not row or row["status"] not in ("ready", "in_progress"):
        return False
    if row["status"] == "ready":
        # The timer starts with the first answer; the paper's questions stay
        # reserved until the test is submitted (or abandoned).
        conn.execute(
            "UPDATE mock_exams SET status='in_progress', started_at=? WHERE id=?",
            (db.now_iso(), exam_id),
        )
    conn.execute(
        "INSERT INTO user_answers(exam_id, question_id, selected_answer, answered_at) "
        "VALUES(?,?,?,?) ON CONFLICT(exam_id, question_id) DO UPDATE SET "
        "selected_answer=excluded.selected_answer, answered_at=excluded.answered_at",
        (exam_id, question_id, selected, db.now_iso()),
    )
    conn.commit()
    return True


def saved_answer(conn, exam_id: str, question_id: str) -> str | None:
    row = conn.execute(
        "SELECT selected_answer FROM user_answers WHERE exam_id=? AND question_id=?",
        (exam_id, question_id),
    ).fetchone()
    return row["selected_answer"] if row else None


def exam_questions(conn, exam_id: str, *, include_key: bool = False) -> list[dict]:
    rows = conn.execute(
        "SELECT eq.order_index, eq.option_order_json, q.* FROM exam_questions eq "
        "JOIN questions q ON q.id = eq.question_id WHERE eq.exam_id=? ORDER BY eq.order_index",
        (exam_id,),
    ).fetchall()
    submitted = False
    exam = exam_row(conn, exam_id)
    if exam:
        submitted = exam["status"] == "submitted"
    items = []
    for row in rows:
        options = json.loads(row["options_json"])
        order = json.loads(row["option_order_json"])
        saved = saved_answer(conn, exam_id, row["id"])
        item = {
            "question_id": row["id"],
            "number": row["order_index"] + 1,
            "section": row["section"],
            "topic": row["topic"],
            "difficulty": row["difficulty"],
            "question": row["question"],
            "options": display_options(options, order),
            "saved_answer": saved,
            "answered": saved is not None,
        }
        if include_key or submitted:
            item["correct_display"] = LETTERS[order.index(row["correct_answer"])]
            item["correct_answer"] = row["correct_answer"]
            item["explanation"] = row["explanation"]
            item["source_reference"] = row["source_reference"]
        items.append(item)
    return items


def nav_status(conn, exam_id: str) -> list[dict]:
    return [
        {"number": q["number"], "answered": q["answered"], "question_id": q["question_id"]}
        for q in exam_questions(conn, exam_id)
    ]


def latest_in_progress(conn, user_id: int | None = None) -> str | None:
    query = "SELECT id FROM mock_exams WHERE status IN ('ready','in_progress')"
    params: tuple = ()
    if user_id is not None:
        query += " AND user_id=?"
        params = (user_id,)
    row = conn.execute(query + " ORDER BY created_at DESC LIMIT 1", params).fetchone()
    return row["id"] if row else None


def unfinished_exams(conn, user_id: int | None = None) -> list[dict]:
    """Every test the user started or generated but did not submit."""
    query = (
        "SELECT e.id, e.mode, e.status, e.created_at, e.started_at, e.total_marks, "
        "(SELECT COUNT(*) FROM exam_questions eq WHERE eq.exam_id=e.id) AS total, "
        "(SELECT COUNT(*) FROM user_answers ua WHERE ua.exam_id=e.id "
        " AND ua.selected_answer IS NOT NULL) AS answered "
        "FROM mock_exams e WHERE e.status IN ('ready','in_progress')"
    )
    params: tuple = ()
    if user_id is not None:
        query += " AND e.user_id=?"
        params = (user_id,)
    rows = conn.execute(query + " ORDER BY e.created_at DESC", params).fetchall()
    return [dict(row) for row in rows]


def abandon_exam(conn, exam_id: str) -> None:
    conn.execute(
        "UPDATE mock_exams SET status='abandoned' WHERE id=? AND status IN ('ready','in_progress')",
        (exam_id,),
    )
    conn.commit()
    release_exam_usage(conn, exam_id)


def submit_exam(conn, exam_id: str):
    """Evaluate once; repeated submissions return the stored result."""
    from fpsc.exam import evaluator

    row = exam_row(conn, exam_id)
    if not row:
        raise ValueError(f"Unknown exam: {exam_id}")
    if row["status"] == "submitted":
        return evaluator.stored_result(conn, exam_id)
    conn.execute(
        "UPDATE mock_exams SET status='submitted', submitted_at=? WHERE id=?",
        (db.now_iso(), exam_id),
    )
    conn.commit()
    record_exam_usage(conn, exam_id)
    return evaluator.evaluate(conn, exam_id)


def time_up(conn, exam_id: str) -> bool:
    row = exam_row(conn, exam_id)
    return bool(row and row["status"] == "in_progress" and remaining_seconds(conn, exam_id) <= 0)
