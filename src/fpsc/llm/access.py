"""Resolve which Groq API key a user may use, enforcing the trial quota."""

from __future__ import annotations

from fpsc import config
from fpsc.auth import users
from fpsc.llm.groq_client import GroqClient


class AccessError(RuntimeError):
    """User-facing 'cannot use AI right now' error."""


def resolve(conn, user_id: int) -> tuple[str, str]:
    """Return (api_key, source) where source is 'custom' or 'default'."""
    user = users.get_user(conn, user_id)
    if user is None:
        raise AccessError("Please sign in again.")
    if user.key_source == "custom":
        key = users.decrypt_api_key(conn, user_id)
        if not key:
            raise AccessError(
                "No custom API key is saved. Add one in Settings or switch to the default API."
            )
        return key, "custom"
    backend = config.groq_api_key()
    if not backend:
        raise AccessError("No backend API key is configured. Add your own Groq key in Settings.")
    # Admins own the backend key; regular users get a limited trial.
    if user.role != "admin" and users.trial_remaining(conn, user_id) <= 0:
        raise AccessError(
            "Your free trial is used up. Add your own Groq API key in Settings to continue."
        )
    return backend, "default"


def client_for(conn, user_id: int) -> tuple[GroqClient, str]:
    """Build a client for this user, consuming one trial request if the backend key is used."""
    key, source = resolve(conn, user_id)
    user = users.get_user(conn, user_id)
    if source == "default" and user and user.role != "admin":
        if not users.consume_trial(conn, user_id):
            raise AccessError(
                "Your free trial is used up. Add your own Groq API key in Settings to continue."
            )
    return GroqClient(api_key=key), source
