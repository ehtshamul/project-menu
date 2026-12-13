"""Duplicate detection levels, exports and backup restore."""

import json
import sqlite3

from fpsc import db
from fpsc.export import backup, exporter
from fpsc.generation import dedupe


def _conn(tmp_path):
    conn = db.connect(tmp_path / "dedupe.db")
    db.init_db(conn)
    return conn


def _insert(conn, qid, question, options=None):
    options = options or {"A": "alpha", "B": "beta", "C": "gamma", "D": "delta"}
    conn.execute(
        "INSERT INTO questions(id, section, topic, topic_id, difficulty, question, "
        "options_json, correct_answer, explanation, source_type, content_hash, normalized_hash) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (qid, "Professional", "Classification", "classification", "Medium", question,
         json.dumps(options), "B", "Because.", "AI-Generated",
         dedupe.content_hash(question, options),
         dedupe.normalized_question_hash(question)),
    )
    conn.commit()


def test_exact_duplicate(tmp_path):
    conn = _conn(tmp_path)
    _insert(conn, "LIB-0001", "Which DDC class covers library science?")
    match = dedupe.check_duplicate(
        conn, "Which DDC class covers library science?",
        {"A": "alpha", "B": "beta", "C": "gamma", "D": "delta"},
    )
    assert match and match.level == "exact"


def test_normalized_duplicate(tmp_path):
    conn = _conn(tmp_path)
    _insert(conn, "LIB-0001", "Which DDC class covers library science?")
    match = dedupe.check_duplicate(
        conn, "  which ddc class covers library science?  ",
        {"A": "alpha", "B": "beta", "C": "gamma", "D": "delta"},
    )
    assert match and match.level in {"exact", "normalized"}


def test_token_similarity_duplicate(tmp_path):
    conn = _conn(tmp_path)
    _insert(conn, "LIB-0001", "Which DDC class covers library and information science?",
            {"A": "020 library science", "B": "300 social sciences",
             "C": "500 natural sciences", "D": "900 history"})
    match = dedupe.check_duplicate(
        conn, "Which DDC class covers library information science?",
        {"A": "020 library science", "B": "300 social sciences",
         "C": "500 natural sciences", "D": "900 history"},
    )
    assert match and match.level == "token"
    assert match.classification in {"similar_wording_review", "highly_similar_review"}


def test_similar_wording_different_options_is_accepted(tmp_path):
    conn = _conn(tmp_path)
    _insert(conn, "LIB-0001", "Which DDC class covers library and information science?")
    match = dedupe.check_duplicate(
        conn, "Which DDC class covers library information science?",
        {"A": "one", "B": "two", "C": "three", "D": "four"},
    )
    assert match is None


def test_unrelated_question_not_duplicate(tmp_path):
    conn = _conn(tmp_path)
    _insert(conn, "LIB-0001", "Which DDC class covers library science?")
    match = dedupe.check_duplicate(
        conn, "What does the circulation desk handle?",
        {"A": "loans", "B": "cataloguing", "C": "classification", "D": "binding"},
    )
    assert match is None


def test_exports_create_files(tmp_path):
    conn = _conn(tmp_path)
    _insert(conn, "LIB-0001", "Which DDC class covers library science?")
    questions = exporter.export_questions(conn, tmp_path / "questions.csv")
    assert questions.exists() and "LIB-0001" in questions.read_text(encoding="utf-8-sig")
    metadata = exporter.export_document_metadata(conn, tmp_path / "docs.csv")
    assert metadata.exists()
    text = exporter.export_extracted_text(conn, tmp_path / "text.jsonl")
    assert text.exists()


def test_backup_contains_db_and_config(tmp_path):
    conn = _conn(tmp_path)
    _insert(conn, "LIB-0001", "Which DDC class covers library science?")
    dest = backup.create_backup(conn, destination=tmp_path / "backups")
    assert (dest / "fpsc.db").exists()
    assert (dest / "syllabus.json").exists()
    restored = sqlite3.connect(dest / "fpsc.db")
    try:
        count = restored.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
    finally:
        restored.close()
    assert count == 1


def test_auto_backup_runs_once_per_day(tmp_path, monkeypatch):
    conn = _conn(tmp_path)
    _insert(conn, "LIB-0001", "Which DDC class covers library science?")
    from fpsc.export import backup as backup_module

    monkeypatch.setattr(
        backup_module.config, "project_path",
        lambda *parts: tmp_path.joinpath(*parts),
    )
    first = backup_module.auto_backup(conn)
    assert first and first.exists()
    assert backup_module.auto_backup(conn) is None
