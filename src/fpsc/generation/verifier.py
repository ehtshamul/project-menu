"""Independent solve and evidence check for generated MCQs."""

from __future__ import annotations

import logging

from fpsc import config
from fpsc.llm.prompts import verification_prompt
from fpsc.llm.schemas import MCQ, VerificationResult
from fpsc.rag import retriever

log = logging.getLogger(__name__)

DEFAULT_VERIFICATION_TOKENS = 1500


def _verification_tokens() -> int:
    llm = config.settings().get("llm") or {}
    return int(llm.get("verification_max_tokens", DEFAULT_VERIFICATION_TOKENS))


def _normalize(result: VerificationResult, mcq: MCQ,
               evidence: list[dict] | None) -> VerificationResult:
    """Force the verdict fields to be logically consistent with each other."""
    if result.independent_answer in ("Unsure", "") or (
        result.independent_answer != mcq.correct_answer
    ):
        result.agrees_with_key = False
    if not evidence:
        # Requirement: never Verified without real supporting evidence.
        result.evidence_supported = False
        result.evidence_quote = ""

    can_verify = (
        result.agrees_with_key
        and result.evidence_supported
        and result.alternatives_unsupported
        and bool(result.evidence_quote.strip() if evidence else False)
    )
    if result.verdict == "Verified" and not can_verify:
        reasons = []
        if not result.agrees_with_key:
            reasons.append("independent answer does not match the key")
        if not result.evidence_supported:
            reasons.append("evidence not supported")
        if not result.alternatives_unsupported:
            reasons.append("alternatives not ruled out")
        if evidence and not result.evidence_quote.strip():
            reasons.append("no evidence quote")
        result.verdict = "Needs Review"
        result.notes = (result.notes + " Downgraded: " + "; ".join(reasons) + ".").strip()
    if result.verdict == "Rejected" and result.agrees_with_key and result.alternatives_unsupported:
        # Contradictory: the model says the key is the only defensible answer yet rejects it.
        result.verdict = "Needs Review"
        result.notes = (result.notes + " Verdict normalised: inconsistent rejection.").strip()
    return result


def _error_result(exc: Exception) -> VerificationResult:
    raw = getattr(exc, "raw", "") or ""
    attempts = int(getattr(exc, "attempts", 0) or 0)
    return VerificationResult(
        independent_answer="Unsure",
        agrees_with_key=False,
        evidence_supported=False,
        alternatives_unsupported=False,
        verdict="Needs Review",
        notes=f"Verification failed after {attempts or '?'} attempt(s): {str(exc)[:1000]}",
        error=str(exc)[:1500],
        raw_response=raw[:6000],
        attempts=attempts,
    )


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
    try:
        data = client.complete_json(
            system, user,
            max_tokens=_verification_tokens(),
            schema=VerificationResult.model_json_schema(),
            schema_name="verification",
            response_model=VerificationResult,
        )
        result = VerificationResult.model_validate(data)
    except Exception as exc:  # noqa: BLE001 - never accept a broken verifier answer
        log.warning(
            "Verification error for question %r: %s",
            mcq.question[:80], exc,
        )
        return _error_result(exc)
    return _normalize(result, mcq, evidence)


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
