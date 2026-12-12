"""Shared question-eligibility rules for selection and shortage calculation.

A question is available when:
- its verification status is accepted,
- it is not reserved by an active (ready/in-progress) examination,
- and it was not already used by a submitted examination (unless reuse is allowed).
"""

from __future__ import annotations


def active_reserved_ids(conn) -> set[str]:
    rows = conn.execute(
        "SELECT question_id FROM question_reservations WHERE status='reserved'"
    ).fetchall()
    return {row["question_id"] for row in rows}


def completed_usage_ids(conn, reuse_window: int | None = None) -> set[str]:
    """Question ids used by submitted exams (optionally only the last N exams)."""
    if reuse_window is None:
        rows = conn.execute(
            "SELECT DISTINCT qu.question_id FROM question_usage qu "
            "JOIN mock_exams e ON e.id = qu.exam_id WHERE e.status='submitted'"
        ).fetchall()
        return {row["question_id"] for row in rows}
    exams = conn.execute(
        "SELECT qu.exam_id, MAX(qu.used_at) AS last_used FROM question_usage qu "
        "JOIN mock_exams e ON e.id = qu.exam_id WHERE e.status='submitted' "
        "GROUP BY qu.exam_id ORDER BY last_used DESC LIMIT ?",
        (int(reuse_window),),
    ).fetchall()
    exam_ids = [row["exam_id"] for row in exams]
    if not exam_ids:
        return set()
    placeholders = ",".join("?" for _ in exam_ids)
    rows = conn.execute(
        f"SELECT DISTINCT question_id FROM question_usage WHERE exam_id IN ({placeholders})",
        exam_ids,
    ).fetchall()
    return {row["question_id"] for row in rows}


def excluded_ids(conn, reuse_window: int | None = None,
                 allow_reuse: bool = False) -> set[str]:
    """Ids that must not be selected for a new exam.

    Active reservations are always excluded - another exam owns those questions.
    Completed usage is excluded unless reuse is explicitly allowed.
    """
    excluded = active_reserved_ids(conn)
    if not allow_reuse:
        excluded |= completed_usage_ids(conn, reuse_window)
    return excluded


def eligible_counts(conn, statuses: tuple[str, ...] = ("Verified",),
                    reuse_window: int | None = None,
                    allow_reuse: bool = False) -> dict[tuple[str, str], int]:
    """Available questions per (topic_id, difficulty), using selection rules."""
    placeholders = ",".join("?" for _ in statuses)
    excluded = excluded_ids(conn, reuse_window, allow_reuse)
    counts: dict[tuple[str, str], int] = {}
    rows = conn.execute(
        f"SELECT id, topic_id, difficulty FROM questions "
        f"WHERE verification_status IN ({placeholders})",
        statuses,
    ).fetchall()
    for row in rows:
        if row["id"] in excluded:
            continue
        key = (row["topic_id"], row["difficulty"])
        counts[key] = counts.get(key, 0) + 1
    return counts
