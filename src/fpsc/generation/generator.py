"""MCQ generation via Groq, validation, and bank-first shortage filling."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

from pydantic import ValidationError

from fpsc import db, syllabus
from fpsc.generation.blueprint import Quota
from fpsc.generation.dedupe import content_hash, normalized_question_hash
from fpsc.llm.prompts import generation_prompt
from fpsc.llm.schemas import MCQ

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
) -> list[MCQ]:
    """Ask the model for MCQs and keep only schema-valid, on-quota questions."""
    system, user = generation_prompt(
        section=section, topic_name=topic_name, subtopics=subtopics,
        difficulty=difficulty, count=count, evidence=evidence,
        evidence_required=evidence_required,
    )
    data = client.complete_json(system, user, max_tokens=max(1600, count * 900))
    raw_questions = data.get("questions") if isinstance(data, dict) else None
    if not isinstance(raw_questions, list):
        raise ValueError("Model returned JSON without a 'questions' list.")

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

    if check_duplicate(conn, mcq.question, mcq.options):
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
    errors: list[str] = field(default_factory=list)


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
    verify: bool = True,
    progress=None,
    max_calls_per_quota: int = 3,
) -> GenerationProgress:
    """Generate only the missing questions for each quota (bank-first)."""
    counts = bank_counts(conn, statuses)
    result = GenerationProgress()
    verifier = verifier_client
    for quota in quotas:
        topic = syllabus.topic_by_id(quota.topic_id)
        if topic is None:
            continue
        have = counts.get((quota.topic_id, quota.difficulty), 0)
        missing = quota.count - have
        if missing <= 0:
            continue
        evidence = _retrieve_evidence(topic, quota.difficulty, folders=folders) if use_evidence else []
        if not evidence and use_web:
            evidence = _web_evidence(topic, quota.difficulty, progress)
        calls = 0
        while missing > 0 and calls < max_calls_per_quota:
            calls += 1
            batch = min(missing, MAX_PER_CALL)
            try:
                questions = generate_questions(
                    client, section=topic.section, topic_name=topic.name,
                    subtopics=list(topic.subtopics), difficulty=quota.difficulty,
                    count=batch, evidence=evidence or None,
                    evidence_required=bool(evidence),
                )
            except Exception as exc:  # noqa: BLE001 - keep going on one failed batch
                result.failed += 1
                message = f"{topic.name} / {quota.difficulty}: {exc}"
                result.errors.append(message)
                if progress:
                    progress(message)
                break
            for mcq in questions:
                saved = save_question(
                    conn, mcq, topic_id=topic.id,
                    source_type="Uploaded Book" if evidence else "AI-Generated (model knowledge)",
                    source_reference=evidence[0]["source_reference"] if evidence else None,
                    verification_status="Needs Review",
                )
                if saved:
                    result.generated += 1
                    missing -= 1
                    if evidence and verify:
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
                            result.verified += int(outcome.verdict == "Verified")
                        except Exception as exc:  # noqa: BLE001 - keep the question for review
                            message = f"{topic.name} / {quota.difficulty}: verification failed: {exc}"
                            result.errors.append(message)
                            if progress:
                                progress(message)
                else:
                    result.duplicates += 1
            if progress:
                progress(f"{topic.name} / {quota.difficulty}: {missing} still missing")
            if not questions:
                break
    result.remaining = sum(
        max(0, quota.count - bank_counts(conn, statuses).get(
            (quota.topic_id, quota.difficulty), 0))
        for quota in quotas
    )
    return result
