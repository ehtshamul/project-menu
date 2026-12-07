"""MCQ schema validation catches malformed model output."""

import pytest
from pydantic import ValidationError

from fpsc.llm.schemas import MCQ


def _valid(**overrides):
    data = {
        "section": "Professional",
        "topic": "Classification: Theory and Practice",
        "difficulty": "Medium",
        "question": "Which DDC class covers library science?",
        "options": {"A": "000", "B": "020", "C": "300", "D": "500"},
        "correct_answer": "B",
        "explanation": "020 is the DDC class for Library and Information Sciences.",
    }
    data.update(overrides)
    return data


def test_valid_mcq():
    mcq = MCQ(**_valid())
    assert mcq.correct_answer == "B"


def test_rejects_missing_option():
    with pytest.raises(ValidationError):
        MCQ(**_valid(options={"A": "000", "B": "020", "C": "300"}))


def test_rejects_duplicate_options():
    with pytest.raises(ValidationError):
        MCQ(**_valid(options={"A": "020", "B": "020", "C": "300", "D": "500"}))


def test_rejects_answer_not_in_options():
    with pytest.raises(ValidationError):
        MCQ(**_valid(correct_answer="D", options={"A": "000", "B": "020", "C": "300", "D": ""}))


def test_rejects_short_question():
    with pytest.raises(ValidationError):
        MCQ(**_valid(question="Short?"))
