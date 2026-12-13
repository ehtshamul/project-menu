"""Per-user isolation of exams, history and saved tests."""

import random

from fpsc import db
from fpsc.analytics import stats
from fpsc.auth import users
from fpsc.exam import session, templates


def _conn(tmp_path):
    conn = db.connect(tmp_path / "isolation.db")
    db.init_db(conn)
    return conn


def _question(conn, qid):
    conn.execute(
        "INSERT INTO questions(id, section, topic, topic_id, difficulty, question, "
        "options_json, correct_answer, explanation, source_type) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (qid, "Professional", "Classification", "classification", "Medium",
         f"Question {qid}?", '{"A": "a", "B": "b", "C": "c", "D": "d"}', "B", "Because.",
         "AI-Generated"),
    )
    conn.commit()


def _exam(conn, user_id, qid):
    row = conn.execute(
        "SELECT id, correct_answer, options_json FROM questions WHERE id=?", (qid,)
    ).fetchone()
    return session.create_exam(
        conn, [dict(row)], mode="professional", difficulty="Medium",
        duration_minutes=10, rng=random.Random(1), user_id=user_id,
    )


def test_exams_and_unfinished_lists_are_isolated(tmp_path):
    conn = _conn(tmp_path)
    alice = users.create_user(conn, "alice", "password123")
    bob = users.create_user(conn, "bob", "password123")
    _question(conn, "LIB-0001")
    _question(conn, "LIB-0002")
    exam_a = _exam(conn, alice.id, "LIB-0001")
    exam_b = _exam(conn, bob.id, "LIB-0002")

    assert session.latest_in_progress(conn, alice.id) == exam_a
    assert session.latest_in_progress(conn, bob.id) == exam_b
    assert [e["id"] for e in session.unfinished_exams(conn, alice.id)] == [exam_a]
    assert [e["id"] for e in session.unfinished_exams(conn, bob.id)] == [exam_b]


def test_history_is_isolated(tmp_path):
    conn = _conn(tmp_path)
    alice = users.create_user(conn, "alice", "password123")
    bob = users.create_user(conn, "bob", "password123")
    _question(conn, "LIB-0001")
    exam_a = _exam(conn, alice.id, "LIB-0001")
    session.save_answer(conn, exam_a, "LIB-0001", "A")
    session.submit_exam(conn, exam_a)

    assert [row["id"] for row in stats.exam_history(conn, user_id=alice.id)] == [exam_a]
    assert stats.exam_history(conn, user_id=bob.id) == []
    assert stats.overall_summary(conn, bob.id) == {"exams": 0}


def test_templates_are_isolated(tmp_path):
    conn = _conn(tmp_path)
    alice = users.create_user(conn, "alice", "password123")
    bob = users.create_user(conn, "bob", "password123")
    _question(conn, "LIB-0001")
    exam_a = _exam(conn, alice.id, "LIB-0001")
    template_id = templates.save_exam_as_template(conn, exam_a, "Alice test", user_id=alice.id)

    assert [t["id"] for t in templates.list_templates(conn, alice.id)] == [template_id]
    assert templates.list_templates(conn, bob.id) == []

    # The source attempt still holds the questions, so it must be released first.
    session.abandon_exam(conn, exam_a)
    clone = templates.clone_template_to_exam(conn, template_id, bob.id)
    assert session.exam_row(conn, clone)["user_id"] == bob.id
