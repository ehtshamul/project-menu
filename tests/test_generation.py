"""Generation tolerates placeholder values and drops only invalid questions."""

import pytest

from fpsc.generation import generator


class FakeClient:
    def __init__(self, response):
        self.response = response

    def complete_json(self, system, user, **kwargs):
        return self.response


def _question(**overrides):
    data = {
        "section": "English",
        "topic": "Vocabulary",
        "difficulty": "Easy",
        "question": "Choose the synonym of 'abundant'.",
        "options": {"A": "scarce", "B": "plentiful", "C": "rare", "D": "tiny"},
        "correct_answer": "B",
        "explanation": "Abundant means plentiful.",
    }
    data.update(overrides)
    return data


def _generate(client, count=1, difficulty="Easy"):
    return generator.generate_questions(
        client, section="english", topic_name="Vocabulary", subtopics=[],
        difficulty=difficulty, count=count,
    )


def test_placeholder_section_is_coerced():
    client = FakeClient({"questions": [_question(section="English|Professional")]})
    result = _generate(client)
    assert len(result) == 1
    assert result[0].section == "English"


def test_placeholder_difficulty_is_coerced():
    client = FakeClient({"questions": [_question(difficulty="Easy|Medium|Hard")]})
    result = _generate(client)
    assert len(result) == 1
    assert result[0].difficulty == "Easy"


def test_invalid_question_does_not_discard_batch():
    bad = _question(options={"A": "same", "B": "same", "C": "other", "D": "last"})
    good = _question(question="Which word means 'plentiful'?")
    result = _generate(FakeClient({"questions": [bad, good]}))
    assert [q.question for q in result] == ["Which word means 'plentiful'?"]


def test_wrong_section_is_dropped():
    client = FakeClient({"questions": [_question(section="Professional")]})
    assert _generate(client) == []


def test_missing_questions_list_raises():
    with pytest.raises(ValueError):
        _generate(FakeClient({"unexpected": []}))


def test_count_is_respected():
    questions = [_question(question=f"Question number {i} about words?") for i in range(3)]
    result = _generate(FakeClient({"questions": questions}), count=2)
    assert len(result) == 2
