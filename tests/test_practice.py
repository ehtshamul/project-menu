"""Practice items: multi-format generation, grading, progress and isolation."""

import pytest

from fpsc import db
from fpsc.auth import users
from fpsc.ingest import documents
from fpsc.learning import tutor
from fpsc.practice import service
from fpsc.rag import store


@pytest.fixture
def isolated_store(tmp_path, monkeypatch):
    import chromadb

    client = chromadb.PersistentClient(path=str(tmp_path / "chroma"))
    monkeypatch.setattr(store, "_client", lambda: client)
    return client


def _setup(tmp_path, isolated_store):
    conn = db.connect(tmp_path / "practice.db")
    db.init_db(conn)
    alice = users.create_user(conn, "alice", "password123")
    bob = users.create_user(conn, "bob", "password123")
    text = ("Dewey Decimal Classification groups library science under class 020. " * 60).encode()
    doc = documents.create_document(conn, alice.id, "ddc.txt", text)
    documents.process_document(conn, doc["id"], alice.id)
    documents.index_document(conn, doc["id"], alice.id)
    return conn, alice, bob, doc


def _generation_json():
    return {"items": [
        {"question_type": "MCQ", "topic": "DDC", "difficulty": "Medium",
         "prompt": "Which class covers library science?",
         "options": {"A": "020", "B": "300", "C": "500", "D": "900"},
         "answer_key": "A", "model_answer": "020", "rubric": []},
        {"question_type": "Short answer", "topic": "DDC", "difficulty": "Medium",
         "prompt": "Explain what class 020 covers.", "options": {},
         "answer_key": "Library science",
         "model_answer": "Library and information science.",
         "rubric": ["library science"]},
        {"question_type": "MCQ", "topic": "Broken", "difficulty": "Medium",
         "prompt": "This one is invalid", "options": {"A": "x"}, "answer_key": "Z"},
    ]}


class FakeClient:
    model = "fake"

    def __init__(self, generation=None, grade=None, chat_reply="General explanation."):
        self.generation = generation
        self.grade = grade
        self.chat_reply = chat_reply
        self.calls = []

    def complete_json(self, system, user, **kwargs):
        self.calls.append(system)
        return self.grade if "grade" in system.lower() else self.generation

    def complete_chat(self, messages, **kwargs):
        self.calls.append(messages[-1]["content"])
        return self.chat_reply


def test_generate_items_validates_and_saves(tmp_path, isolated_store):
    conn, alice, _, doc = _setup(tmp_path, isolated_store)
    items = service.generate_items(
        conn, alice.id, FakeClient(generation=_generation_json()),
        document_id=doc["id"], question_types=["MCQ", "Short answer"], count=5,
    )
    assert [item["question_type"] for item in items] == ["MCQ", "Short answer"]
    stored = service.list_items(conn, alice.id)
    assert len(stored) == 2
    assert all(row["user_id"] == alice.id for row in stored)


def test_objective_grading_is_deterministic(tmp_path, isolated_store):
    conn, alice, _, _ = _setup(tmp_path, isolated_store)
    item = service.generate_items(
        conn, alice.id, FakeClient(generation=_generation_json()),
        question_types=["MCQ"], count=1,
    )[0]
    client = FakeClient()

    right = service.evaluate_item(conn, alice.id, item["id"], "A", client)
    assert right["verdict"] == "correct" and right["score"] == 100
    wrong = service.evaluate_item(conn, alice.id, item["id"], "B", client)
    assert wrong["verdict"] == "incorrect" and wrong["score"] == 0
    assert client.calls == []  # no LLM call for objective questions


def test_subjective_grading_records_attempt_and_gap(tmp_path, isolated_store):
    conn, alice, _, _ = _setup(tmp_path, isolated_store)
    item = service.generate_items(
        conn, alice.id, FakeClient(generation=_generation_json()),
        question_types=["Short answer"], count=1,
    )[0]
    grade = {"verdict": "incorrect", "score": 20, "feedback": "You missed the scope.",
             "model_answer": "Library and information science."}

    result = service.evaluate_item(conn, alice.id, item["id"], "It is about books.",
                                   FakeClient(grade=grade))
    assert result["verdict"] == "incorrect"
    assert "Model answer" in result["feedback"]
    attempts = conn.execute("SELECT COUNT(*) FROM practice_attempts").fetchone()[0]
    assert attempts == 1
    gaps = tutor.list_gaps(conn, alice.id)
    assert gaps and gaps[0]["topic"] == "DDC"


def test_progress_aggregates_by_type(tmp_path, isolated_store):
    conn, alice, _, _ = _setup(tmp_path, isolated_store)
    items = service.generate_items(
        conn, alice.id, FakeClient(generation=_generation_json()),
        question_types=["MCQ", "Short answer"], count=2,
    )
    service.evaluate_item(conn, alice.id, items[0]["id"], "A", FakeClient())
    service.evaluate_item(
        conn, alice.id, items[1]["id"], "books",
        FakeClient(grade={"verdict": "partially_correct", "score": 50,
                          "feedback": "Partly.", "model_answer": "LIS"}),
    )
    data = service.progress(conn, alice.id)
    assert data["MCQ"]["accuracy"] == 100
    assert data["Short answer"]["partial"] == 1


def test_items_are_isolated_per_user(tmp_path, isolated_store):
    conn, alice, bob, _ = _setup(tmp_path, isolated_store)
    item = service.generate_items(
        conn, alice.id, FakeClient(generation=_generation_json()),
        question_types=["MCQ"], count=1,
    )[0]
    assert service.get_item(conn, item["id"], bob.id) is None
    with pytest.raises(ValueError):
        service.evaluate_item(conn, bob.id, item["id"], "A", FakeClient())


def test_ask_own_question_uses_documents(tmp_path, isolated_store):
    conn, alice, _, _ = _setup(tmp_path, isolated_store)
    outcome = service.ask_question(
        conn, alice.id, "What does 020 mean?", FakeClient(chat_reply="020 is library science.")
    )
    assert outcome["answer"] == "020 is library science."
    assert outcome["sources"]
