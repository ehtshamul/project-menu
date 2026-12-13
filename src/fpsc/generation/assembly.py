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
    dropped_similar: int = 0
    message: str = ""
    errors: list[str] = field(default_factory=list)


def _recent_exam_ids(conn, window: int) -> list[str]:
    rows = conn.execute(
        "SELECT DISTINCT exam_id FROM question_usage ORDER BY used_at DESC LIMIT ?", (window,)
    ).fetchall()
    return [row["exam_id"] for row in rows]


def _excluded_ids(conn, window: int | None) -> set[str]:
    """Question ids already used or reserved. window=None excludes everything."""
    used: set[str] = set()
    if window is None:
        used = {
            row["question_id"]
            for row in conn.execute("SELECT DISTINCT question_id FROM question_usage")
        }
    else:
        exams = _recent_exam_ids(conn, window)
        if exams:
            placeholders = ",".join("?" for _ in exams)
            used = {
                row["question_id"]
                for row in conn.execute(
                    f"SELECT DISTINCT question_id FROM question_usage "
                    f"WHERE exam_id IN ({placeholders})", exams,
                )
            }
    reserved = {
        row["question_id"] for row in conn.execute("SELECT question_id FROM question_reservations")
    }
    return used | reserved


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


def select_for_quotas(
    conn,
    quotas: list[Quota],
    *,
    statuses: tuple[str, ...] = ("Verified",),
    reuse_window: int | None = None,
    allow_reuse: bool = False,
    rng: random.Random | None = None,
    user_id: int | None = None,
    bank_scope: str = "all",
) -> tuple[list[dict], dict[str, int]]:
    from fpsc.generation.availability import scope_clause

    rng = rng or random.Random()
    excluded = _excluded_ids(conn, reuse_window)
    placeholders = ",".join("?" for _ in statuses)
    scope_sql, scope_params = scope_clause(bank_scope, user_id)
    selected: list[dict] = []
    shortages: dict[str, int] = {}
    used: set[str] = set()
    folder_tally: dict[str, int] = {}

    for quota in quotas:
        rows = conn.execute(
            f"SELECT id, correct_answer, options_json, question, source_folder FROM questions "
            f"WHERE verification_status IN ({placeholders}) AND topic_id=? AND difficulty=? "
            f"AND {scope_sql} "
            f"ORDER BY usage_count ASC, COALESCE(last_used_at,'') ASC, RANDOM()",
            (*statuses, quota.topic_id, quota.difficulty, *scope_params),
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
    return selected, shortages


def _record_usage(conn, exam_id: str, question_ids: list[str]) -> None:
    """Kept for maintenance scripts; exams record usage on start in session.py."""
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
    progress=None,
    rng: random.Random | None = None,
    user_id: int | None = None,
    bank_scope: str = "all",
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
            allow_reuse=allow_reuse, folders=folders, progress=progress,
            user_id=user_id, bank_scope=bank_scope,
        )
        generated = progress_state.generated
        errors = progress_state.errors

    exam_id = None
    selected: list[dict] = []
    shortages: dict[str, int] = {}
    last_error: Exception | None = None
    for _ in range(3):  # retry if a concurrent exam reserved a question first
        selected, shortages = select_for_quotas(
            conn, quotas, statuses=statuses, reuse_window=reuse_window,
            allow_reuse=allow_reuse, rng=rng, user_id=user_id, bank_scope=bank_scope,
        )
        if not selected:
            break
        try:
            exam_id = session.create_exam(
                conn, selected, mode=mode, difficulty=difficulty,
                duration_minutes=duration_minutes, marks_per_question=marks_per_question,
                rng=rng, config_json={"statuses": list(statuses), "shortages": shortages},
                user_id=user_id,
            )
            break
        except Exception as exc:  # noqa: BLE001 - reservation conflict or other DB error
            last_error = exc
    if exam_id is None:
        if not selected:
            return AssemblyResult(
                shortages=shortages, generated=generated,
                message="No fresh questions are available for this configuration.",
                errors=errors,
            )
        return AssemblyResult(
            shortages=shortages, generated=generated,
            message=f"Could not reserve the selected questions ({last_error}). Try again.",
            errors=errors + [str(last_error)[:200]],
        )
    message = f"Exam created with {len(selected)} questions."
    if shortages:
        message += f" Short of the full blueprint in {len(shortages)} topic(s)."
    return AssemblyResult(
        exam_id=exam_id, shortages=shortages, generated=generated,
        message=message, errors=errors,
    )
