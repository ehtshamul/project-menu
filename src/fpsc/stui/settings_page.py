"""Settings overview plus export and backup actions."""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from fpsc import config
from fpsc.export import backup, exporter
from fpsc.stui.common import open_db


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
