"""Independent solve and evidence check for generated MCQs."""

from __future__ import annotations

import json

from fpsc.llm.prompts import verification_prompt
from fpsc.llm.schemas import MCQ, VerificationResult
from fpsc.rag import retriever


def verify_question(
    client,
    mcq: MCQ,
    topic_name: str,
    evidence: list[dict] | None = None,
) -> VerificationResult:
    """Ask a second model call to solve the question without the key, then judge it."""
    system, user = verification_prompt(
        question=mcq.question, options=mcq.options, topic_name=topic_name,
        evidence=evidence,
    )
    data = client.complete_json(system, user, max_tokens=900)
    try:
        result = VerificationResult.model_validate(data)
    except Exception:  # noqa: BLE001 - malformed verifier output
        return VerificationResult(
            independent_answer="Unsure", agrees_with_key=False, evidence_supported=False,
            alternatives_unsupported=False, verdict="Needs Review",
            notes="Verifier returned malformed JSON.",
        )

    # Enforce consistency: the independent answer must match the key, and the
    # evidence checks must pass, before a question can be Verified.
    if result.independent_answer != mcq.correct_answer:
        result.agrees_with_key = False
    if not (result.agrees_with_key and result.evidence_supported and result.alternatives_unsupported):
        if result.verdict == "Verified":
            result.verdict = "Needs Review"
    # A Verified question must cite the passage that supports it.
    if evidence and result.verdict == "Verified" and not result.evidence_quote.strip():
        result.verdict = "Needs Review"
        result.notes = (result.notes + " No evidence quote was provided.").strip()
    return result


def verify_and_store(
    conn,
    client,
    question_id: str,
    mcq: MCQ,
    topic_name: str,
    evidence: list[dict] | None = None,
) -> VerificationResult:
    result = verify_question(client, mcq, topic_name, evidence)
    conn.execute(
        "UPDATE questions SET verification_status=?, verification_json=? WHERE id=?",
        (result.verdict, result.model_dump_json(), question_id),
    )
    conn.commit()
    return result


def evidence_for(topic_id: str | None, query: str, k: int = 6) -> list[dict]:
    chunks = retriever.retrieve(topic_id, query, k=k)
    return retriever.as_evidence(chunks)
