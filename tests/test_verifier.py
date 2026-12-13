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


def test_full_agreement_is_verified():
    result = verifier.verify_question(FakeClient(_response()), _mcq(), "Classification")
    assert result.verdict == "Verified"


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


class SequenceClient:
    def __init__(self, responses):
        self.responses = responses
        self.calls = 0

    def complete_json(self, system, user, **kwargs):
        response = self.responses[min(self.calls, len(self.responses) - 1)]
        self.calls += 1
        return response


def test_quote_mismatch_is_retried_once():
    wrong_quote = _response(evidence_quote="a passage that is not in the text")
    right_quote = _response(evidence_quote="020 is the DDC class for Library Science.")
    client = SequenceClient([wrong_quote, right_quote])
    result = verifier.verify_question(client, _mcq(), "Classification", evidence=_EVIDENCE)
    assert result.verdict == "Verified"
    assert client.calls == 2


def test_quote_mismatch_downgrades_after_retry():
    wrong_quote = _response(evidence_quote="a passage that is not in the text")
    client = SequenceClient([wrong_quote, wrong_quote])
    result = verifier.verify_question(client, _mcq(), "Classification", evidence=_EVIDENCE)
    assert result.verdict == "Needs Review"
    assert client.calls == 2
