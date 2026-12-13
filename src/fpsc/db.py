"""SQLite persistence layer for the FPSC Library Assistant."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from fpsc import config

SCHEMA_VERSION = 1

DDL = """
CREATE TABLE IF NOT EXISTS meta (
  key TEXT PRIMARY KEY,
  value TEXT
);

CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'user',
  groq_api_key_encrypted TEXT,
  key_source TEXT NOT NULL DEFAULT 'default',
  trial_requests_used INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  last_login_at TEXT
);

CREATE TABLE IF NOT EXISTS documents (
  id TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  title TEXT NOT NULL,
  original_name TEXT,
  mime TEXT,
  stored_path TEXT,
  file_hash TEXT,
  size_bytes INTEGER,
  pages INTEGER NOT NULL DEFAULT 0,
  chunks INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'uploaded',
  error TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS document_topics (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  document_id TEXT REFERENCES documents(id) ON DELETE CASCADE,
  topic TEXT NOT NULL,
  page_start INTEGER,
  page_end INTEGER,
  source TEXT NOT NULL DEFAULT 'heuristic',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(document_id, topic)
);

CREATE TABLE IF NOT EXISTS topics (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  section TEXT NOT NULL,
  part TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_folders (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  rel_path TEXT UNIQUE NOT NULL,
  top_folder TEXT NOT NULL,
  topics_json TEXT NOT NULL DEFAULT '[]',
  confirmed INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS document_pages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source_folder_id INTEGER REFERENCES source_folders(id),
  rel_path TEXT UNIQUE NOT NULL,
  book TEXT,
  page_number INTEGER,
  order_index INTEGER,
  file_hash TEXT NOT NULL,
  file_size INTEGER,
  file_mtime REAL,
  width INTEGER,
  height INTEGER,
  ocr_text TEXT,
  ocr_confidence REAL,
  ocr_settings_version INTEGER,
  flags_json TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'pending',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS chunks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  page_id INTEGER REFERENCES document_pages(id) ON DELETE CASCADE,
  chunk_index INTEGER NOT NULL,
  text TEXT NOT NULL,
  topics_json TEXT NOT NULL DEFAULT '[]',
  ocr_confidence REAL,
  vector_id TEXT UNIQUE,
  UNIQUE(page_id, chunk_index)
);

CREATE TABLE IF NOT EXISTS questions (
  id TEXT PRIMARY KEY,
  section TEXT NOT NULL,
  topic TEXT NOT NULL,
  topic_id TEXT,
  difficulty TEXT NOT NULL,
  question TEXT NOT NULL,
  options_json TEXT NOT NULL,
  correct_answer TEXT NOT NULL,
  explanation TEXT NOT NULL,
  source_type TEXT NOT NULL,
  source_reference TEXT,
  source_folder TEXT,
  source_book TEXT,
  user_id INTEGER,
  verification_status TEXT NOT NULL DEFAULT 'Needs Review',
  verification_json TEXT,
  content_hash TEXT UNIQUE,
  normalized_hash TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  usage_count INTEGER NOT NULL DEFAULT 0,
  last_used_at TEXT
);

CREATE TABLE IF NOT EXISTS mock_exams (
  id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  mode TEXT NOT NULL,
  difficulty TEXT,
  duration_minutes INTEGER,
  total_marks INTEGER,
  marks_per_question INTEGER NOT NULL DEFAULT 1,
  config_json TEXT,
  status TEXT NOT NULL DEFAULT 'ready',
  started_at TEXT,
  submitted_at TEXT
);

CREATE TABLE IF NOT EXISTS exam_questions (
  exam_id TEXT REFERENCES mock_exams(id) ON DELETE CASCADE,
  question_id TEXT REFERENCES questions(id),
  order_index INTEGER NOT NULL,
  option_order_json TEXT NOT NULL,
  PRIMARY KEY (exam_id, question_id)
);

CREATE TABLE IF NOT EXISTS user_answers (
  exam_id TEXT REFERENCES mock_exams(id) ON DELETE CASCADE,
  question_id TEXT REFERENCES questions(id),
  selected_answer TEXT,
  is_correct INTEGER,
  answered_at TEXT,
  PRIMARY KEY (exam_id, question_id)
);

CREATE TABLE IF NOT EXISTS results (
  exam_id TEXT PRIMARY KEY REFERENCES mock_exams(id) ON DELETE CASCADE,
  total_marks INTEGER,
  obtained_marks REAL,
  percentage REAL,
  correct INTEGER,
  incorrect INTEGER,
  unanswered INTEGER,
  english_score REAL,
  professional_score REAL,
  negative_marks REAL NOT NULL DEFAULT 0,
  topic_breakdown_json TEXT,
  computed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS question_usage (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  question_id TEXT REFERENCES questions(id),
  exam_id TEXT REFERENCES mock_exams(id),
  used_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS question_reservations (
  question_id TEXT PRIMARY KEY REFERENCES questions(id),
  exam_id TEXT NOT NULL REFERENCES mock_exams(id),
  reserved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_reservations_exam ON question_reservations(exam_id);

CREATE TABLE IF NOT EXISTS ai_feedback (
  exam_id TEXT REFERENCES mock_exams(id) ON DELETE CASCADE,
  question_id TEXT REFERENCES questions(id),
  feedback TEXT NOT NULL,
  model TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (exam_id, question_id)
);

CREATE TABLE IF NOT EXISTS exam_templates (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  mode TEXT NOT NULL,
  difficulty TEXT,
  duration_minutes INTEGER,
  total_marks INTEGER,
  marks_per_question INTEGER NOT NULL DEFAULT 1,
  config_json TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS exam_template_questions (
  template_id TEXT REFERENCES exam_templates(id) ON DELETE CASCADE,
  question_id TEXT REFERENCES questions(id),
  order_index INTEGER NOT NULL,
  option_order_json TEXT NOT NULL,
  PRIMARY KEY (template_id, question_id)
);

CREATE TABLE IF NOT EXISTS conversations (
  id TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  title TEXT,
  mode TEXT NOT NULL DEFAULT 'chat',
  document_ids_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  conversation_id TEXT REFERENCES conversations(id) ON DELETE CASCADE,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  citations_json TEXT,
  meta_json TEXT,
  model TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS learning_gaps (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id),
  topic TEXT NOT NULL,
  misses INTEGER NOT NULL DEFAULT 1,
  last_seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(user_id, topic)
);

CREATE TABLE IF NOT EXISTS practice_items (
  id TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  document_id TEXT,
  topic TEXT,
  question_type TEXT NOT NULL,
  difficulty TEXT,
  prompt TEXT NOT NULL,
  options_json TEXT,
  answer_key TEXT,
  model_answer TEXT,
  rubric_json TEXT,
  source_reference TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS practice_attempts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  item_id TEXT REFERENCES practice_items(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id),
  answer_text TEXT,
  verdict TEXT,
  score INTEGER,
  feedback TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS feedback (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id),
  target_type TEXT NOT NULL,
  target_id TEXT NOT NULL,
  rating TEXT NOT NULL,
  comment TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS topic_map (
  folder TEXT PRIMARY KEY,
  topics_json TEXT NOT NULL,
  confirmed INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_questions_pick
  ON questions(verification_status, topic_id, difficulty);
CREATE INDEX IF NOT EXISTS idx_pages_status ON document_pages(status);
CREATE INDEX IF NOT EXISTS idx_chunks_page ON chunks(page_id);
CREATE INDEX IF NOT EXISTS idx_usage_question ON question_usage(question_id);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or config.data_path("db_path")
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        # A stray WAL/SHM pair without its database makes SQLite replay an
        # unrelated log into the fresh file, which corrupts it. Drop them.
        for suffix in ("-wal", "-shm"):
            stale = path.with_name(path.name + suffix)
            if stale.exists():
                stale.unlink()
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(DDL)
    _migrate(conn)
    conn.execute(
        "INSERT INTO meta(key, value) VALUES('schema_version', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (str(SCHEMA_VERSION),),
    )
    conn.commit()


def _migrate(conn: sqlite3.Connection) -> None:
    """Additive migrations for databases created by older builds."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(document_pages)")}
    if "file_mtime" not in columns:
        conn.execute("ALTER TABLE document_pages ADD COLUMN file_mtime REAL")

    question_columns = {row["name"] for row in conn.execute("PRAGMA table_info(questions)")}
    if "source_folder" not in question_columns:
        conn.execute("ALTER TABLE questions ADD COLUMN source_folder TEXT")
        conn.execute("ALTER TABLE questions ADD COLUMN source_book TEXT")
        from fpsc.sources import parse_source_reference

        for row in conn.execute(
            "SELECT id, source_reference FROM questions WHERE source_reference IS NOT NULL"
        ).fetchall():
            folder, book = parse_source_reference(row["source_reference"])
            conn.execute(
                "UPDATE questions SET source_folder=?, source_book=? WHERE id=?",
                (folder, book, row["id"]),
            )
    if "user_id" not in question_columns:
        conn.execute("ALTER TABLE questions ADD COLUMN user_id INTEGER")

    exam_columns = {row["name"] for row in conn.execute("PRAGMA table_info(mock_exams)")}
    if "user_id" not in exam_columns:
        conn.execute("ALTER TABLE mock_exams ADD COLUMN user_id INTEGER")
    template_columns = {row["name"] for row in conn.execute("PRAGMA table_info(exam_templates)")}
    if "user_id" not in template_columns:
        conn.execute("ALTER TABLE exam_templates ADD COLUMN user_id INTEGER")
    page_columns = {row["name"] for row in conn.execute("PRAGMA table_info(document_pages)")}
    if "document_id" not in page_columns:
        conn.execute("ALTER TABLE document_pages ADD COLUMN document_id TEXT")
    conversation_columns = {row["name"] for row in conn.execute("PRAGMA table_info(conversations)")}
    if "mode" not in conversation_columns:
        conn.execute("ALTER TABLE conversations ADD COLUMN mode TEXT NOT NULL DEFAULT 'chat'")
    message_columns = {row["name"] for row in conn.execute("PRAGMA table_info(messages)")}
    if "meta_json" not in message_columns:
        conn.execute("ALTER TABLE messages ADD COLUMN meta_json TEXT")

    # One-time backfill: active exams hold reservations. Resumable exams are never
    # released automatically; conflicting historical records are recorded for review.
    done = conn.execute(
        "SELECT value FROM meta WHERE key='reservations_backfilled'"
    ).fetchone()
    if not done:
        conflicts: list[str] = []
        rows = conn.execute(
            "SELECT eq.exam_id, eq.question_id FROM exam_questions eq "
            "JOIN mock_exams e ON e.id=eq.exam_id "
            "WHERE e.status IN ('ready','in_progress') ORDER BY e.created_at, eq.exam_id"
        ).fetchall()
        for row in rows:
            try:
                conn.execute(
                    "INSERT INTO question_reservations(question_id, exam_id) VALUES(?,?)",
                    (row["question_id"], row["exam_id"]),
                )
            except sqlite3.IntegrityError:
                conflicts.append(f"{row['exam_id']}:{row['question_id']}")
        legacy = conn.execute(
            "SELECT DISTINCT exam_id FROM question_usage u JOIN mock_exams e ON e.id=u.exam_id "
            "WHERE e.status IN ('ready','in_progress')"
        ).fetchall()
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES('reservations_backfilled', ?)",
            (json.dumps({
                "reservation_conflicts": conflicts,
                "legacy_usage_exams": [r["exam_id"] for r in legacy],
            }),),
        )
    conn.commit()


def get_meta(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )
    conn.commit()


def sync_topics(conn: sqlite3.Connection) -> int:
    from fpsc import syllabus

    rows = [(t.id, t.name, t.section, t.part) for t in syllabus.all_topics()]
    conn.executemany(
        "INSERT INTO topics(id, name, section, part) VALUES(?,?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET name=excluded.name, section=excluded.section, part=excluded.part",
        rows,
    )
    conn.commit()
    return len(rows)


def import_topic_map(conn: sqlite3.Connection, topic_map: dict) -> int:
    rows = [
        (rec["folder"], json.dumps(rec.get("topics", [])), int(bool(topic_map.get("confirmed"))))
        for rec in topic_map.get("mappings", [])
    ]
    conn.executemany(
        "INSERT INTO topic_map(folder, topics_json, confirmed) VALUES(?,?,?) "
        "ON CONFLICT(folder) DO UPDATE SET topics_json=excluded.topics_json, confirmed=excluded.confirmed",
        rows,
    )
    conn.commit()
    return len(rows)


def next_question_id(conn: sqlite3.Connection, prefix: str = "LIB") -> str:
    row = conn.execute(
        "SELECT id FROM questions WHERE id LIKE ? ORDER BY id DESC LIMIT 1", (f"{prefix}-%",)
    ).fetchone()
    if not row:
        return f"{prefix}-0001"
    number = int(row["id"].split("-")[-1]) + 1
    return f"{prefix}-{number:04d}"
