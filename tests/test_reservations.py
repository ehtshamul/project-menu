"""Question reservations, availability rules and the schema v2 migration."""

import json
import random

import pytest

from fpsc import db
from fpsc.exam import session
from fpsc.generation import availability


def _conn(tmp_path):
    conn = db.connect(tmp_path / "reserve.db")
    db.init_db(conn)
    return conn


def _question(conn, qid, topic_id="classification", difficulty="Medium",
              status="Verified"):
    conn.execute(
        "INSERT INTO questions(id, section, topic, topic_id, difficulty, question, "
        "options_json, correct_answer, explanation, source_type, verification_status) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (qid, "Professional", topic_id.title(), topic_id, difficulty,
         f"Question {qid} about library science?", json.dumps(
             {"A": "a", "B": "b", "C": "c", "D": "d"}),
         "B", "Because.", "AI-Generated", status),
    )
    conn.commit()


def _exam(conn, qids):
    rows = [
        {"id": qid, "correct_answer": "B", "options_json": json.dumps(
            {"A": "a", "B": "b", "C": "c", "D": "d"})}
        for qid in qids
    ]
    return session.create_exam(
        conn, rows, mode="professional", difficulty="Medium",
        duration_minutes=10, rng=random.Random(1),
    )


def test_exam_reserves_and_abandon_releases(tmp_path):
    conn = _conn(tmp_path)
    _question(conn, "LIB-0001")
    exam_id = _exam(conn, ["LIB-0001"])
    assert availability.active_reserved_ids(conn) == {"LIB-0001"}
    session.abandon_exam(conn, exam_id)
    assert availability.active_reserved_ids(conn) == set()


def test_submitted_exam_keeps_question_used(tmp_path):
    conn = _conn(tmp_path)
    _question(conn, "LIB-0001")
    exam_id = _exam(conn, ["LIB-0001"])
    session.save_answer(conn, exam_id, "LIB-0001", "B")
    session.submit_exam(conn, exam_id)
    assert availability.active_reserved_ids(conn) == set()
    assert "LIB-0001" in availability.completed_usage_ids(conn)
    assert availability.eligible_counts(conn).get(("classification", "Medium"), 0) == 0


def test_unfinished_usage_does_not_block_after_abandon(tmp_path):
    conn = _conn(tmp_path)
    _question(conn, "LIB-0001")
    exam_id = _exam(conn, ["LIB-0001"])
    # Historic usage rows are still written at creation.
    conn.execute(
        "INSERT INTO question_usage(question_id, exam_id) VALUES(?,?)",
        ("LIB-0001", exam_id),
    )
    conn.commit()
    session.abandon_exam(conn, exam_id)
    assert availability.eligible_counts(conn)[("classification", "Medium")] == 1


def test_same_question_cannot_be_reserved_twice(tmp_path):
    conn = _conn(tmp_path)
    _question(conn, "LIB-0001")
    _exam(conn, ["LIB-0001"])
    with pytest.raises(RuntimeError):
        _exam(conn, ["LIB-0001"])


def test_migration_backfills_active_exams_only(tmp_path):
    conn = _conn(tmp_path)
    _question(conn, "LIB-0001")
    _question(conn, "LIB-0002")
    active = _exam(conn, ["LIB-0001"])
    submitted = _exam(conn, ["LIB-0002"])
    conn.execute("UPDATE mock_exams SET status='submitted' WHERE id=?", (submitted,))
    conn.execute("DELETE FROM question_reservations")
    conn.commit()

    db._migrate(conn)
    rows = conn.execute(
        "SELECT question_id, exam_id FROM question_reservations WHERE status='reserved'"
    ).fetchall()
    assert [(row["question_id"], row["exam_id"]) for row in rows] == [
        ("LIB-0001", active)
    ]
    # Idempotent: running again changes nothing.
    db._migrate(conn)
    assert conn.execute(
        "SELECT COUNT(*) AS n FROM question_reservations WHERE status='reserved'"
    ).fetchone()["n"] == 1
