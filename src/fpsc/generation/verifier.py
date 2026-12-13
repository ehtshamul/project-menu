"""Independent solve and evidence check for generated MCQs."""

from __future__ import annotations

import json

from fpsc.llm.prompts import verification_prompt
from fpsc.llm.schemas import MCQ, VerificationResult
from fpsc.rag import retriever


def _judge(client, mcq: MCQ, topic_name: str, evidence: list[dict] | None,
           extra: str = "") -> VerificationResult:
    system, user = verification_prompt(
        question=mcq.question, options=mcq.options, topic_name=topic_name,
        evidence=evidence,
    )
    if extra:
        user += f"\n\n{extra}"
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
    return result


def verify_question(
    client,
    mcq: MCQ,
    topic_name: str,
    evidence: list[dict] | None = None,
) -> VerificationResult:
    """Ask a second model call to solve the question without the key, then judge it."""
    result = _judge(client, mcq, topic_name, evidence)

    # A Verified question must cite the passage that supports it, and that
    # passage must actually appear in the retrieved evidence. One retry asks
    # for an exact quote before the question is downgraded.
    if evidence and result.verdict == "Verified":
        if not result.evidence_quote.strip():
            result.verdict = "Needs Review"
            result.notes = (result.notes + " No evidence quote was provided.").strip()
        elif not _quote_supported(result.evidence_quote, evidence):
            retry = _judge(
                client, mcq, topic_name, evidence,
                extra="Your previous evidence_quote was not found in the reference data. "
                      "Copy one short exact passage from it into evidence_quote.",
            )
            if retry.verdict == "Verified" and _quote_supported(retry.evidence_quote, evidence):
                return retry
            result.verdict = "Needs Review"
            result.notes = (
                result.notes + " The quoted evidence was not found in the retrieved text."
            ).strip()
    return result


def _quote_supported(quote: str, evidence: list[dict], minimum: float = 0.7) -> bool:
    """At least `minimum` of the quote's meaningful words must occur in the evidence."""
    from fpsc.generation.dedupe import token_set

    quoted = token_set(quote)
    if not quoted:
        return False
    corpus = token_set(" ".join(item.get("text", "") for item in evidence))
    return len(quoted & corpus) / len(quoted) >= minimum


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
