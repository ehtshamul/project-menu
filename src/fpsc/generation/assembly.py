"""Assemble a mock exam bank-first, then generate only what is missing."""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from fpsc import db, syllabus
from fpsc.exam import session
from fpsc.generation import generator
from fpsc.generation.blueprint import Quota, build_quotas


@dataclass
class AssemblyResult:
    exam_id: str | None = None
    shortages: dict[str, int] = field(default_factory=dict)  # topic name -> missing
    generated: int = 0
    message: str = ""
    errors: list[str] = field(default_factory=list)


def _recent_exam_ids(conn, window: int) -> list[str]:
    rows = conn.execute(
        "SELECT DISTINCT exam_id FROM question_usage ORDER BY used_at DESC LIMIT ?", (window,)
    ).fetchall()
    return [row["exam_id"] for row in rows]


def _excluded_ids(conn, window: int) -> set[str]:
    exams = _recent_exam_ids(conn, window)
    if not exams:
        return set()
    placeholders = ",".join("?" for _ in exams)
    rows = conn.execute(
        f"SELECT DISTINCT question_id FROM question_usage WHERE exam_id IN ({placeholders})",
        exams,
    ).fetchall()
    return {row["question_id"] for row in rows}


def select_for_quotas(
    conn,
    quotas: list[Quota],
    *,
    statuses: tuple[str, ...] = ("Verified",),
    reuse_window: int = 3,
    rng: random.Random | None = None,
) -> tuple[list[dict], dict[str, int]]:
    rng = rng or random.Random()
    excluded = _excluded_ids(conn, reuse_window)
    placeholders = ",".join("?" for _ in statuses)
    selected: list[dict] = []
    shortages: dict[str, int] = {}
    used: set[str] = set()

    for quota in quotas:
        rows = conn.execute(
            f"SELECT id, correct_answer, options_json FROM questions "
            f"WHERE verification_status IN ({placeholders}) AND topic_id=? AND difficulty=? "
            f"ORDER BY usage_count ASC, COALESCE(last_used_at,'') ASC, RANDOM()",
            (*statuses, quota.topic_id, quota.difficulty),
        ).fetchall()
        fresh = [dict(r) for r in rows if r["id"] not in excluded and r["id"] not in used]
        stale = [dict(r) for r in rows if r["id"] not in used and r["id"] not in {f["id"] for f in fresh}]
        pool = fresh + stale
        take = pool[: quota.count]
        selected.extend(take)
        used.update(item["id"] for item in take)
        if len(take) < quota.count:
            topic = syllabus.topic_by_id(quota.topic_id)
            label = topic.name if topic else quota.topic_id
            shortages[label] = shortages.get(label, 0) + (quota.count - len(take))

    rng.shuffle(selected)
    return selected, shortages


def _record_usage(conn, exam_id: str, question_ids: list[str]) -> None:
    conn.executemany(
        "INSERT INTO question_usage(question_id, exam_id, used_at) VALUES(?,?,?)",
        [(qid, exam_id, db.now_iso()) for qid in question_ids],
    )
    conn.executemany(
        "UPDATE questions SET usage_count=usage_count+1, last_used_at=? WHERE id=?",
        [(db.now_iso(), qid) for qid in question_ids],
    )
    conn.commit()


def assemble_exam(
    conn,
    client=None,
    *,
    mode: str = "complete",
    difficulty: str = "Mixed",
    question_count: int | None = None,
    duration_minutes: int = 100,
    marks_per_question: int = 1,
    statuses: tuple[str, ...] = ("Verified",),
    generate_if_missing: bool = True,
    use_web: bool = False,
    professional_topics: list[str] | None = None,
    folders: list[str] | None = None,
    reuse_window: int = 3,
    progress=None,
    rng: random.Random | None = None,
) -> AssemblyResult:
    rng = rng or random.Random()
    quotas = build_quotas(
        mode, difficulty, question_count, rotation=rng.randint(0, 12),
        professional_topics=professional_topics or None,
    )
    generated = 0
    errors: list[str] = []
    if client is not None and generate_if_missing:
        progress_state = generator.fill_shortages(
            conn, client, quotas, statuses=statuses, use_web=use_web,
            folders=folders, progress=progress
        )
        generated = progress_state.generated
        errors = progress_state.errors

    selected, shortages = select_for_quotas(
        conn, quotas, statuses=statuses, reuse_window=reuse_window, rng=rng
    )
    if not selected:
        return AssemblyResult(
            shortages=shortages, generated=generated,
            message="No questions are available for this configuration.",
            errors=errors,
        )
    exam_id = session.create_exam(
        conn, selected, mode=mode, difficulty=difficulty,
        duration_minutes=duration_minutes, marks_per_question=marks_per_question,
        rng=rng, config_json={"statuses": list(statuses), "shortages": shortages},
    )
    _record_usage(conn, exam_id, [q["id"] for q in selected])
    message = f"Exam created with {len(selected)} questions."
    if shortages:
        message += f" Short of the full blueprint in {len(shortages)} topic(s)."
    return AssemblyResult(
        exam_id=exam_id, shortages=shortages, generated=generated, message=message
    )
