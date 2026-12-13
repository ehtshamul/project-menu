"""Accounts, encrypted API keys and the trial quota."""

import pytest

from fpsc import db
from fpsc.auth import users
from fpsc.llm import access


def _conn(tmp_path):
    conn = db.connect(tmp_path / "auth.db")
    db.init_db(conn)
    return conn


def test_first_user_is_admin(tmp_path):
    conn = _conn(tmp_path)
    admin = users.create_user(conn, "owner", "password123")
    assert admin.role == "admin"
    student = users.create_user(conn, "student", "password123")
    assert student.role == "user"


def test_validation_and_duplicates(tmp_path):
    conn = _conn(tmp_path)
    with pytest.raises(users.AuthError):
        users.create_user(conn, "ab", "password123")
    with pytest.raises(users.AuthError):
        users.create_user(conn, "validname", "short")
    users.create_user(conn, "validname", "password123")
    with pytest.raises(users.AuthError):
        users.create_user(conn, "validname", "password123")


def test_authenticate(tmp_path):
    conn = _conn(tmp_path)
    users.create_user(conn, "owner", "password123")
    assert users.authenticate(conn, "owner", "wrongpass1") is None
    user = users.authenticate(conn, "owner", "password123")
    assert user and user.username == "owner"


def test_api_key_is_encrypted_at_rest(tmp_path):
    conn = _conn(tmp_path)
    user = users.create_user(conn, "owner", "password123")
    users.set_api_key(conn, user.id, "gsk_secret_value")
    raw = conn.execute(
        "SELECT groq_api_key_encrypted FROM users WHERE id=?", (user.id,)
    ).fetchone()[0]
    assert "gsk_secret_value" not in raw
    assert users.decrypt_api_key(conn, user.id) == "gsk_secret_value"
    users.clear_api_key(conn, user.id)
    assert users.decrypt_api_key(conn, user.id) is None


def test_trial_quota_then_custom_key(tmp_path, monkeypatch):
    conn = _conn(tmp_path)
    users.create_user(conn, "admin", "password123")
    user = users.create_user(conn, "student", "password123")
    monkeypatch.setattr(users, "trial_limit", lambda: 2)
    monkeypatch.setattr(access.config, "groq_api_key", lambda: "backend-key")

    assert users.trial_remaining(conn, user.id) == 2
    key, source = access.resolve(conn, user.id)
    assert (key, source) == ("backend-key", "default")
    assert users.consume_trial(conn, user.id)
    assert users.consume_trial(conn, user.id)
    assert not users.consume_trial(conn, user.id)
    with pytest.raises(access.AccessError):
        access.resolve(conn, user.id)

    users.set_api_key(conn, user.id, "gsk_own_key")
    key, source = access.resolve(conn, user.id)
    assert (key, source) == ("gsk_own_key", "custom")


def test_admin_is_not_trial_limited(tmp_path, monkeypatch):
    conn = _conn(tmp_path)
    admin = users.create_user(conn, "owner", "password123")
    monkeypatch.setattr(users, "trial_limit", lambda: 0)
    monkeypatch.setattr(access.config, "groq_api_key", lambda: "backend-key")
    key, source = access.resolve(conn, admin.id)
    assert (key, source) == ("backend-key", "default")


def test_admin_claims_existing_exams(tmp_path):
    conn = _conn(tmp_path)
    conn.execute("INSERT INTO mock_exams(id, mode) VALUES('EXAM-OLD', 'complete')")
    conn.commit()
    admin = users.create_user(conn, "owner", "password123")
    row = conn.execute("SELECT user_id FROM mock_exams WHERE id='EXAM-OLD'").fetchone()
    assert row["user_id"] == admin.id
