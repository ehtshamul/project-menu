"""Verifier logic: disagreement or missing evidence downgrades a question."""

from fpsc.generation import verifier
from fpsc.llm.schemas import MCQ


class FakeClient:
    def __init__(self, response):
        self.response = response

    def complete_json(self, system, user, **kwargs):
        return self.response


def _mcq():
    return MCQ(
        section="Professional",
        topic="Classification: Theory and Practice",
        difficulty="Medium",
        question="Which DDC class covers library and information science?",
        options={"A": "000", "B": "020", "C": "300", "D": "500"},
        correct_answer="B",
        explanation="020 is the DDC class for Library and Information Sciences.",
    )


def _response(**overrides):
    data = {
        "independent_answer": "B",
        "agrees_with_key": True,
        "evidence_supported": True,
        "alternatives_unsupported": True,
        "verdict": "Verified",
        "notes": "Supported by the book text.",
    }
    data.update(overrides)
    return data


_EVIDENCE = [{"text": "020 is the DDC class for Library Science.", "source_reference": "book, p. 1"}]


def test_full_agreement_is_verified():
    result = verifier.verify_question(
        FakeClient(_response(evidence_quote="020 is the DDC class for Library Science.")),
        _mcq(), "Classification", evidence=_EVIDENCE,
    )
    assert result.verdict == "Verified"


def test_no_evidence_is_never_verified():
    result = verifier.verify_question(FakeClient(_response()), _mcq(), "Classification")
    assert result.verdict == "Needs Review"
    assert result.evidence_supported is False
    assert result.evidence_quote == ""


def test_unsure_answer_never_agrees():
    result = verifier.verify_question(
        FakeClient(_response(independent_answer="Unsure", agrees_with_key=True)),
        _mcq(), "Classification",
    )
    assert result.agrees_with_key is False
    assert result.verdict == "Needs Review"


def test_inconsistent_rejection_is_normalised():
    result = verifier.verify_question(
        FakeClient(_response(verdict="Rejected", evidence_quote="020 is the DDC class.")),
        _mcq(), "Classification", evidence=_EVIDENCE,
    )
    assert result.verdict == "Needs Review"


def test_disagreement_downgrades():
    result = verifier.verify_question(
        FakeClient(_response(independent_answer="C")), _mcq(), "Classification"
    )
    assert result.agrees_with_key is False
    assert result.verdict == "Needs Review"


def test_missing_evidence_downgrades():
    result = verifier.verify_question(
        FakeClient(_response(evidence_supported=False)), _mcq(), "Classification"
    )
    assert result.verdict == "Needs Review"


def test_malformed_verifier_output():
    result = verifier.verify_question(FakeClient({"unexpected": True}), _mcq(), "Classification")
    assert result.verdict == "Needs Review"
    assert result.independent_answer == "Unsure"


class FailingClient:
    def complete_json(self, system, user, **kwargs):
        from fpsc.llm.groq_client import LLMError

        raise LLMError("Groq returned malformed JSON.", raw='{"broken": ', attempts=2)


def test_llm_failure_keeps_diagnostics_and_review_status():
    result = verifier.verify_question(FailingClient(), _mcq(), "Classification")
    assert result.verdict == "Needs Review"
    assert result.attempts == 2
    assert result.raw_response == '{"broken": '
    assert "malformed JSON" in result.error


_EVIDENCE = [{"text": "020 is the DDC class for Library Science.", "source_reference": "book, p. 1"}]


def test_verified_requires_evidence_quote():
    result = verifier.verify_question(
        FakeClient(_response(evidence_quote="")), _mcq(), "Classification", evidence=_EVIDENCE
    )
    assert result.verdict == "Needs Review"
    assert "quote" in result.notes.lower()


def test_verified_with_evidence_quote():
    result = verifier.verify_question(
        FakeClient(_response(evidence_quote="020 is the DDC class for Library Science.")),
        _mcq(), "Classification", evidence=_EVIDENCE,
    )
    assert result.verdict == "Verified"
