"""Teacher Mode and Student Mode: persistence, grading, gaps and isolation."""

import pytest

from fpsc import db
from fpsc.auth import users
from fpsc.chat import service
from fpsc.ingest import documents
from fpsc.learning import tutor
from fpsc.rag import store


@pytest.fixture
def isolated_store(tmp_path, monkeypatch):
    import chromadb

    client = chromadb.PersistentClient(path=str(tmp_path / "chroma"))
    monkeypatch.setattr(store, "_client", lambda: client)
    return client


def _setup(tmp_path, isolated_store):
    conn = db.connect(tmp_path / "learn.db")
    db.init_db(conn)
    alice = users.create_user(conn, "alice", "password123")
    bob = users.create_user(conn, "bob", "password123")
    text = ("Dewey Decimal Classification groups library science under class 020. " * 60).encode()
    doc = documents.create_document(conn, alice.id, "ddc.txt", text)
    documents.process_document(conn, doc["id"], alice.id)
    documents.index_document(conn, doc["id"], alice.id)
    return conn, alice, bob


class QueuedClient:
    model = "fake"

    def __init__(self, jsons=None, reply="Teacher explanation."):
        self.jsons = list(jsons or [])
        self.reply = reply
        self.prompts = []

    def complete_json(self, system, user, **kwargs):
        self.prompts.append(user)
        return self.jsons.pop(0)

    def complete_chat(self, messages, **kwargs):
        self.prompts.append(messages[-1]["content"])
        return self.reply


def _question_json():
    return {
        "question": "What DDC class covers library science?",
        "expected_answer": "020", "key_points": ["020"], "topic": "DDC",
    }


def _grade_json(verdict="incorrect", score=10):
    return {
        "verdict": verdict, "score": score, "feedback": "You missed the number.",
        "model_answer": "020", "topic": "DDC",
    }


def test_teacher_turn_persists_messages(tmp_path, isolated_store):
    conn, alice, _ = _setup(tmp_path, isolated_store)
    conversation = service.create_conversation(conn, alice.id, mode="teacher")
    outcome = tutor.teacher_turn(conn, alice.id, conversation["id"], "Explain DDC",
                                QueuedClient())
    assert outcome["reply"] == "Teacher explanation."
    stored = service.messages(conn, conversation["id"], alice.id)
    assert [message["role"] for message in stored] == ["user", "assistant"]


def test_student_mode_asks_then_grades_and_records_gap(tmp_path, isolated_store):
    conn, alice, _ = _setup(tmp_path, isolated_store)
    conversation = service.create_conversation(conn, alice.id, mode="student")

    first = tutor.student_turn(conn, alice.id, conversation["id"], "start",
                               QueuedClient([_question_json()]))
    assert first["evaluation"] is None
    pending = tutor._pending_question(conn, conversation["id"])
    assert pending and pending["awaiting_answer"]

    second = tutor.student_turn(
        conn, alice.id, conversation["id"], "It is class 500",
        QueuedClient([_grade_json("incorrect", 10), _question_json()]),
    )
    assert second["evaluation"]["verdict"] == "incorrect"
    assert tutor._pending_question(conn, conversation["id"]) is not None
    gaps = tutor.list_gaps(conn, alice.id)
    assert gaps and gaps[0]["topic"] == "DDC"
    assert gaps[0]["misses"] == 2


def test_learning_sessions_are_isolated(tmp_path, isolated_store):
    conn, alice, bob = _setup(tmp_path, isolated_store)
    conversation = service.create_conversation(conn, alice.id, mode="teacher")
    with pytest.raises(ValueError):
        tutor.teacher_turn(conn, bob.id, conversation["id"], "Explain", QueuedClient())
    assert tutor.list_gaps(conn, bob.id) == []


def test_conversations_are_separated_by_mode(tmp_path, isolated_store):
    conn, alice, _ = _setup(tmp_path, isolated_store)
    service.create_conversation(conn, alice.id, mode="teacher")
    service.create_conversation(conn, alice.id, mode="chat")
    assert len(service.list_conversations(conn, alice.id, mode="teacher")) == 1
    assert len(service.list_conversations(conn, alice.id, mode="chat")) == 1
