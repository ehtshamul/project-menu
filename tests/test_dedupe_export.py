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
    _insert(conn, "LIB-0001", "Which DDC class covers library and information science?")
    match = dedupe.check_duplicate(
        conn, "Which DDC class covers library information science?",
        {"A": "one", "B": "two", "C": "three", "D": "four"},
    )
    assert match and match.level == "token"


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


def test_similarity_classification_levels():
    from fpsc.generation.dedupe import classify_similarity

    assert classify_similarity(0.97).startswith("Exact-ish")
    assert classify_similarity(0.90).startswith("Highly similar")
    assert classify_similarity(0.82).startswith("Uncertain")
    assert classify_similarity(0.70).startswith("Similar wording")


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


def test_backup_zip_and_prune(tmp_path):
    conn = _conn(tmp_path)
    _insert(conn, "LIB-0001", "Which DDC class covers library science?")
    root = tmp_path / "backups"
    archive = backup.create_backup_zip(conn, destination=root)
    assert archive.exists() and archive.suffix == ".zip"
    for day in range(1, 4):
        (root / f"backup-2020010{day}-000000").mkdir()
    removed = backup.prune_backups(keep=2, root=root)
    assert removed
    remaining = sorted(p.stem for p in root.iterdir())
    assert len(set(remaining)) <= 3  # newest zip plus the two newest folders


def test_maybe_daily_backup_runs_once_per_day(tmp_path):
    conn = _conn(tmp_path)
    root = tmp_path / "daily"
    first = backup.maybe_daily_backup(conn, keep=5, root=root)
    assert first is not None
    assert backup.maybe_daily_backup(conn, keep=5, root=root) is None
