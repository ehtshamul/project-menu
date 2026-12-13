"""Assemble a mock exam bank-first, then generate only what is missing."""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from fpsc import config, db, syllabus
from fpsc.exam import session
from fpsc.generation import availability, generator
from fpsc.generation.blueprint import Quota, build_quotas


@dataclass
class AssemblyResult:
    exam_id: str | None = None
    shortages: dict[str, int] = field(default_factory=dict)  # topic name -> missing
    generated: int = 0
    dropped_similar: int = 0
    message: str = ""
    errors: list[str] = field(default_factory=list)


def _excluded_ids(conn, window: int | None) -> set[str]:
    """Question ids already used by submitted exams or reserved by active ones."""
    return availability.excluded_ids(conn, window)


def _balanced_take(pool: list[dict], count: int, folder_tally: dict[str, int]) -> list[dict]:
    """Round-robin across source folders so no single book dominates a paper."""
    groups: dict[str, list[dict]] = {}
    for item in pool:
        groups.setdefault(item.get("source_folder") or "unknown", []).append(item)
    taken: list[dict] = []
    while len(taken) < count and groups:
        folder = min(groups, key=lambda key: (folder_tally.get(key, 0), key))
        taken.append(groups[folder].pop(0))
        folder_tally[folder] = folder_tally.get(folder, 0) + 1
        if not groups[folder]:
            del groups[folder]
    return taken


def _drop_similar(selected: list[dict], threshold: float = 0.85) -> tuple[list[dict], int]:
    """Remove near-duplicate questions from a single paper."""
    from fpsc.generation.dedupe import jaccard, token_set

    kept: list[dict] = []
    dropped = 0
    for item in selected:
        tokens = token_set(item.get("question", ""))
        if any(jaccard(tokens, token_set(other.get("question", ""))) >= threshold for other in kept):
            dropped += 1
            continue
        kept.append(item)
    return kept, dropped


SOURCE_TYPES: dict[str, tuple[str, ...]] = {
    "book": ("Uploaded Book",),
    "web": ("AI-Generated (web research)",),
    "ai": ("AI-Generated (model knowledge)", "AI-Generated"),
}


def select_for_quotas(
    conn,
    quotas: list[Quota],
    *,
    statuses: tuple[str, ...] = ("Verified",),
    reuse_window: int | None = None,
    allow_reuse: bool = False,
    source_types: tuple[str, ...] | None = None,
    rng: random.Random | None = None,
) -> tuple[list[dict], dict[str, int]]:
    rng = rng or random.Random()
    excluded = _excluded_ids(conn, reuse_window)
    reserved = availability.active_reserved_ids(conn)
    placeholders = ",".join("?" for _ in statuses)
    source_clause = ""
    if source_types:
        source_clause = " AND source_type IN (" + ",".join("?" for _ in source_types) + ")"
    selected: list[dict] = []
    shortages: dict[str, int] = {}
    used: set[str] = set()
    folder_tally: dict[str, int] = {}

    for quota in quotas:
        params = [*statuses, quota.topic_id, quota.difficulty, *(source_types or ())]
        rows = conn.execute(
            f"SELECT id, topic_id, correct_answer, options_json, question, source_folder "
            f"FROM questions "
            f"WHERE verification_status IN ({placeholders}) AND topic_id=? AND difficulty=?"
            f"{source_clause} "
            f"ORDER BY usage_count ASC, COALESCE(last_used_at,'') ASC, RANDOM()",
            params,
        ).fetchall()
        fresh = [
            dict(row) for row in rows
            if row["id"] not in excluded and row["id"] not in used
        ]
        stale: list[dict] = []
        if allow_reuse:
            fresh_ids = {item["id"] for item in fresh}
            stale = [
                dict(row) for row in rows
                if row["id"] not in used and row["id"] not in fresh_ids
                and row["id"] not in reserved
            ]
        take = _balanced_take(fresh + stale, quota.count, folder_tally)
        selected.extend(take)
        used.update(item["id"] for item in take)
        if len(take) < quota.count:
            topic = syllabus.topic_by_id(quota.topic_id)
            label = topic.name if topic else quota.topic_id
            shortages[label] = shortages.get(label, 0) + (quota.count - len(take))

    rng.shuffle(selected)
    selected, dropped = _drop_similar(selected)
    allowed_topics = {quota.topic_id for quota in quotas}
    leaked = [item for item in selected if item.get("topic_id") not in allowed_topics]
    if leaked:
        # Defence in depth: never let a question outside the requested topics through.
        selected = [item for item in selected if item.get("topic_id") in allowed_topics]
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
    reuse_window: int | None = None,
    allow_reuse: bool = False,
    source_mode: str = "auto",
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
            folders=folders, reuse_window=reuse_window,
            allow_reuse=allow_reuse, source_mode=source_mode, progress=progress,
        )
        generated = progress_state.generated
        errors = progress_state.errors

    selected, shortages = select_for_quotas(
        conn, quotas, statuses=statuses, reuse_window=reuse_window,
        allow_reuse=allow_reuse, source_types=SOURCE_TYPES.get(source_mode), rng=rng,
    )
    requested = sum(quota.count for quota in quotas)
    exam_cfg = config.settings().get("exam") or {}
    min_ratio = float(exam_cfg.get("min_questions_ratio", 0.25))
    minimum = max(1, int(requested * min_ratio))
    if not selected or len(selected) < minimum:
        return AssemblyResult(
            shortages=shortages, generated=generated,
            message=(
                "No fresh questions are available for this configuration."
                if not selected else
                f"Only {len(selected)} of {requested} questions could be selected "
                f"(minimum {minimum})."
            ),
            errors=errors,
        )
    exam_id = session.create_exam(
        conn, selected, mode=mode, difficulty=difficulty,
        duration_minutes=duration_minutes, marks_per_question=marks_per_question,
        rng=rng, config_json={"statuses": list(statuses), "shortages": shortages},
    )
    message = f"Exam created with {len(selected)} questions."
    if shortages:
        message += f" Short of the full blueprint in {len(shortages)} topic(s)."
    return AssemblyResult(
        exam_id=exam_id, shortages=shortages, generated=generated,
        message=message, errors=errors,
    )
