"""Exam creation, option shuffling, autosave, resume and marking."""

import json
import random

import pytest

from fpsc import db
from fpsc.exam import evaluator, session
from fpsc.generation import randomizer


def _conn(tmp_path):
    conn = db.connect(tmp_path / "exam.db")
    db.init_db(conn)
    return conn


def _insert(conn, qid, section, topic, correct="B"):
    options = {"A": f"{qid} option A", "B": f"{qid} option B",
               "C": f"{qid} option C", "D": f"{qid} option D"}
    conn.execute(
        "INSERT INTO questions(id, section, topic, topic_id, difficulty, question, "
        "options_json, correct_answer, explanation, source_type) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (qid, section, topic, topic.lower(), "Medium", f"Question {qid}?",
         json.dumps(options), correct, "Because.", "AI-Generated"),
    )
    conn.commit()


def _exam(conn, n=5, seed=7):
    for i in range(n):
        _insert(conn, f"LIB-{i:04d}", "English" if i < 2 else "Professional",
                "Vocabulary" if i < 2 else "Classification")
    rows = conn.execute("SELECT id, correct_answer, options_json FROM questions").fetchall()
    questions = [{"id": r["id"], "correct_answer": r["correct_answer"],
                  "options_json": r["options_json"]} for r in rows]
    return session.create_exam(
        conn, questions, mode="complete", difficulty="Mixed",
        duration_minutes=100, rng=random.Random(seed),
    )


def test_option_shuffle_preserves_answer():
    rng = random.Random(3)
    for _ in range(50):
        shuffled = randomizer.shuffle_options("C", rng)
        assert sorted(shuffled.option_order) == ["A", "B", "C", "D"]
        assert shuffled.option_order[randomizer.LETTERS.index(shuffled.displayed_answer)] == "C"


def test_exam_hides_key_before_submission(tmp_path):
    conn = _conn(tmp_path)
    exam_id = _exam(conn)
    session.start_exam(conn, exam_id)
    items = session.exam_questions(conn, exam_id)
    assert len(items) == 5
    assert all("correct_display" not in item for item in items)
    assert all(set(item["options"]) == {"A", "B", "C", "D"} for item in items)


def test_autosave_resume_and_marking(tmp_path):
    conn = _conn(tmp_path)
    exam_id = _exam(conn)
    session.start_exam(conn, exam_id)
    assert session.latest_in_progress(conn) == exam_id
    assert session.remaining_seconds(conn, exam_id) > 0

    keyed = session.exam_questions(conn, exam_id, include_key=True)
    # answer first correctly, second wrongly, leave the rest unanswered
    session.save_answer(conn, exam_id, keyed[0]["question_id"], keyed[0]["correct_display"])
    wrong = "A" if keyed[1]["correct_display"] != "A" else "B"
    session.save_answer(conn, exam_id, keyed[1]["question_id"], wrong)

    assert session.saved_answer(conn, exam_id, keyed[0]["question_id"]) == keyed[0]["correct_display"]

    result = session.submit_exam(conn, exam_id)
    assert result["correct"] == 1
    assert result["incorrect"] == 1
    assert result["unanswered"] == 3
    assert result["obtained_marks"] == 1.0
    expected_english = 1.0 if keyed[0]["section"] == "English" else 0.0
    assert result["english_score"] == expected_english
    assert result["professional_score"] == 1.0 - expected_english

    # double submit returns the stored result unchanged
    again = session.submit_exam(conn, exam_id)
    assert again["obtained_marks"] == result["obtained_marks"]
    # answers cannot change after submission
    assert session.save_answer(conn, exam_id, keyed[0]["question_id"], "A") is False


def test_all_correct_scores_full_marks(tmp_path):
    conn = _conn(tmp_path)
    exam_id = _exam(conn)
    session.start_exam(conn, exam_id)
    for item in session.exam_questions(conn, exam_id, include_key=True):
        session.save_answer(conn, exam_id, item["question_id"], item["correct_display"])
    result = session.submit_exam(conn, exam_id)
    assert result["correct"] == 5
    assert result["obtained_marks"] == 5.0
    assert result["percentage"] == 100.0


def test_negative_marking_applies_penalty(tmp_path):
    conn = _conn(tmp_path)
    exam_id = _exam(conn)
    session.start_exam(conn, exam_id)
    keyed = session.exam_questions(conn, exam_id, include_key=True)
    wrong = "A" if keyed[0]["correct_display"] != "A" else "B"
    session.save_answer(conn, exam_id, keyed[0]["question_id"], wrong)
    result = session.submit_exam(conn, exam_id)
    # stored result uses the default scheme (off)
    assert result["obtained_marks"] == 0.0
    # explicit penalty is applied when requested
    result2 = evaluator.evaluate(conn, exam_id, negative_fraction=0.25)
    assert result2["obtained_marks"] == pytest.approx(-0.25)
