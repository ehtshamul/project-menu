"""Incremental vector indexing: skip existing, retry batches, integrity snapshot."""

from fpsc import db
from fpsc.ingest import pipeline
from fpsc.rag import store


def _conn(tmp_path):
    conn = db.connect(tmp_path / "index.db")
    db.init_db(conn)
    return conn


def _chunk(conn, vector_id, topics='["classification"]'):
    rel_path = f"book1/Classification/{vector_id}.jpg"
    conn.execute(
        "INSERT INTO document_pages(rel_path, file_hash, status) VALUES(?,?, 'ocr_done')",
        (rel_path, vector_id),
    )
    page_id = conn.execute(
        "SELECT id FROM document_pages WHERE rel_path=?", (rel_path,)
    ).fetchone()["id"]
    conn.execute(
        "INSERT INTO chunks(page_id, chunk_index, text, topics_json, ocr_confidence, vector_id) "
        "VALUES(?,?,?,?,?,?)",
        (page_id, 0, f"text {vector_id}", topics, 90, vector_id),
    )
    conn.commit()


def test_incremental_indexing_skips_existing(monkeypatch, tmp_path):
    conn = _conn(tmp_path)
    _chunk(conn, "v1")
    _chunk(conn, "v2")
    upserted = []
    monkeypatch.setattr(store, "existing_ids", lambda: {"v1"})
    monkeypatch.setattr(
        store, "upsert_chunks",
        lambda rows, batch_size=64: upserted.extend(r["id"] for r in rows) or len(rows),
    )
    stats = pipeline.index_chunks(conn)
    assert stats.indexed == 1
    assert upserted == ["v2"]


def test_failed_batch_is_retried(monkeypatch, tmp_path):
    conn = _conn(tmp_path)
    _chunk(conn, "v1")
    attempts = {"n": 0}

    def flaky(rows, batch_size=64):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise RuntimeError("embedding failed")
        return len(rows)

    monkeypatch.setattr(store, "existing_ids", lambda: set())
    monkeypatch.setattr(store, "upsert_chunks", flaky)
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    stats = pipeline.index_chunks(conn)
    assert attempts["n"] == 2
    assert stats.indexed == 1
    assert stats.failed == 0


def test_index_status_reports_missing_and_failed(monkeypatch, tmp_path):
    conn = _conn(tmp_path)
    _chunk(conn, "v1")
    _chunk(conn, "v2")
    monkeypatch.setattr(store, "existing_ids", lambda: {"v1"})
    db.set_meta(conn, "index_failed_ids", '["v2"]')
    status = pipeline.index_status(conn)
    assert status["total"] == 2
    assert status["indexed"] == 1
    assert status["missing"] == 1
    assert status["failed"] == 1
