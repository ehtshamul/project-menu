"""Performance analytics and study recommendations from real exam history."""

from __future__ import annotations

import json
from collections import defaultdict


def exam_history(conn, limit: int = 50, user_id: int | None = None) -> list[dict]:
    query = (
        "SELECT e.id, e.mode, e.difficulty, e.total_marks, e.created_at, e.submitted_at, "
        "r.obtained_marks, r.percentage, r.correct, r.incorrect, r.unanswered "
        "FROM mock_exams e LEFT JOIN results r ON r.exam_id=e.id "
        "WHERE e.status='submitted'"
    )
    params: list = []
    if user_id is not None:
        query += " AND e.user_id=?"
        params.append(user_id)
    rows = conn.execute(query + " ORDER BY e.submitted_at DESC LIMIT ?", (*params, limit)).fetchall()
    return [dict(row) for row in rows]


def topic_accuracy(conn, user_id: int | None = None) -> list[dict]:
    query = (
        "SELECT r.topic_breakdown_json FROM results r "
        "JOIN mock_exams e ON e.id=r.exam_id WHERE r.topic_breakdown_json IS NOT NULL"
    )
    params: tuple = ()
    if user_id is not None:
        query += " AND e.user_id=?"
        params = (user_id,)
    rows = conn.execute(query, params).fetchall()
    totals: dict[str, dict] = defaultdict(lambda: {"total": 0, "correct": 0, "incorrect": 0, "unanswered": 0})
    for row in rows:
        breakdown = json.loads(row["topic_breakdown_json"] or "{}")
        for topic, stats in breakdown.items():
            bucket = totals[topic]
            for key in bucket:
                bucket[key] += int(stats.get(key, 0))
    result = []
    for topic, stats in totals.items():
        attempted = stats["correct"] + stats["incorrect"]
        accuracy = round(100.0 * stats["correct"] / attempted, 1) if attempted else None
        result.append({"topic": topic, **stats, "accuracy": accuracy})
    return sorted(
        result,
        key=lambda item: (item["accuracy"] is not None, item["accuracy"] or 0),
    )


def overall_summary(conn, user_id: int | None = None) -> dict:
    history = exam_history(conn, user_id=user_id)
    if not history:
        return {"exams": 0}
    percentages = [h["percentage"] or 0 for h in history]
    return {
        "exams": len(history),
        "average": round(sum(percentages) / len(percentages), 1),
        "best": round(max(percentages), 1),
        "latest": round(percentages[0], 1),
    }


def _folders_for_topic(topic_name: str) -> list[str]:
    from fpsc import config, syllabus

    topics = syllabus.all_topics()
    topic_id = next((t.id for t in topics if t.name == topic_name), None)
    if topic_id is None:
        topic_id = next(
            (t.id for t in topics if t.name.lower() in topic_name.lower()
             or topic_name.lower() in t.name.lower()),
            None,
        )
    if topic_id is None:
        return []
    topic_map = config.topic_map() or {}
    return [
        record["folder"] for record in topic_map.get("mappings", [])
        if topic_id in record.get("topics", [])
    ]


def study_recommendations(conn, limit: int = 5, user_id: int | None = None) -> list[str]:
    weak = topic_accuracy(conn, user_id)
    recommendations = []
    for item in weak:
        if item["accuracy"] is None or item["accuracy"] >= 60 or item["total"] < 2:
            continue
        folders = _folders_for_topic(item["topic"])
        folder_hint = f" Revise from: {', '.join(folders[:3])}." if folders else ""
        recommendations.append(
            f"{item['topic']}: {item['accuracy']}% accuracy over {item['total']} questions."
            + folder_hint
        )
        if len(recommendations) >= limit:
            break
    return recommendations
