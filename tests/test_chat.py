"""Document chat: conversation isolation, RAG grounding and citations."""

import pytest

from fpsc import db
from fpsc.auth import users
from fpsc.chat import service
from fpsc.ingest import documents
from fpsc.rag import store


@pytest.fixture
def isolated_store(tmp_path, monkeypatch):
    import chromadb

    client = chromadb.PersistentClient(path=str(tmp_path / "chroma"))
    monkeypatch.setattr(store, "_client", lambda: client)
    return client


class FakeClient:
    model = "fake-chat"

    def __init__(self, reply="Library science is 020 [ddc-notes, p. 1]."):
        self.reply = reply
        self.calls: list[list[dict]] = []

    def complete_chat(self, messages, **kwargs):
        self.calls.append(messages)
        return self.reply


def _setup(tmp_path, isolated_store):
    conn = db.connect(tmp_path / "chat.db")
    db.init_db(conn)
    alice = users.create_user(conn, "alice", "password123")
    bob = users.create_user(conn, "bob", "password123")
    text = ("Dewey Decimal Classification groups library science under class 020. " * 60).encode()
    doc = documents.create_document(conn, alice.id, "ddc-notes.txt", text)
    documents.process_document(conn, doc["id"], alice.id)
    documents.index_document(conn, doc["id"], alice.id)
    return conn, alice, bob, doc


def test_conversation_crud_and_isolation(tmp_path):
    conn = db.connect(tmp_path / "chat.db")
    db.init_db(conn)
    alice = users.create_user(conn, "alice", "password123")
    bob = users.create_user(conn, "bob", "password123")

    conversation = service.create_conversation(conn, alice.id, title="First chat")
    assert service.get_conversation(conn, conversation["id"], bob.id) is None
    assert [c["id"] for c in service.list_conversations(conn, alice.id)] == [conversation["id"]]

    assert service.rename_conversation(conn, conversation["id"], alice.id, "Renamed")
    assert service.get_conversation(conn, conversation["id"], alice.id)["title"] == "Renamed"
    assert service.delete_conversation(conn, conversation["id"], bob.id) is False
    assert service.delete_conversation(conn, conversation["id"], alice.id) is True
    assert service.list_conversations(conn, alice.id) == []


def test_answer_is_grounded_with_citations(tmp_path, isolated_store):
    conn, alice, _, doc = _setup(tmp_path, isolated_store)
    conversation = service.create_conversation(conn, alice.id, title="DDC")
    client = FakeClient()

    outcome = service.answer(
        conn, alice.id, conversation["id"],
        "Which DDC class covers library science?", client,
    )

    assert outcome["grounded"] is True
    assert outcome["citations"]
    assert outcome["citations"][0]["page"] == 1
    assert outcome["citations"][0]["title"] == "ddc-notes"
    prompt = client.calls[0]
    assert prompt[0]["role"] == "system"
    assert "<reference_data>" in prompt[-1]["content"]

    stored = service.messages(conn, conversation["id"], alice.id)
    assert [m["role"] for m in stored] == ["user", "assistant"]
    assert stored[1]["citations"]


def test_general_mode_does_not_retrieve(tmp_path, isolated_store):
    conn, alice, _, _ = _setup(tmp_path, isolated_store)
    conversation = service.create_conversation(conn, alice.id)
    client = FakeClient(reply="2 + 2 = 4.")

    outcome = service.answer(conn, alice.id, conversation["id"], "What is 2+2?",
                             client, general=True)

    assert outcome["general"] is True
    assert outcome["citations"] == []
    assert "<reference_data>" not in client.calls[0][-1]["content"]


def test_other_users_cannot_use_or_read_conversation(tmp_path, isolated_store):
    conn, alice, bob, _ = _setup(tmp_path, isolated_store)
    conversation = service.create_conversation(conn, alice.id)
    with pytest.raises(ValueError):
        service.answer(conn, bob.id, conversation["id"], "Hello?", FakeClient())
    assert service.messages(conn, conversation["id"], bob.id) == []


def test_no_documents_gives_honest_reply(tmp_path, isolated_store):
    conn = db.connect(tmp_path / "chat.db")
    db.init_db(conn)
    alice = users.create_user(conn, "alice", "password123")
    conversation = service.create_conversation(conn, alice.id)
    client = FakeClient()

    outcome = service.answer(conn, alice.id, conversation["id"], "Anything?", client)

    assert outcome["grounded"] is False
    assert outcome["general_fallback"] is True
    assert "Not found in your documents" in outcome["answer"]
    assert client.calls  # the model is asked to help with general knowledge


def test_feedback_personalises_next_answer(tmp_path, isolated_store):
    conn, alice, _, _ = _setup(tmp_path, isolated_store)
    conversation = service.create_conversation(conn, alice.id)
    service.answer(conn, alice.id, conversation["id"], "Which DDC class?", FakeClient())
    assistant = service.messages(conn, conversation["id"], alice.id)[-1]
    service.add_feedback(conn, alice.id, "message", assistant["id"], "down",
                         "Too long, use shorter answers")

    block = service.personalisation_block(conn, alice.id)
    assert "Too long" in block
    assert service.style_notes(conn, alice.id) == "Too long, use shorter answers"

    client = FakeClient()
    service.answer(conn, alice.id, conversation["id"], "And cataloguing?", client)
    assert "Too long" in client.calls[-1][0]["content"]


def test_feedback_for_returns_latest_rating(tmp_path):
    conn = db.connect(tmp_path / "chat.db")
    db.init_db(conn)
    alice = users.create_user(conn, "alice", "password123")
    service.add_feedback(conn, alice.id, "question", "LIB-0001", "up")
    service.add_feedback(conn, alice.id, "question", "LIB-0001", "down", "wrong answer")
    latest = service.feedback_for(conn, "question", ["LIB-0001"])["LIB-0001"]
    assert latest["rating"] == "down"
    assert latest["comment"] == "wrong answer"


def test_irrelevant_hits_fall_back_to_general(monkeypatch, tmp_path):
    conn = db.connect(tmp_path / "chat.db")
    db.init_db(conn)
    alice = users.create_user(conn, "alice", "password123")
    conversation = service.create_conversation(conn, alice.id)
    monkeypatch.setattr(
        service.documents, "search_documents",
        lambda *args, **kwargs: [{
            "text": "unrelated library text", "distance": 2.0,
            "metadata": {"document_id": "doc", "page_number": 1},
        }],
    )
    client = FakeClient(reply="Paris is the capital of France.")
    outcome = service.answer(conn, alice.id, conversation["id"], "Capital of France?", client)

    assert outcome["general_fallback"] is True
    assert "Not found in your documents" in outcome["answer"]
    assert outcome["citations"] == []


def test_relevant_hits_stay_grounded(monkeypatch, tmp_path):
    conn = db.connect(tmp_path / "chat.db")
    db.init_db(conn)
    alice = users.create_user(conn, "alice", "password123")
    conversation = service.create_conversation(conn, alice.id)
    monkeypatch.setattr(
        service.documents, "search_documents",
        lambda *args, **kwargs: [{
            "text": "Dewey places library science in 020.", "distance": 0.5,
            "metadata": {"document_id": "doc", "page_number": 3},
        }],
    )
    outcome = service.answer(conn, alice.id, conversation["id"], "DDC for library science?",
                             FakeClient())

    assert outcome["grounded"] is True
    assert outcome["citations"][0]["page"] == 3


def test_regenerate_replaces_last_exchange(tmp_path, isolated_store):
    conn, alice, _, _ = _setup(tmp_path, isolated_store)
    conversation = service.create_conversation(conn, alice.id)
    service.answer(conn, alice.id, conversation["id"], "Which DDC class?",
                   FakeClient(reply="first answer"))
    service.regenerate(conn, alice.id, conversation["id"], FakeClient(reply="second answer"))
    stored = service.messages(conn, conversation["id"], alice.id)
    assert [m["role"] for m in stored] == ["user", "assistant"]
    assert stored[1]["content"].endswith("second answer")
    assert "first answer" not in stored[1]["content"]
