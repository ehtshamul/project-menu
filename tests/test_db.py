"""SQLite schema, topic sync and question-id helpers."""

import json

from fpsc import db


def _conn(tmp_path):
    conn = db.connect(tmp_path / "test.db")
    db.init_db(conn)
    return conn


def test_schema_initialises(tmp_path):
    conn = _conn(tmp_path)
    tables = {
        row["name"]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert {
        "questions", "document_pages", "chunks", "mock_exams", "exam_questions",
        "user_answers", "results", "question_usage", "topic_map", "source_folders",
    } <= tables
    assert db.get_meta(conn, "schema_version") == str(db.SCHEMA_VERSION)


def test_topic_sync_and_map_import(tmp_path):
    conn = _conn(tmp_path)
    assert db.sync_topics(conn) == 16  # 3 English areas + 13 categories
    count = db.import_topic_map(conn, {
        "confirmed": True,
        "mappings": [{"folder": "book1/Cataloguing", "topics": ["cataloguing"]}],
    })
    assert count == 1
    row = conn.execute("SELECT * FROM topic_map WHERE folder='book1/Cataloguing'").fetchone()
    assert json.loads(row["topics_json"]) == ["cataloguing"]
    assert row["confirmed"] == 1


def test_next_question_id(tmp_path):
    conn = _conn(tmp_path)
    assert db.next_question_id(conn) == "LIB-0001"
    conn.execute(
        "INSERT INTO questions(id, section, topic, difficulty, question, options_json, "
        "correct_answer, explanation, source_type) VALUES("
        "'LIB-0007','Professional','Classification','Easy','Q?','{}','A','Because','AI')"
    )
    conn.commit()
    assert db.next_question_id(conn) == "LIB-0008"
