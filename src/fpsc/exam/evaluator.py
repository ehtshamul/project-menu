"""Marking and result storage for submitted mock exams."""

from __future__ import annotations

import json

from fpsc import config
from fpsc.generation.randomizer import LETTERS


def _negative_fraction() -> float:
    scheme = config.blueprint().get("negative_marking", {})
    if not scheme.get("enabled"):
        return 0.0
    # Only a verified, configured fraction is ever applied.
    return float(scheme.get("fraction", 0.0))


def evaluate(conn, exam_id: str, negative_fraction: float | None = None) -> dict:
    exam = conn.execute("SELECT * FROM mock_exams WHERE id=?", (exam_id,)).fetchone()
    if not exam:
        raise ValueError(f"Unknown exam: {exam_id}")
    marks = exam["marks_per_question"] or 1
    penalty = _negative_fraction() if negative_fraction is None else negative_fraction

    rows = conn.execute(
        "SELECT eq.option_order_json, q.id, q.section, q.topic, q.topic_id, q.correct_answer, "
        "ua.selected_answer FROM exam_questions eq JOIN questions q ON q.id=eq.question_id "
        "LEFT JOIN user_answers ua ON ua.exam_id=eq.exam_id AND ua.question_id=eq.question_id "
        "WHERE eq.exam_id=? ORDER BY eq.order_index",
        (exam_id,),
    ).fetchall()

    correct = incorrect = unanswered = 0
    english_score = professional_score = 0.0
    breakdown: dict[str, dict] = {}
    for row in rows:
        order = json.loads(row["option_order_json"])
        bucket = breakdown.setdefault(
            row["topic"] or "Unassigned",
            {"total": 0, "correct": 0, "incorrect": 0, "unanswered": 0},
        )
        bucket["total"] += 1
        selected = row["selected_answer"]
        if selected is None:
            unanswered += 1
            bucket["unanswered"] += 1
            continue
        chosen_original = order[LETTERS.find(selected)] if selected in LETTERS else None
        if chosen_original == row["correct_answer"]:
            correct += 1
            bucket["correct"] += 1
            if row["section"] == "English":
                english_score += marks
            else:
                professional_score += marks
        else:
            incorrect += 1
            bucket["incorrect"] += 1
            if row["section"] == "English":
                english_score -= penalty * marks
            else:
                professional_score -= penalty * marks

    obtained = english_score + professional_score
    total_marks = exam["total_marks"] or len(rows) * marks
    percentage = round(100.0 * obtained / total_marks, 2) if total_marks else 0.0
    result = {
        "exam_id": exam_id,
        "total_marks": total_marks,
        "obtained_marks": round(obtained, 2),
        "percentage": percentage,
        "correct": correct,
        "incorrect": incorrect,
        "unanswered": unanswered,
        "english_score": round(english_score, 2),
        "professional_score": round(professional_score, 2),
        "negative_marks": round(penalty * marks * incorrect, 2),
        "topic_breakdown": breakdown,
    }
    conn.execute(
        "INSERT INTO results(exam_id, total_marks, obtained_marks, percentage, correct, "
        "incorrect, unanswered, english_score, professional_score, negative_marks, "
        "topic_breakdown_json) VALUES(?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(exam_id) DO UPDATE SET obtained_marks=excluded.obtained_marks, "
        "percentage=excluded.percentage, correct=excluded.correct, incorrect=excluded.incorrect, "
        "unanswered=excluded.unanswered, english_score=excluded.english_score, "
        "professional_score=excluded.professional_score, negative_marks=excluded.negative_marks, "
        "topic_breakdown_json=excluded.topic_breakdown_json",
        (
            exam_id, total_marks, result["obtained_marks"], percentage, correct, incorrect,
            unanswered, result["english_score"], result["professional_score"],
            result["negative_marks"], json.dumps(breakdown),
        ),
    )
    conn.commit()
    return result


def stored_result(conn, exam_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM results WHERE exam_id=?", (exam_id,)).fetchone()
    if not row:
        return None
    data = dict(row)
    data["topic_breakdown"] = json.loads(data.pop("topic_breakdown_json") or "{}")
    return data
