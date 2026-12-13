"""Sign-in, registration and account creation gate."""

from __future__ import annotations

import streamlit as st

from fpsc.auth import users
from fpsc.stui.common import open_db


def _sign_in(user) -> None:
    st.session_state["user"] = {"id": user.id, "username": user.username, "role": user.role}


def _first_run() -> bool:
    conn = open_db()
    try:
        return users.count_users(conn) == 0
    finally:
        conn.close()


def _create_account(username: str, password: str, confirm: str, role: str | None):
    if password != confirm:
        st.error("Passwords do not match.")
        return None
    conn = open_db()
    try:
        return users.create_user(conn, username, password, role=role)
    except users.AuthError as exc:
        st.error(str(exc))
        return None
    finally:
        conn.close()


def render() -> bool:
    """Render the gate; returns True when a user is signed in."""
    if st.session_state.get("user"):
        return True

    st.title("📚 FPSC Library Assistant")
    st.caption("Sign in so your tests, documents and settings stay private to your account.")

    if _first_run():
        st.info("No accounts exist yet - create the administrator account.")
        with st.form("create_admin"):
            username = st.text_input("Username")
            password = st.text_input("Password", type="password")
            confirm = st.text_input("Confirm password", type="password")
            submitted = st.form_submit_button("Create admin account", type="primary")
        if submitted:
            user = _create_account(username, password, confirm, role="admin")
            if user:
                _sign_in(user)
                st.rerun()
        return False

    login_tab, register_tab = st.tabs(["Sign in", "Create account"])
    with login_tab:
        with st.form("login"):
            username = st.text_input("Username", key="login_user")
            password = st.text_input("Password", type="password", key="login_pass")
            submitted = st.form_submit_button("Sign in", type="primary")
        if submitted:
            conn = open_db()
            try:
                user = users.authenticate(conn, username, password)
            finally:
                conn.close()
            if user:
                _sign_in(user)
                st.rerun()
            else:
                st.error("Wrong username or password.")
    with register_tab:
        with st.form("register"):
            new_name = st.text_input("Choose a username", key="reg_user")
            new_pass = st.text_input("Choose a password (min 8 characters)",
                                     type="password", key="reg_pass")
            new_confirm = st.text_input("Confirm password", type="password", key="reg_confirm")
            registered = st.form_submit_button("Create account")
        if registered:
            user = _create_account(new_name, new_pass, new_confirm, role="user")
            if user:
                _sign_in(user)
                st.rerun()
    return False


def sign_out() -> None:
    for key in ("user", "exam_id", "results_visible", "q_index", "confirm_submit",
                "save_message"):
        st.session_state.pop(key, None)
