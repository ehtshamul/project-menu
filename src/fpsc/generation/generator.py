"""MCQ generation via Groq, validation, and bank-first shortage filling."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

from pydantic import ValidationError

from fpsc import config, db, syllabus
from fpsc.generation import availability
from fpsc.generation.blueprint import Quota
from fpsc.generation.dedupe import content_hash, normalized_question_hash
from fpsc.llm.prompts import generation_prompt
from fpsc.llm.schemas import MCQ

# Hard ceiling: the prompt asks for at most 900 tokens per question and the
# deployed models cap output at 4096, so more than four questions per call
# would push max_tokens past the model limit.
MAX_PER_CALL = 4

log = logging.getLogger(__name__)


def generate_questions(
    client,
    *,
    section: str,
    topic_name: str,
    subtopics: list[str],
    difficulty: str,
    count: int,
    evidence: list[dict] | None = None,
    evidence_required: bool = False,
    dropped_out: list[str] | None = None,
) -> list[MCQ]:
    """Ask the model for MCQs and keep only schema-valid, on-quota questions."""
    system, user = generation_prompt(
        section=section, topic_name=topic_name, subtopics=subtopics,
        difficulty=difficulty, count=count, evidence=evidence,
        evidence_required=evidence_required,
    )
    data = client.complete_json(system, user, max_tokens=max(1600, count * 900))
    raw_questions = data.get("questions") if isinstance(data, dict) else None
    if raw_questions is None and isinstance(data, dict):
        for key in ("mcqs", "items", "quiz", "data"):
            candidate = data.get(key)
            if isinstance(candidate, list):
                raw_questions = candidate
                break
    if raw_questions is None and isinstance(data, dict) and isinstance(data.get("question"), str):
        raw_questions = [data]
    if not isinstance(raw_questions, list):
        keys = ", ".join(sorted(data)) if isinstance(data, dict) else type(data).__name__
        raise ValueError(f"Model returned JSON without a 'questions' list (keys: {keys}).")

    wanted_section = section.capitalize()
    accepted: list[MCQ] = []
    dropped: list[str] = []
    for item in raw_questions:
        if not isinstance(item, dict):
            dropped.append("item is not an object")
            continue
        # Tolerate the model copying a placeholder like "English|Professional".
        raw_section = str(item.get("section", ""))
        if raw_section != wanted_section and wanted_section.lower() in raw_section.lower():
            item["section"] = wanted_section
        raw_difficulty = str(item.get("difficulty", ""))
        if raw_difficulty != difficulty and difficulty.lower() in raw_difficulty.lower():
            item["difficulty"] = difficulty
        try:
            mcq = MCQ.model_validate(item)
        except ValidationError as exc:
            first = exc.errors()[0]
            dropped.append(f"{str(item.get('question', '?'))[:40]!r}: {first.get('msg')}")
            continue
        if mcq.difficulty != difficulty:
            dropped.append(f"{mcq.question[:40]!r}: wrong difficulty {mcq.difficulty}")
            continue
        if mcq.section != wanted_section:
            dropped.append(f"{mcq.question[:40]!r}: wrong section {mcq.section}")
            continue
        accepted.append(mcq)
        if len(accepted) >= count:
            break
    if dropped:
        log.info("Dropped %d generated question(s): %s", len(dropped), "; ".join(dropped[:6]))
    if dropped_out is not None:
        dropped_out.extend(dropped)
    return accepted


def save_question(
    conn,
    mcq: MCQ,
    *,
    topic_id: str | None = None,
    source_type: str = "AI-Generated (model knowledge)",
    source_reference: str | None = None,
    verification_status: str = "Needs Review",
) -> str | None:
    """Store a question; returns the new id, or None if it is a duplicate."""
    digest = content_hash(mcq.question, mcq.options)
    from fpsc.generation.dedupe import check_duplicate

    if check_duplicate(conn, mcq.question, mcq.options,
                       token_threshold=float(
                           (config.settings().get("dedupe") or {}).get("token_threshold", 0.85)
                       )):
        return None
    question_id = db.next_question_id(conn)
    topic_name = mcq.topic
    if topic_id:
        topic = syllabus.topic_by_id(topic_id)
        if topic:
            topic_name = topic.name
    reference = source_reference or mcq.source_reference or ""
    from fpsc.sources import parse_source_reference

    source_folder, source_book = parse_source_reference(reference)
    conn.execute(
        "INSERT INTO questions(id, section, topic, topic_id, difficulty, question, "
        "options_json, correct_answer, explanation, source_type, source_reference, "
        "source_folder, source_book, verification_status, content_hash, normalized_hash) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            question_id, mcq.section, topic_name, topic_id or "", mcq.difficulty,
            mcq.question, json.dumps(mcq.options), mcq.correct_answer, mcq.explanation,
            source_type, reference, source_folder, source_book,
            verification_status, digest, normalized_question_hash(mcq.question),
        ),
    )
    conn.commit()
    return question_id


def bank_counts(conn, statuses: tuple[str, ...] = ("Verified",)) -> dict[tuple[str, str], int]:
    placeholders = ",".join("?" for _ in statuses)
    rows = conn.execute(
        f"SELECT topic_id, difficulty, COUNT(*) AS n FROM questions "
        f"WHERE verification_status IN ({placeholders}) GROUP BY topic_id, difficulty",
        statuses,
    ).fetchall()
    return {(row["topic_id"], row["difficulty"]): row["n"] for row in rows}


@dataclass
class GenerationProgress:
    generated: int = 0
    duplicates: int = 0
    failed: int = 0
    verified: int = 0
    remaining: int = 0
    requested: int = 0
    needs_review: int = 0
    errors: list[str] = field(default_factory=list)
    per_topic: dict[str, dict] = field(default_factory=dict)


def _retrieve_evidence(topic, difficulty: str, k: int = 6,
                       folders: list[str] | None = None) -> list[dict]:
    try:
        from fpsc.rag import retriever

        query = f"{topic.name} {difficulty} {' '.join(topic.subtopics[:5])}"
        return retriever.as_evidence(retriever.retrieve(topic.id, query, k=k, folders=folders))
    except Exception:  # noqa: BLE001 - RAG is optional until indexed
        return []


def _web_evidence(topic, difficulty: str, progress=None) -> list[dict]:
    try:
        from fpsc.research.evidence import collect_evidence

        return collect_evidence(f"{topic.name} {difficulty} library information science")
    except Exception as exc:  # noqa: BLE001 - web research is optional
        if progress:
            progress(f"Web research skipped: {exc}")
        return []


def _make_verifier(generator_client):
    """A second client, preferably on a different model than the generator."""
    from fpsc.llm.groq_client import GroqClient

    verifier = GroqClient()
    try:
        generator_model = (
            generator_client.resolve_model() if hasattr(generator_client, "resolve_model") else ""
        )
        verifier.model = verifier.resolve_verifier_model(generator_model)
    except Exception:  # noqa: BLE001 - fall back to the default model resolution
        verifier.model = None
    return verifier


def _safe_error(exc: Exception) -> str:
    """Error text for the UI with anything that looks like a key masked."""
    import re

    text = str(exc)
    text = re.sub(r"(sk-|gsk_|tvly-)[A-Za-z0-9_\-]+", r"\1***", text)
    text = re.sub(r"(api[_-]?key['\"]?\s*[:=]\s*['\"]?)[^'\",\s]+", r"\1***", text, flags=re.I)
    return text[:400]


def _generation_limits() -> tuple[int, int]:
    """Configured batch size (clamped to the token ceiling) and calls per quota."""
    llm = config.settings().get("llm") or {}
    batch = max(1, min(int(llm.get("generation_batch_size", MAX_PER_CALL)), MAX_PER_CALL))
    calls = max(1, int(llm.get("max_calls_per_quota", 6)))
    return batch, calls


def fill_shortages(
    conn,
    client,
    quotas: list[Quota],
    *,
    statuses: tuple[str, ...] = ("Verified",),
    verifier_client=None,
    use_evidence: bool = True,
    use_web: bool = False,
    folders: list[str] | None = None,
    reuse_window: int | None = None,
    allow_reuse: bool = False,
    source_mode: str = "auto",
    verify: bool = True,
    progress=None,
    max_calls_per_quota: int | None = None,
) -> GenerationProgress:
    """Generate only the questions that are actually missing (bank-first).

    Availability uses the same rules as exam selection: verification status,
    active reservations and completed usage. A failed quota no longer stops the
    other topics.
    """
    counts = availability.eligible_counts(conn, statuses, reuse_window, allow_reuse)
    result = GenerationProgress()
    verifier = verifier_client
    batch_ceiling, configured_calls = _generation_limits()
    call_limit = max_calls_per_quota or configured_calls
    llm_cfg = config.settings().get("llm") or {}
    verify_without_evidence = bool(llm_cfg.get("verify_without_evidence", False))

    for quota in quotas:
        topic = syllabus.topic_by_id(quota.topic_id)
        if topic is None:
            continue
        have = counts.get((quota.topic_id, quota.difficulty), 0)
        missing = quota.count - have
        stats = result.per_topic.setdefault(
            topic.name,
            {"target": quota.count, "available": have, "requested": 0, "generated": 0,
             "verified": 0, "needs_review": 0, "rejected": 0, "duplicates": 0,
             "invalid": 0, "failed": 0},
        )
        if missing <= 0:
            continue
        evidence: list[dict] = []
        evidence_origin = ""
        if source_mode in ("auto", "book"):
            evidence = _retrieve_evidence(topic, quota.difficulty, folders=folders) if use_evidence else []
            if evidence:
                evidence_origin = "book"
        if not evidence and source_mode in ("auto", "web") and (use_web or source_mode == "web"):
            evidence = _web_evidence(topic, quota.difficulty, progress)
            if evidence:
                evidence_origin = "web"
        calls = 0
        empty_streak = 0
        while missing > 0 and calls < call_limit:
            calls += 1
            batch = min(missing, batch_ceiling)
            stats["requested"] += batch
            result.requested += batch
            try:
                reasons: list[str] = []
                questions = generate_questions(
                    client, section=topic.section, topic_name=topic.name,
                    subtopics=list(topic.subtopics), difficulty=quota.difficulty,
                    count=batch, evidence=evidence or None,
                    evidence_required=bool(evidence), dropped_out=reasons,
                )
                stats["invalid"] += len(reasons)
            except Exception as exc:  # noqa: BLE001 - keep other topics going
                result.failed += 1
                stats["failed"] += 1
                message = f"{topic.name} / {quota.difficulty}: {_safe_error(exc)}"
                result.errors.append(message)
                if progress:
                    progress(message)
                if batch_ceiling > 1 and "max_tokens" in str(exc).lower():
                    batch_ceiling = max(1, batch_ceiling // 2)
                    continue
                break
            if not questions:
                empty_streak += 1
                batch_ceiling = max(1, batch_ceiling - 1)
                if progress:
                    progress(f"{topic.name} / {quota.difficulty}: model returned no usable questions")
                if empty_streak >= 3:
                    break
                continue
            empty_streak = 0
            for mcq in questions:
                saved = save_question(
                    conn, mcq, topic_id=topic.id,
                    source_type=(
                        "Uploaded Book" if evidence_origin == "book"
                        else "AI-Generated (web research)" if evidence_origin == "web"
                        else "AI-Generated (model knowledge)"
                    ),
                    source_reference=evidence[0]["source_reference"] if evidence else None,
                    verification_status="Needs Review",
                )
                if not saved:
                    result.duplicates += 1
                    stats["duplicates"] += 1
                    continue
                result.generated += 1
                stats["generated"] += 1
                missing -= 1
                outcome_verdict = ""
                if verify and (evidence or verify_without_evidence):
                    try:
                        from fpsc.generation.verifier import verify_and_store

                        if verifier is None:
                            verifier = _make_verifier(client)
                        try:
                            outcome = verify_and_store(
                                conn, verifier, saved, mcq, topic.name, evidence
                            )
                        except Exception:  # noqa: BLE001 - second model may be limited
                            if verifier is client:
                                raise
                            if progress:
                                progress(f"{topic.name}: verifier model failed, retrying with the generator model")
                            outcome = verify_and_store(
                                conn, client, saved, mcq, topic.name, evidence
                            )
                        outcome_verdict = outcome.verdict
                        result.verified += int(outcome_verdict == "Verified")
                        stats["verified"] += int(outcome_verdict == "Verified")
                        stats["rejected"] += int(outcome_verdict == "Rejected")
                    except Exception as exc:  # noqa: BLE001 - keep the question for review
                        message = f"{topic.name} / {quota.difficulty}: verification failed: {_safe_error(exc)}"
                        result.errors.append(message)
                        if progress:
                            progress(message)
                if outcome_verdict not in ("Verified", "Rejected"):
                    stats["needs_review"] += 1
                    result.needs_review += 1
            if progress:
                progress(f"{topic.name} / {quota.difficulty}: {missing} still missing")
    remaining_counts = availability.eligible_counts(conn, statuses, reuse_window, allow_reuse)
    result.remaining = sum(
        max(0, quota.count - remaining_counts.get(
            (quota.topic_id, quota.difficulty), 0))
        for quota in quotas
    )
    return result
