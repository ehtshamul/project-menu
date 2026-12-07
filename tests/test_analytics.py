"""Analytics aggregate real exam history, including unattempted topics."""

import json

from fpsc import db
from fpsc.analytics import stats


def _conn(tmp_path):
    conn = db.connect(tmp_path / "stats.db")
    db.init_db(conn)
    return conn


def _result(conn, exam_id, breakdown):
    conn.execute("INSERT INTO mock_exams(id, mode, status) VALUES(?, 'complete', 'submitted')", (exam_id,))
    conn.execute(
        "INSERT INTO results(exam_id, total_marks, obtained_marks, percentage, correct, "
        "incorrect, unanswered, english_score, professional_score, topic_breakdown_json) "
        "VALUES(?, 10, 1, 10.0, 1, 1, 0, 0, 1, ?)",
        (exam_id, json.dumps(breakdown)),
    )
    conn.commit()


def test_unattempted_topic_has_no_accuracy_and_no_crash(tmp_path):
    conn = _conn(tmp_path)
    _result(conn, "EXAM-1", {
        "Classification": {"total": 1, "correct": 0, "incorrect": 0, "unanswered": 1},
        "Cataloguing": {"total": 2, "correct": 0, "incorrect": 2, "unanswered": 0},
        "Circulation Control": {"total": 2, "correct": 2, "incorrect": 0, "unanswered": 0},
    })
    accuracy = {item["topic"]: item["accuracy"] for item in stats.topic_accuracy(conn)}
    assert accuracy["Classification"] is None
    assert accuracy["Cataloguing"] == 0.0
    assert accuracy["Circulation Control"] == 100.0

    recommendations = stats.study_recommendations(conn)
    assert any("Cataloguing" in rec for rec in recommendations)
    assert not any("Circulation Control" in rec for rec in recommendations)
    assert not any("Classification" in rec for rec in recommendations)
