"""Settings overview plus account, export and backup actions."""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from fpsc import config
from fpsc.auth import users
from fpsc.export import backup, exporter
from fpsc.stui.common import current_user, open_db


def _account_section() -> None:
    user = current_user()
    if not user:
        return
    conn = open_db()
    try:
        record = users.get_user(conn, user["id"])
        remaining = users.trial_remaining(conn, user["id"])
    finally:
        conn.close()
    if not record:
        return

    st.markdown("### Account")
    cols = st.columns(3)
    cols[0].metric("User", record.username)
    cols[1].metric("Role", record.role)
    cols[2].metric("Free trial requests left", remaining)

    with st.expander("AI API key", expanded=False):
        st.caption(
            "The default API is provided by the app owner and is limited to the free trial. "
            "After that, add your own Groq API key - it is stored encrypted and never shown again."
        )
        source_labels = {"default": "Default API (trial)", "custom": "My own API key"}
        source = st.radio(
            "Which API to use", list(source_labels.values()),
            index=0 if record.key_source == "default" else 1,
            horizontal=True, key="key_source_choice",
        )
        chosen = "default" if source == source_labels["default"] else "custom"
        if chosen != record.key_source:
            if chosen == "custom" and not record.has_custom_key:
                st.warning("Save your own key below before switching.")
            else:
                conn = open_db()
                try:
                    users.set_key_source(conn, record.id, chosen)
                finally:
                    conn.close()
                st.rerun()
        if chosen == "custom":
            saved = "a key is saved" if record.has_custom_key else "no key saved"
            st.caption(f"Custom key: {saved}.")
            new_key = st.text_input("Groq API key", type="password", placeholder="gsk_...")
            save_col, remove_col = st.columns(2)
            if save_col.button("Save key", disabled=not new_key.strip()):
                conn = open_db()
                try:
                    users.set_api_key(conn, record.id, new_key)
                finally:
                    conn.close()
                st.success("Key saved (encrypted).")
                st.rerun()
            if remove_col.button("Remove key", disabled=not record.has_custom_key):
                conn = open_db()
                try:
                    users.clear_api_key(conn, record.id)
                finally:
                    conn.close()
                st.warning("Key removed - the default API (trial) will be used.")
                st.rerun()
        else:
            st.caption(
                "Using the app owner's default API - no key needed. "
                f"{remaining} trial request(s) left."
            )
            if record.has_custom_key and st.button("Remove saved key"):
                conn = open_db()
                try:
                    users.clear_api_key(conn, record.id)
                finally:
                    conn.close()
                st.warning("Saved key removed.")
                st.rerun()

    with st.expander("Change password", expanded=False):
        old = st.text_input("Current password", type="password", key="pw_old")
        new = st.text_input("New password", type="password", key="pw_new")
        if st.button("Update password", key="pw_update"):
            conn = open_db()
            try:
                changed = users.change_password(conn, record.id, old, new)
            except users.AuthError as exc:
                st.error(str(exc))
                return
            finally:
                conn.close()
            if changed:
                st.success("Password updated.")
            else:
                st.error("Current password is wrong.")


def _settings_markdown() -> str:
    try:
        images = str(config.images_dir())
    except Exception as exc:  # noqa: BLE001
        images = f"not available ({exc})"
    tesseract = config.tesseract_cmd() or "not configured"
    tesseract_exists = (
        " (found)" if config.tesseract_cmd() and Path(config.tesseract_cmd()).exists() else ""
    )
    groq = "set" if config.groq_api_key() else "**not set**"
    provider, search_key = config.search_config()
    search = f"{provider} ({'key set' if search_key else 'key not set'})"
    settings = config.settings()
    embeddings = settings.get("embeddings", {})

    return f"""| Item | Value |
|---|---|
| Images folder | `{images}` |
| Tesseract | `{tesseract}`{tesseract_exists} |
| Groq API key | {groq} |
| Search provider | {search} |
| Embedding model | `{embeddings.get('provider')} / {embeddings.get('model')}` |
| App address | `http://{settings['app']['host']}:{settings['app']['port']}` |

### Practice defaults

- Duration defaults to 100 minutes and topic weights are near-even; these are **practice defaults**, not an official FPSC blueprint.
- Negative marking is **off** unless a verified marking rule is configured.

### Privacy

Book-page excerpts used as context are sent to the Groq API, and search keywords are sent to the search provider. Everything else stays on this PC. The app runs on `127.0.0.1` and is never shared publicly by default.
"""


def _run_export(kind: str) -> tuple[Path, str] | None:
    conn = open_db()
    try:
        if kind == "backup":
            path = backup.create_backup(conn)
        elif kind == "questions":
            path = exporter.export_questions(conn)
        elif kind == "results":
            path = exporter.export_results(conn)
        elif kind == "metadata":
            path = exporter.export_document_metadata(conn)
        else:
            path = exporter.export_extracted_text(conn)
    except Exception as exc:  # noqa: BLE001 - show failures in the UI
        st.error(str(exc))
        return None
    finally:
        conn.close()
    mime = "application/json" if path.suffix == ".json" else (
        "application/jsonl" if path.suffix == ".jsonl" else "text/csv"
    )
    return path, mime


def render() -> None:
    st.title("Settings")
    _account_section()
    st.markdown(_settings_markdown())

    st.markdown("### Export and backup")
    actions = {
        "Back up now": "backup",
        "Export question bank": "questions",
        "Export results": "results",
        "Export document metadata": "metadata",
        "Export extracted text": "text",
    }
    columns = st.columns(len(actions))
    for column, (label, kind) in zip(columns, actions.items()):
        if column.button(label, width="stretch"):
            outcome = _run_export(kind)
            if outcome:
                path, mime = outcome
                st.success(f"Saved to `{path}`")
                st.download_button(
                    f"⬇ Save {path.name}", path.read_bytes(),
                    file_name=path.name, mime=mime,
                )
