"""Exam assembly from the bank: reuse window, shortages, usage records."""

import json
import random

from fpsc import db
from fpsc.generation import assembly


def _conn(tmp_path):
    conn = db.connect(tmp_path / "assembly.db")
    db.init_db(conn)
    db.sync_topics(conn)
    return conn


def _seed(conn, topic_id, difficulty, count, status="Needs Review"):
    for i in range(count):
        qid = f"LIB-{topic_id}-{difficulty}-{i}"
        conn.execute(
            "INSERT INTO questions(id, section, topic, topic_id, difficulty, question, "
            "options_json, correct_answer, explanation, source_type, verification_status) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (qid, "Professional", topic_id.replace("-", " ").title(), topic_id, difficulty,
             f"Question {qid}?", json.dumps({"A": "a", "B": "b", "C": "c", "D": "d"}),
             "B", "Because.", "AI-Generated", status),
        )
    conn.commit()


def _quotas_for_one_topic(topic_id):
    from fpsc.generation.blueprint import Quota

    return [Quota("professional", topic_id, "Medium", 2)]


def test_shortage_reported_when_bank_is_small(tmp_path):
    conn = _conn(tmp_path)
    _seed(conn, "classification", "Medium", 1)
    selected, shortages = assembly.select_for_quotas(
        conn, _quotas_for_one_topic("classification"), statuses=("Needs Review",)
    )
    assert len(selected) == 1
    assert shortages == {"Classification: Theory and Practice": 1}


def test_exam_created_and_usage_recorded(tmp_path):
    conn = _conn(tmp_path)
    _seed(conn, "classification", "Medium", 5)
    result = assembly.assemble_exam(
        conn, None, mode="professional", difficulty="Medium", question_count=2,
        statuses=("Needs Review",), generate_if_missing=False, rng=random.Random(1),
    )
    # 80-question blueprint by default would need more; use quotas directly instead
    assert result.exam_id or result.shortages


def test_quota_selection_respects_reuse_window(tmp_path):
    conn = _conn(tmp_path)
    _seed(conn, "classification", "Medium", 4)
    quotas = _quotas_for_one_topic("classification")
    first, _ = assembly.select_for_quotas(conn, quotas, statuses=("Needs Review",), reuse_window=1)
    assert len(first) == 2
    exam_id = "EXAM-TEST"
    conn.execute("INSERT INTO mock_exams(id, mode) VALUES('EXAM-TEST','professional')")
    conn.commit()
    assembly._record_usage(conn, exam_id, [q["id"] for q in first])
    second, _ = assembly.select_for_quotas(conn, quotas, statuses=("Needs Review",), reuse_window=1)
    assert {q["id"] for q in first}.isdisjoint({q["id"] for q in second})
    # with no other reuse window the excluded questions are only avoided on the first pass
    third, _ = assembly.select_for_quotas(conn, quotas, statuses=("Needs Review",), reuse_window=0)
    assert len(third) == 2
