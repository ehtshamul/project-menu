"""Timer-on-first-answer, unfinished tests, balanced selection and saved tests."""

import json
import random

from fpsc import db
from fpsc.exam import session, templates
from fpsc.generation import assembly
from fpsc.generation.blueprint import Quota


def _conn(tmp_path):
    conn = db.connect(tmp_path / "progress.db")
    db.init_db(conn)
    return conn


def _insert(conn, qid, topic_id="classification", folder="book1/Classification",
            question=None, difficulty="Medium"):
    conn.execute(
        "INSERT INTO questions(id, section, topic, topic_id, difficulty, question, "
        "options_json, correct_answer, explanation, source_type, source_folder, source_book) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (qid, "Professional", topic_id.title(), topic_id, difficulty,
         question or f"Question {qid} about library classification?",
         json.dumps({"A": "a", "B": "b", "C": "c", "D": "d"}), "B", "Because.",
         "AI-Generated", folder, folder.split("/")[0]),
    )
    conn.commit()


def _exam(conn, question_ids):
    rows = [
        {"id": qid, "correct_answer": "B", "options_json": json.dumps(
            {"A": "a", "B": "b", "C": "c", "D": "d"})}
        for qid in question_ids
    ]
    return session.create_exam(
        conn, rows, mode="professional", difficulty="Medium", duration_minutes=10,
        rng=random.Random(1),
    )


# -- timer -------------------------------------------------------------------
def test_timer_starts_only_after_first_answer(tmp_path):
    conn = _conn(tmp_path)
    _insert(conn, "LIB-0001")
    exam_id = _exam(conn, ["LIB-0001"])
    row = session.exam_row(conn, exam_id)
    assert row["status"] == "ready"
    assert row["started_at"] is None
    assert session.remaining_seconds(conn, exam_id) == 600
    assert session.time_up(conn, exam_id) is False

    item = session.exam_questions(conn, exam_id)[0]
    assert session.save_answer(conn, exam_id, item["question_id"], "A") is True
    row = session.exam_row(conn, exam_id)
    assert row["status"] == "in_progress"
    assert row["started_at"] is not None
    assert session.remaining_seconds(conn, exam_id) <= 600


# -- unfinished --------------------------------------------------------------
def test_unfinished_tests_are_listed_and_can_be_abandoned(tmp_path):
    conn = _conn(tmp_path)
    _insert(conn, "LIB-0001")
    _insert(conn, "LIB-0002")
    first = _exam(conn, ["LIB-0001"])
    second = _exam(conn, ["LIB-0002"])
    items = session.exam_questions(conn, first)
    session.save_answer(conn, first, items[0]["question_id"], "A")

    listed = {exam["id"]: exam for exam in session.unfinished_exams(conn)}
    assert first in listed and second in listed
    assert listed[first]["answered"] == 1
    assert listed[second]["status"] == "ready"

    session.abandon_exam(conn, second)
    assert second not in {exam["id"] for exam in session.unfinished_exams(conn)}


# -- balanced selection ------------------------------------------------------
def test_selection_balances_across_source_folders(tmp_path):
    conn = _conn(tmp_path)
    for folder in ("book1/Classification", "book2/Classification", "book3/Classification"):
        for i in range(5):
            _insert(conn, f"LIB-{folder.split('/')[0]}-{i}", folder=folder)
    quotas = [Quota("professional", "classification", "Medium", 6)]
    selected, shortages = assembly.select_for_quotas(
        conn, quotas, statuses=("Needs Review",), rng=random.Random(2)
    )
    assert not shortages and len(selected) == 6
    counts = {}
    for item in selected:
        counts[item["source_folder"]] = counts.get(item["source_folder"], 0) + 1
    assert sorted(counts.values()) == [2, 2, 2]


# -- no repeats --------------------------------------------------------------
def _use_all(conn, exam_id, question_ids):
    conn.execute(
        "INSERT INTO mock_exams(id, mode, status) VALUES(?, 'professional', 'submitted')",
        (exam_id,),
    )
    conn.executemany(
        "INSERT INTO question_usage(question_id, exam_id, used_at) VALUES(?,?,?)",
        [(qid, exam_id, db.now_iso()) for qid in question_ids],
    )
    conn.commit()


def test_used_questions_are_not_reused(tmp_path):
    conn = _conn(tmp_path)
    for i in range(4):
        _insert(conn, f"LIB-{i:04d}")
    quotas = [Quota("professional", "classification", "Medium", 2)]
    first, _ = assembly.select_for_quotas(
        conn, quotas, statuses=("Needs Review",), rng=random.Random(3)
    )
    assert len(first) == 2
    _use_all(conn, "EXAM-1", [q["id"] for q in first])

    second, shortages = assembly.select_for_quotas(
        conn, quotas, statuses=("Needs Review",), allow_reuse=False, rng=random.Random(4)
    )
    assert {q["id"] for q in first}.isdisjoint({q["id"] for q in second})
    assert len(second) == 2

    # exhaust the bank, then reuse is refused unless explicitly allowed
    _use_all(conn, "EXAM-2", [q["id"] for q in second])
    blocked, shortages = assembly.select_for_quotas(
        conn, quotas, statuses=("Needs Review",), allow_reuse=False
    )
    assert blocked == []
    assert shortages
    allowed, _ = assembly.select_for_quotas(
        conn, quotas, statuses=("Needs Review",), allow_reuse=True
    )
    assert len(allowed) == 2


def test_similar_questions_dropped_from_one_paper(tmp_path):
    conn = _conn(tmp_path)
    _insert(conn, "LIB-0001", question="Which DDC class covers library science?")
    _insert(conn, "LIB-0002", question="Which DDC class covers library science")
    _insert(conn, "LIB-0003", question="What is the capital of France?")
    kept, _ = assembly._drop_similar([
        {"id": "LIB-0001", "question": "Which DDC class covers library science?"},
        {"id": "LIB-0002", "question": "Which DDC class covers library science"},
        {"id": "LIB-0003", "question": "What is the capital of France?"},
    ])
    assert [item["id"] for item in kept] == ["LIB-0001", "LIB-0003"]


# -- saved tests -------------------------------------------------------------
def test_template_save_clone_and_delete(tmp_path):
    conn = _conn(tmp_path)
    _insert(conn, "LIB-0001")
    _insert(conn, "LIB-0002")
    exam_id = _exam(conn, ["LIB-0001", "LIB-0002"])
    template_id = templates.save_exam_as_template(conn, exam_id, "Weekly mock")

    listed = templates.list_templates(conn)
    assert listed[0]["title"] == "Weekly mock"
    assert listed[0]["questions"] == 2

    session.abandon_exam(conn, exam_id)  # the source attempt held the questions
    clone_id = templates.clone_template_to_exam(conn, template_id)
    original = conn.execute(
        "SELECT question_id, order_index, option_order_json FROM exam_questions "
        "WHERE exam_id=? ORDER BY order_index", (exam_id,)
    ).fetchall()
    clone = conn.execute(
        "SELECT question_id, order_index, option_order_json FROM exam_questions "
        "WHERE exam_id=? ORDER BY order_index", (clone_id,)
    ).fetchall()
    assert [tuple(r) for r in original] == [tuple(r) for r in clone]
    assert session.exam_row(conn, clone_id)["status"] == "ready"

    templates.delete_template(conn, template_id)
    assert templates.list_templates(conn) == []


def test_questions_reserved_at_creation_and_used_on_submit(tmp_path):
    conn = _conn(tmp_path)
    _insert(conn, "LIB-0001")
    _insert(conn, "LIB-0002")
    exam_id = _exam(conn, ["LIB-0001", "LIB-0002"])
    # reserved immediately, but not "used"
    assert conn.execute("SELECT COUNT(*) FROM question_reservations").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM question_usage").fetchone()[0] == 0
    item = session.exam_questions(conn, exam_id)[0]
    session.save_answer(conn, exam_id, item["question_id"], "A")  # starts the timer only
    assert conn.execute("SELECT COUNT(*) FROM question_usage").fetchone()[0] == 0
    session.submit_exam(conn, exam_id)
    assert conn.execute("SELECT COUNT(*) FROM question_usage").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM question_reservations").fetchone()[0] == 0


def test_abandoned_exam_releases_reservations(tmp_path):
    conn = _conn(tmp_path)
    _insert(conn, "LIB-0001")
    exam_id = _exam(conn, ["LIB-0001"])
    assert conn.execute("SELECT COUNT(*) FROM question_reservations").fetchone()[0] == 1
    session.abandon_exam(conn, exam_id)
    assert conn.execute("SELECT COUNT(*) FROM question_reservations").fetchone()[0] == 0
    assert conn.execute("SELECT usage_count FROM questions WHERE id='LIB-0001'").fetchone()[0] == 0


def test_same_question_cannot_be_reserved_twice(tmp_path):
    import sqlite3

    conn = _conn(tmp_path)
    _insert(conn, "LIB-0001")
    _exam(conn, ["LIB-0001"])
    try:
        _exam(conn, ["LIB-0001"])
    except sqlite3.IntegrityError:
        pass
    else:
        raise AssertionError("a second exam reserved an already reserved question")
    # the failed attempt was rolled back completely
    assert conn.execute("SELECT COUNT(*) FROM mock_exams").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM question_reservations").fetchone()[0] == 1


def test_bank_counts_match_selectable_pool(tmp_path):
    from fpsc.generation.generator import bank_counts

    conn = _conn(tmp_path)
    for i in range(3):
        _insert(conn, f"LIB-{i:04d}")
    conn.execute("INSERT INTO mock_exams(id, mode) VALUES('EXAM-X', 'professional')")
    conn.execute(
        "INSERT INTO question_usage(question_id, exam_id, used_at) "
        "VALUES('LIB-0000', 'EXAM-X', '2026-01-01')"
    )
    conn.commit()
    assert bank_counts(conn, ("Needs Review",))[("classification", "Medium")] == 3
    assert bank_counts(
        conn, ("Needs Review",), exclude_used=True
    )[("classification", "Medium")] == 2
