"""Question bank scope: users never see another user's private questions."""

import json

from fpsc import db
from fpsc.generation.assembly import select_for_quotas
from fpsc.generation.availability import scope_clause
from fpsc.generation.blueprint import Quota
from fpsc.generation.generator import bank_counts


def _conn(tmp_path):
    conn = db.connect(tmp_path / "scope.db")
    db.init_db(conn)
    return conn


def _insert(conn, qid, user_id, status="Verified"):
    conn.execute(
        "INSERT INTO questions(id, section, topic, topic_id, difficulty, question, "
        "options_json, correct_answer, explanation, source_type, user_id, verification_status) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (qid, "Professional", "Classification", "classification", "Medium",
         f"Question {qid} about classification?",
         json.dumps({"A": "a", "B": "b", "C": "c", "D": "d"}), "B", "Because.",
         "AI-Generated", user_id, status),
    )
    conn.commit()


def test_scope_clause_variants():
    assert scope_clause("shared", 3) == ("user_id IS NULL", ())
    assert scope_clause("own", 3) == ("user_id = ?", (3,))
    sql, params = scope_clause("all", 3)
    assert "user_id IS NULL OR user_id = ?" in sql and params == (3,)
    assert scope_clause("own", None) == ("1=0", ())


def test_other_users_questions_are_never_selected(tmp_path):
    conn = _conn(tmp_path)
    _insert(conn, "LIB-ALICE", 1)
    _insert(conn, "LIB-BOB", 2)
    _insert(conn, "LIB-SHARED", None)
    quotas = [Quota("professional", "classification", "Medium", 10)]

    selected, _ = select_for_quotas(conn, quotas, user_id=1)
    ids = {item["id"] for item in selected}
    assert ids == {"LIB-ALICE", "LIB-SHARED"}

    selected, _ = select_for_quotas(conn, quotas, user_id=2, bank_scope="own")
    assert {item["id"] for item in selected} == {"LIB-BOB"}


def test_bank_counts_respect_scope(tmp_path):
    conn = _conn(tmp_path)
    _insert(conn, "LIB-ALICE", 1)
    _insert(conn, "LIB-BOB", 2)
    _insert(conn, "LIB-SHARED", None)
    key = ("classification", "Medium")
    assert bank_counts(conn, ("Verified",), user_id=1)[key] == 2
    assert bank_counts(conn, ("Verified",), user_id=1, bank_scope="own")[key] == 1
    assert bank_counts(conn, ("Verified",), user_id=1, bank_scope="shared")[key] == 1
