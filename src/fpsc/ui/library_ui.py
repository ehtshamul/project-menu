"""Question bank, study material and settings tabs."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import gradio as gr

from fpsc import config, syllabus
from fpsc.export import backup, exporter
from fpsc.generation import dedupe
from fpsc.generation.blueprint import Quota
from fpsc.generation.generator import fill_shortages
from fpsc.llm.groq_client import GroqClient
from fpsc.ui.common import notice, open_db

BANK_HEADERS = ["ID", "Section", "Topic", "Difficulty", "Status", "Question"]
DUP_HEADERS = ["Question A", "Question B", "Similarity"]


def bank_summary() -> str:
    conn = open_db()
    try:
        total = conn.execute("SELECT COUNT(*) AS n FROM questions").fetchone()["n"]
        status_rows = conn.execute(
            "SELECT verification_status, COUNT(*) AS n FROM questions GROUP BY verification_status"
        ).fetchall()
        section_rows = conn.execute(
            "SELECT section, COUNT(*) AS n FROM questions GROUP BY section"
        ).fetchall()
    finally:
        conn.close()
    status = " · ".join(f"{r['verification_status']}: {r['n']}" for r in status_rows) or "empty"
    sections = " · ".join(f"{r['section']}: {r['n']}" for r in section_rows) or "empty"
    return (
        f"**Question bank:** {total} questions  \n**By status:** {status}  \n**By section:** {sections}\n\n"
        "Only questions marked `Verified` are used by default. `Needs Review` questions are "
        "AI-generated and not evidence-verified yet."
    )


def bank_rows(limit: int = 200) -> list[list]:
    conn = open_db()
    try:
        rows = conn.execute(
            "SELECT id, section, topic, difficulty, verification_status, question "
            "FROM questions ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    finally:
        conn.close()
    return [[r["id"], r["section"], r["topic"], r["difficulty"], r["verification_status"],
             (r["question"][:110] + "…") if len(r["question"]) > 110 else r["question"]]
            for r in rows]


def study_summary() -> str:
    topic_map = config.topic_map() or {}
    mappings = topic_map.get("mappings", [])
    topic_names = {}
    try:
        from fpsc import syllabus

        topic_names = {t.id: t.name for t in syllabus.all_topics()}
    except Exception:  # noqa: BLE001 - display must never crash
        pass
    by_topic: dict[str, dict] = defaultdict(lambda: {"folders": 0, "files": 0})
    for record in mappings:
        for topic_id in record.get("topics", []):
            by_topic[topic_id]["folders"] += 1
            by_topic[topic_id]["files"] += record.get("files", 0)

    conn = open_db()
    try:
        pages = conn.execute("SELECT COUNT(*) AS n FROM document_pages").fetchone()["n"]
        ocr_done = conn.execute(
            "SELECT COUNT(*) AS n FROM document_pages WHERE ocr_text IS NOT NULL"
        ).fetchone()["n"]
    finally:
        conn.close()

    lines = [
        "## Study material (Images-by-Topic)",
        "",
        f"- **Source folder:** `{topic_map.get('images_dir', 'not set')}`",
        f"- **Topic map:** {'confirmed' if topic_map.get('confirmed') else 'not confirmed'} "
        f"({len(mappings)} folders mapped)",
        f"- **Pages ingested:** {pages} · **OCR complete:** {ocr_done}",
        "",
        "| Syllabus topic | Folders | Files |",
        "|---|---:|---:|",
    ]
    for topic_id, bucket in sorted(by_topic.items(), key=lambda kv: -kv[1]["files"]):
        lines.append(f"| {topic_names.get(topic_id, topic_id)} | {bucket['folders']} | {bucket['files']} |")
    lines += [
        "",
        "Ingestion (OCR, chunking and embeddings) arrives in Milestone 2. The folder scan "
        "report is at `docs/FOLDER_SCAN_REPORT.md`.",
    ]
    return "\n".join(lines)


def settings_markdown() -> str:
    try:
        images = str(config.images_dir())
    except Exception as exc:  # noqa: BLE001
        images = f"not available ({exc})"
    tesseract = config.tesseract_cmd() or "not configured"
    tesseract_exists = " (found)" if config.tesseract_cmd() and Path(config.tesseract_cmd()).exists() else ""
    groq = "set" if config.groq_api_key() else "**not set**"
    provider, search_key = config.search_config()
    search = f"{provider} ({'key set' if search_key else 'key not set'})"
    settings = config.settings()
    embeddings = settings.get("embeddings", {})

    return f"""## Settings

| Item | Value |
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


def build_question_bank(topic_choice, difficulty, per_topic, progress=gr.Progress()):
    if not config.groq_api_key():
        return notice("error", "GROQ_API_KEY is not set. Add it to .env and restart the app.")
    conn = open_db()
    try:
        topics = syllabus.all_topics()
        selected = topics if topic_choice == "All topics" else [
            t for t in topics if t.name == topic_choice
        ]
        if not selected:
            return notice("warn", "No matching topic.")
        quotas = [
            Quota(topic.section, topic.id, difficulty, max(0, int(per_topic)))
            for topic in selected
        ]
        client = GroqClient()
        progress(0, desc="Building question bank...")
        result = fill_shortages(
            conn, client, quotas, statuses=("Verified",),
            progress=lambda message: progress(0.5, desc=message),
        )
        return notice(
            "ok", f"Generated {result.generated}, verified {result.verified}, "
                  f"duplicates skipped {result.duplicates}, failed batches {result.failed}, "
                  f"still missing {result.remaining}."
        )
    except Exception as exc:  # noqa: BLE001 - show failures in the UI
        return notice("error", str(exc))
    finally:
        conn.close()


def build_bank_tab() -> None:
    with gr.Tab("Question Bank"):
        summary = gr.Markdown(bank_summary())
        refresh = gr.Button("Refresh")
        table = gr.Dataframe(headers=BANK_HEADERS, value=bank_rows(), interactive=False, wrap=True)
        refresh.click(lambda: (bank_summary(), bank_rows()), None, [summary, table])
        gr.Markdown("### Semantic duplicate check\nEmbeds every question locally and reports near-duplicates.")
        dup_btn = gr.Button("Find semantic duplicates")
        dup_table = gr.Dataframe(headers=DUP_HEADERS, interactive=False)

        def duplicate_report():
            conn = open_db()
            try:
                pairs = dedupe.semantic_duplicate_pairs(conn)
            finally:
                conn.close()
            return [[pair["a"], pair["b"], pair["score"]] for pair in pairs]

        dup_btn.click(duplicate_report, None, dup_table)

        with gr.Accordion("Build question bank", open=False):
            gr.Markdown(
                "Generates and verifies questions per topic, skipping what is already "
                "in the bank. Resumable: stop and rerun at any time."
            )
            topic_dd = gr.Dropdown(
                ["All topics"] + [t.name for t in syllabus.all_topics()],
                value="All topics", label="Topic",
            )
            build_diff = gr.Dropdown(["Medium", "Easy", "Hard"], value="Medium", label="Difficulty")
            per_topic = gr.Number(value=2, precision=0, label="Questions per topic", minimum=1)
            build_btn = gr.Button("Build / top up bank", variant="primary")
            build_status = gr.Markdown()
            build_btn.click(
                build_question_bank, [topic_dd, build_diff, per_topic],
                build_status, show_progress="full",
            )


def run_export(kind: str) -> str:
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
        return notice("ok", f"Saved to `{path}`")
    except Exception as exc:  # noqa: BLE001 - show failures in the UI
        return notice("error", str(exc))
    finally:
        conn.close()


def build_study_tab() -> None:
    with gr.Tab("Study Material"):
        gr.Markdown(study_summary())


def build_settings_tab() -> None:
    with gr.Tab("Settings"):
        gr.Markdown(settings_markdown())
        gr.Markdown("### Export and backup")
        with gr.Row():
            backup_btn = gr.Button("Back up now")
            questions_btn = gr.Button("Export question bank")
            results_btn = gr.Button("Export results")
            metadata_btn = gr.Button("Export document metadata")
            text_btn = gr.Button("Export extracted text")
        export_status = gr.Markdown()
        backup_btn.click(lambda: run_export("backup"), None, export_status)
        questions_btn.click(lambda: run_export("questions"), None, export_status)
        results_btn.click(lambda: run_export("results"), None, export_status)
        metadata_btn.click(lambda: run_export("metadata"), None, export_status)
        text_btn.click(lambda: run_export("text"), None, export_status)
