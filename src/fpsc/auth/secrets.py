"""Encrypt per-user API keys at rest with Fernet."""

from __future__ import annotations

import base64
import hashlib
import os
from functools import lru_cache

from fpsc import config


def _master_secret() -> bytes:
    secret = os.environ.get("SECRET_KEY", "").strip()
    if secret:
        return secret.encode()
    # Local-first fallback: a machine-local key file that is never committed.
    path = config.project_path("data", ".secret_key")
    if path.exists():
        return path.read_bytes()
    material = base64.urlsafe_b64encode(os.urandom(32))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(material)
    return material


@lru_cache(maxsize=1)
def _fernet():
    from cryptography.fernet import Fernet

    digest = hashlib.sha256(_master_secret()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(plain: str) -> str:
    return _fernet().encrypt(plain.encode()).decode()


def decrypt(token: str | None) -> str | None:
    if not token:
        return None
    from cryptography.fernet import InvalidToken

    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        return None
