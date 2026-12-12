"""Generation tolerates placeholder values and drops only invalid questions."""

import pytest

from fpsc import db
from fpsc.generation import generator
from fpsc.generation.blueprint import Quota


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


def test_alternative_questions_key_is_accepted():
    result = _generate(FakeClient({"mcqs": [_question()]}))
    assert len(result) == 1


def test_single_question_object_is_accepted():
    result = _generate(FakeClient(_question()))
    assert len(result) == 1


def test_count_is_respected():
    questions = [_question(question=f"Question number {i} about words?") for i in range(3)]
    result = _generate(FakeClient({"questions": questions}), count=2)
    assert len(result) == 2


def _conn(tmp_path):
    conn = db.connect(tmp_path / "gen.db")
    db.init_db(conn)
    db.sync_topics(conn)
    return conn


def _seed_verified(conn, qid, topic_id="classification", difficulty="Medium"):
    conn.execute(
        "INSERT INTO questions(id, section, topic, topic_id, difficulty, question, "
        "options_json, correct_answer, explanation, source_type, verification_status) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (qid, "Professional", topic_id.title(), topic_id, difficulty,
         f"Question {qid} about library science?",
         '{"A": "a", "B": "b", "C": "c", "D": "d"}', "B", "Because.",
         "AI-Generated", "Verified"),
    )
    conn.commit()


class FlakyClient:
    def __init__(self):
        self.calls = 0

    def complete_json(self, system, user, **kwargs):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("rate limited for key gsk_secret123")
        return {"questions": [_question(
            section="Professional", topic="Cataloguing: Theory and Practice",
            difficulty="Medium",
        )]}


def test_fill_shortages_continues_after_a_failed_topic(tmp_path):
    conn = _conn(tmp_path)
    result = generator.fill_shortages(
        conn, FlakyClient(),
        [Quota("professional", "classification", "Medium", 1),
         Quota("professional", "cataloguing", "Medium", 1)],
        use_evidence=False, max_calls_per_quota=2,
    )
    assert result.failed == 1
    assert result.generated == 1
    assert any("Classification" in error for error in result.errors)
    assert all("gsk_secret123" not in error for error in result.errors)


def test_fill_shortages_uses_available_counts(tmp_path):
    conn = _conn(tmp_path)
    _seed_verified(conn, "LIB-0001")
    conn.execute(
        "INSERT INTO mock_exams(id, mode, status) VALUES('EXAM-OLD','professional','submitted')"
    )
    conn.execute(
        "INSERT INTO question_usage(question_id, exam_id) VALUES('LIB-0001','EXAM-OLD')"
    )
    conn.commit()
    client = FakeClient({"questions": [_question(
        section="Professional", difficulty="Medium",
    )]})
    result = generator.fill_shortages(
        conn, client, [Quota("professional", "classification", "Medium", 1)],
        use_evidence=False,
    )
    assert result.requested == 1
    assert result.generated == 1
