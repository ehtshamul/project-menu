"""Rebuild the vector index from stored OCR text (drops stale vectors first).

Usage:  $env:PYTHONPATH="src"; .venv\\Scripts\\python.exe scripts\\reindex.py
"""

from __future__ import annotations

from fpsc import db
from fpsc.ingest import pipeline
from fpsc.rag import store


def main() -> None:
    conn = db.connect()
    db.init_db(conn)
    store.reset()
    removed = conn.execute(
        "DELETE FROM chunks WHERE page_id IN "
        "(SELECT id FROM document_pages WHERE status='flagged')"
    ).rowcount
    conn.commit()
    print(f"removed {removed} chunk(s) belonging to flagged pages", flush=True)
    print(
        "pages by status:",
        dict(conn.execute("SELECT status, COUNT(*) FROM document_pages GROUP BY status").fetchall()),
        flush=True,
    )
    pipeline.build_chunks(conn, progress=print)
    pipeline.index_chunks(conn, progress=print)
    print("vectors:", store.count(), flush=True)
    conn.close()


if __name__ == "__main__":
    main()
