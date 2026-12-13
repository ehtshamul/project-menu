"""Local user accounts: registration, login, API keys and trial quota."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

import bcrypt

from fpsc import config, db
from fpsc.auth import secrets

MIN_PASSWORD = 8
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")


class AuthError(ValueError):
    """User-facing account error."""


@dataclass
class User:
    id: int
    username: str
    role: str
    key_source: str
    trial_requests_used: int
    has_custom_key: bool


def _hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode()[:72], bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode()[:72], hashed.encode())
    except ValueError:
        return False


def _to_user(row) -> User:
    return User(
        id=row["id"], username=row["username"], role=row["role"],
        key_source=row["key_source"], trial_requests_used=row["trial_requests_used"],
        has_custom_key=bool(row["groq_api_key_encrypted"]),
    )


def count_users(conn) -> int:
    return conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]


def get_user(conn, user_id: int) -> User | None:
    row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    return _to_user(row) if row else None


def get_user_by_name(conn, username: str) -> User | None:
    row = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    return _to_user(row) if row else None


def claim_orphan_rows(conn, user_id: int) -> None:
    """Assign pre-account data (exams, templates) to the first admin."""
    conn.execute("UPDATE mock_exams SET user_id=? WHERE user_id IS NULL", (user_id,))
    conn.execute("UPDATE exam_templates SET user_id=? WHERE user_id IS NULL", (user_id,))
    conn.commit()


def create_user(conn, username: str, password: str, role: str | None = None) -> User:
    username = username.strip()
    if not USERNAME_RE.match(username):
        raise AuthError("Username must be 3-32 characters (letters, digits, dot, dash, underscore).")
    if len(password) < MIN_PASSWORD:
        raise AuthError(f"Password must be at least {MIN_PASSWORD} characters.")
    first = count_users(conn) == 0
    assigned_role = role or ("admin" if first else "user")
    try:
        cursor = conn.execute(
            "INSERT INTO users(username, password_hash, role) VALUES(?,?,?)",
            (username, _hash_password(password), assigned_role),
        )
    except sqlite3.IntegrityError as exc:
        raise AuthError("That username is already taken.") from exc
    conn.commit()
    if assigned_role == "admin" and first:
        claim_orphan_rows(conn, cursor.lastrowid)
    return get_user(conn, cursor.lastrowid)


def authenticate(conn, username: str, password: str) -> User | None:
    row = conn.execute("SELECT * FROM users WHERE username=?", (username.strip(),)).fetchone()
    if not row or not verify_password(password, row["password_hash"]):
        return None
    conn.execute("UPDATE users SET last_login_at=? WHERE id=?", (db.now_iso(), row["id"]))
    conn.commit()
    return _to_user(row)


def change_password(conn, user_id: int, old_password: str, new_password: str) -> bool:
    row = conn.execute("SELECT password_hash FROM users WHERE id=?", (user_id,)).fetchone()
    if not row or not verify_password(old_password, row["password_hash"]):
        return False
    if len(new_password) < MIN_PASSWORD:
        raise AuthError(f"Password must be at least {MIN_PASSWORD} characters.")
    conn.execute(
        "UPDATE users SET password_hash=? WHERE id=?",
        (_hash_password(new_password), user_id),
    )
    conn.commit()
    return True


# -- per-user Groq API keys ---------------------------------------------------
def set_api_key(conn, user_id: int, api_key: str) -> None:
    key = api_key.strip()
    if not key:
        raise AuthError("API key is empty.")
    conn.execute(
        "UPDATE users SET groq_api_key_encrypted=?, key_source='custom' WHERE id=?",
        (secrets.encrypt(key), user_id),
    )
    conn.commit()


def clear_api_key(conn, user_id: int) -> None:
    conn.execute(
        "UPDATE users SET groq_api_key_encrypted=NULL, key_source='default' WHERE id=?",
        (user_id,),
    )
    conn.commit()


def set_key_source(conn, user_id: int, source: str) -> None:
    if source not in ("default", "custom"):
        raise AuthError("Unknown key source.")
    conn.execute("UPDATE users SET key_source=? WHERE id=?", (source, user_id))
    conn.commit()


def decrypt_api_key(conn, user_id: int) -> str | None:
    row = conn.execute(
        "SELECT groq_api_key_encrypted FROM users WHERE id=?", (user_id,)
    ).fetchone()
    return secrets.decrypt(row["groq_api_key_encrypted"]) if row else None


# -- trial quota -------------------------------------------------------------
def trial_limit() -> int:
    access = config.settings().get("access") or {}
    return max(0, int(access.get("trial_requests", 5)))


def trial_remaining(conn, user_id: int) -> int:
    row = conn.execute(
        "SELECT trial_requests_used FROM users WHERE id=?", (user_id,)
    ).fetchone()
    used = row["trial_requests_used"] if row else 0
    return max(0, trial_limit() - used)


def consume_trial(conn, user_id: int) -> bool:
    if trial_remaining(conn, user_id) <= 0:
        return False
    conn.execute(
        "UPDATE users SET trial_requests_used=trial_requests_used+1 WHERE id=?", (user_id,)
    )
    conn.commit()
    return True


def reset_trial(conn, user_id: int) -> None:
    conn.execute("UPDATE users SET trial_requests_used=0 WHERE id=?", (user_id,))
    conn.commit()
