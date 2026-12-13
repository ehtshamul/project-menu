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
    with pytest.raises(ValueError):
        _generate(client)


class SequenceClient:
    def __init__(self, responses):
        self.responses = responses
        self.calls = 0
        self.prompts = []

    def complete_json(self, system, user, **kwargs):
        self.prompts.append(user)
        response = self.responses[min(self.calls, len(self.responses) - 1)]
        self.calls += 1
        return response


def test_retries_once_when_first_reply_is_unusable():
    bad = {"questions": [_question(section="Professional")]}
    good = {"questions": [_question()]}
    client = SequenceClient([bad, good])
    result = _generate(client)
    assert len(result) == 1
    assert client.calls == 2


def test_empty_reply_retries_with_context_hint():
    client = SequenceClient([{"questions": []}, {"questions": [_question()]}])
    result = _generate(client)
    assert len(result) == 1
    assert "examples, records" in client.prompts[1]


def test_raises_after_two_unusable_replies():
    client = SequenceClient([{"questions": []}, {"questions": []}])
    with pytest.raises(ValueError):
        _generate(client)
    assert client.calls == 2


def test_missing_questions_list_raises():
    with pytest.raises(ValueError):
        _generate(FakeClient({"unexpected": []}))


def test_count_is_respected():
    questions = [_question(question=f"Question number {i} about words?") for i in range(3)]
    result = _generate(FakeClient({"questions": questions}), count=2)
    assert len(result) == 2


class CapturingClient(FakeClient):
    def __init__(self, response):
        super().__init__(response)
        self.users = []

    def complete_json(self, system, user, **kwargs):
        self.users.append(user)
        return super().complete_json(system, user, **kwargs)


def test_extra_instructions_reach_the_prompt():
    client = CapturingClient({"questions": [_question()]})
    generator.generate_questions(
        client, section="english", topic_name="Vocabulary", subtopics=[],
        difficulty="Easy", count=1, extra_instructions="Prefer shorter questions",
    )
    assert "Prefer shorter questions" in client.users[0]


def test_fill_shortages_uses_configured_batch_size(tmp_path):
    """Regression: the batch-size helper must resolve config at runtime."""
    from fpsc import db
    from fpsc.generation import generator

    conn = db.connect(tmp_path / "fill.db")
    db.init_db(conn)
    quota = generator.Quota("professional", "classification", "Medium", 2)
    client = FakeClient({"questions": [_question(section="Professional", difficulty="Medium")]})
    progress = generator.fill_shortages(
        conn, client, [quota], statuses=("Verified",), use_evidence=False,
        max_calls_per_quota=1,
    )
    assert progress.generated >= 1
    assert generator._batch_size() <= generator.MAX_PER_CALL
    conn.close()
