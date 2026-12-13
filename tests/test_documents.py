"""Document uploads: validation, isolation, processing and scoped search."""

import pytest

from fpsc import db
from fpsc.auth import users
from fpsc.ingest import documents
from fpsc.rag import store


@pytest.fixture
def isolated_store(tmp_path, monkeypatch):
    """Point Chroma at a temp folder so tests never touch the real collections."""
    import chromadb

    client = chromadb.PersistentClient(path=str(tmp_path / "chroma"))
    monkeypatch.setattr(store, "_client", lambda: client)
    return client


def _setup(tmp_path):
    conn = db.connect(tmp_path / "docs.db")
    db.init_db(conn)
    alice = users.create_user(conn, "alice", "password123")
    bob = users.create_user(conn, "bob", "password123")
    return conn, alice, bob


def _pdf_bytes() -> bytes:
    import pymupdf

    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text(
        (72, 72),
        "Library classification organizes knowledge by subject. " * 8,
        fontsize=12,
    )
    data = pdf.tobytes()
    pdf.close()
    return data


def test_create_document_validates(tmp_path):
    conn, alice, _ = _setup(tmp_path)
    with pytest.raises(documents.DocumentError):
        documents.create_document(conn, alice.id, "notes.exe", b"MZ data")
    with pytest.raises(documents.DocumentError):
        documents.create_document(conn, alice.id, "empty.txt", b"")
    with pytest.raises(documents.DocumentError):
        documents.create_document(conn, alice.id, "fake.pdf", b"not a pdf")
    doc = documents.create_document(conn, alice.id, "notes.txt", b"Hello library world.")
    assert doc["status"] == "uploaded"
    assert doc["user_id"] == alice.id


def test_documents_are_isolated(tmp_path):
    conn, alice, bob = _setup(tmp_path)
    doc = documents.create_document(conn, alice.id, "alice.txt", b"Alice notes")
    assert documents.get_document(conn, doc["id"], bob.id) is None
    assert documents.list_documents(conn, bob.id) == []
    assert documents.delete_document(conn, doc["id"], bob.id) is False
    assert documents.get_document(conn, doc["id"], alice.id) is not None
    assert documents.delete_document(conn, doc["id"], alice.id) is True
    assert documents.list_documents(conn, alice.id) == []


def test_process_txt_creates_pages_and_chunks(tmp_path):
    conn, alice, _ = _setup(tmp_path)
    text = ("Library classification organizes knowledge by subject. " * 120).encode()
    doc = documents.create_document(conn, alice.id, "notes.txt", text)
    processed = documents.process_document(conn, doc["id"], alice.id)
    assert processed["status"] == "ready"
    assert processed["pages"] >= 1
    assert processed["chunks"] >= 1
    pages = documents.document_pages(conn, doc["id"])
    assert pages[0]["ocr_confidence"] == 100.0


def test_process_pdf_text_layer(tmp_path):
    conn, alice, _ = _setup(tmp_path)
    doc = documents.create_document(conn, alice.id, "book.pdf", _pdf_bytes())
    processed = documents.process_document(conn, doc["id"], alice.id)
    assert processed["status"] == "ready"
    assert processed["pages"] == 1
    page = documents.document_pages(conn, doc["id"])[0]
    assert "Library classification" in page["ocr_text"]
    assert page["ocr_confidence"] == 100.0


def test_search_is_scoped_per_user(tmp_path, isolated_store):
    conn, alice, bob = _setup(tmp_path)
    text = ("Dewey Decimal Classification groups library science under 020. " * 60).encode()
    doc = documents.create_document(conn, alice.id, "ddc.txt", text)
    documents.process_document(conn, doc["id"], alice.id)
    indexed = documents.index_document(conn, doc["id"], alice.id)
    assert indexed >= 1

    hits = documents.search_documents(conn, alice.id, "Dewey classification")
    assert hits and hits[0]["metadata"]["document_id"] == doc["id"]

    assert documents.search_documents(conn, bob.id, "Dewey classification") == []
