"""Topic extraction from documents and question generation from a topic."""

import pytest

from fpsc import db
from fpsc.auth import users
from fpsc.generation import doc_generation
from fpsc.ingest import document_topics, documents
from fpsc.rag import store


@pytest.fixture
def isolated_store(tmp_path, monkeypatch):
    import chromadb

    client = chromadb.PersistentClient(path=str(tmp_path / "chroma"))
    monkeypatch.setattr(store, "_client", lambda: client)
    return client


def _setup(tmp_path):
    conn = db.connect(tmp_path / "topics.db")
    db.init_db(conn)
    alice = users.create_user(conn, "alice", "password123")
    bob = users.create_user(conn, "bob", "password123")
    return conn, alice, bob


def test_headings_become_topics(tmp_path):
    conn, alice, _ = _setup(tmp_path)
    text = "\n\n".join([
        "LIBRARY CLASSIFICATION\n\nIntro text about organizing books.",
        "CATALOGUING\n\nMore text about catalogue records.",
        "REFERENCE SERVICES\n\nHelping users find sources.",
    ]).encode()
    doc = documents.create_document(conn, alice.id, "notes.txt", text)
    documents.process_document(conn, doc["id"], alice.id)
    topics = [t["topic"] for t in document_topics.list_topics(conn, doc["id"])]
    assert "LIBRARY CLASSIFICATION" in topics
    assert "CATALOGUING" in topics


def test_topics_are_user_scoped(tmp_path):
    conn, alice, bob = _setup(tmp_path)
    doc = documents.create_document(
        conn, alice.id, "notes.txt", ("Library science notes. " * 50).encode()
    )
    documents.process_document(conn, doc["id"], alice.id)
    assert document_topics.topics_for_user(conn, alice.id)
    assert document_topics.topics_for_user(conn, bob.id) == []


class FakeClient:
    model = "fake-generator"

    def __init__(self):
        self.calls = []

    def complete_json(self, system, user, **kwargs):
        self.calls.append(user)
        return {"questions": [{
            "section": "Professional",
            "topic": "Dewey Decimal Classification",
            "difficulty": "Medium",
            "question": "Which DDC class covers library science?",
            "options": {"A": "020", "B": "300", "C": "500", "D": "900"},
            "correct_answer": "A",
            "explanation": "020 covers library and information science.",
        }]}


class FakeVerifier:
    model = "fake-verifier"

    def complete_json(self, system, user, **kwargs):
        return {
            "independent_answer": "A", "agrees_with_key": True, "evidence_supported": True,
            "alternatives_unsupported": True, "verdict": "Verified",
            "evidence_quote": "Dewey Decimal Classification groups library science under 020.",
            "notes": "",
        }


def test_generate_from_document_topic_verifies_and_saves(tmp_path, isolated_store):
    conn, alice, _ = _setup(tmp_path)
    text = (
        "Dewey Decimal Classification groups library and information science "
        "under class 020. " * 60
    ).encode()
    doc = documents.create_document(conn, alice.id, "ddc.txt", text)
    documents.process_document(conn, doc["id"], alice.id)
    documents.index_document(conn, doc["id"], alice.id)

    result = doc_generation.generate_for_document_topic(
        conn, FakeClient(), user_id=alice.id, document_id=doc["id"],
        topic="Dewey Decimal Classification", difficulty="Medium", count=1,
        verifier_client=FakeVerifier(),
    )
    assert result.generated == 1
    assert result.verified == 1
    row = conn.execute(
        "SELECT user_id, topic, source_type FROM questions ORDER BY rowid DESC LIMIT 1"
    ).fetchone()
    assert row["user_id"] == alice.id
    assert row["source_type"] == "Uploaded Book"


def test_generate_requires_indexed_evidence(tmp_path, isolated_store):
    conn, alice, _ = _setup(tmp_path)
    doc = documents.create_document(conn, alice.id, "empty.txt", b"Nothing indexed here.")
    documents.process_document(conn, doc["id"], alice.id)
    with pytest.raises(ValueError):
        doc_generation.generate_for_document_topic(
            conn, FakeClient(), user_id=alice.id, document_id=doc["id"], topic="Anything",
        )


def test_evidence_uses_page_range_filter(tmp_path, isolated_store):
    from fpsc.generation import doc_generation

    conn, alice, _ = _setup(tmp_path)
    text = "\n\n".join(
        f"Page {i} discusses library science topic number {i}. " * 60 for i in range(1, 6)
    ).encode()
    doc = documents.create_document(conn, alice.id, "book.txt", text)
    documents.process_document(conn, doc["id"], alice.id)
    documents.index_document(conn, doc["id"], alice.id)

    _, evidence = doc_generation._evidence(conn, alice.id, doc["id"], "library science", 2, 2)
    assert evidence
    assert all(item["source_reference"].endswith("p. 2") for item in evidence)


def test_evidence_widens_when_range_has_nothing(tmp_path, isolated_store):
    from fpsc.generation import doc_generation

    conn, alice, _ = _setup(tmp_path)
    text = ("Dewey Decimal Classification groups library science under class 020. " * 60).encode()
    doc = documents.create_document(conn, alice.id, "ddc.txt", text)
    documents.process_document(conn, doc["id"], alice.id)
    documents.index_document(conn, doc["id"], alice.id)

    _, evidence = doc_generation._evidence(conn, alice.id, doc["id"], "Dewey", 999, 999)
    assert evidence  # widened instead of failing


def test_evidence_reports_unindexed_document(tmp_path, isolated_store):
    from fpsc.generation import doc_generation

    conn, alice, _ = _setup(tmp_path)
    doc = documents.create_document(conn, alice.id, "raw.txt", b"Not processed yet.")
    with pytest.raises(ValueError, match="no indexed text"):
        doc_generation._evidence(conn, alice.id, doc["id"], "anything", None, None)
