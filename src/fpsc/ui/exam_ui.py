"""Mock test tab: generation, exam screen, timer, autosave, submission."""

from __future__ import annotations

import gradio as gr

from fpsc import config, syllabus
from fpsc.exam import ai_review, evaluator, session as exam_session
from fpsc.export import pdf as pdf_exporter
from fpsc.generation.assembly import assemble_exam
from fpsc.llm.groq_client import GroqClient
from fpsc.ui import jobs
from fpsc.ui.common import format_seconds, jump_choices, nav_markdown, notice, open_db

MODE_LABELS = {
    "Complete mock test (100 marks)": "complete",
    "English only (20 marks)": "english",
    "Professional only (80 marks)": "professional",
}
DEFAULT_DURATION = {"complete": 100, "english": 20, "professional": 80}
SOURCE_LABELS = {
    "Any in bank": "auto",
    "Book-grounded": "book",
    "Web-researched": "web",
    "AI only (model knowledge)": "ai",
}


def _header(conn, exam_id: str) -> str:
    row = exam_session.exam_row(conn, exam_id)
    remaining = exam_session.remaining_seconds(conn, exam_id)
    timer = f" · ⏱ **{format_seconds(remaining)}** remaining" if row["status"] == "in_progress" else ""
    return f"### {row['id']}\n**{row['mode'].capitalize()}** · {row['total_marks']} marks{timer}"


def _question_md(item: dict, total: int) -> str:
    return (
        f"### Question {item['number']} of {total}\n"
        f"**{item['section']} · {item['topic']} · {item['difficulty']}**\n\n"
        f"{item['question']}"
    )


def _options_update(item: dict):
    choices = [(f"{letter}) {text}", letter) for letter, text in item["options"].items()]
    return gr.update(choices=choices, value=item["saved_answer"])


def _exam_bundle(conn, exam_id: str, index: int, status_text: str) -> tuple:
    items = exam_session.exam_questions(conn, exam_id)
    index = max(0, min(index, len(items) - 1)) if items else 0
    item = items[index]
    return (
        status_text,
        gr.update(visible=True),
        _header(conn, exam_id),
        _question_md(item, len(items)),
        _options_update(item),
        gr.update(choices=jump_choices(items), value=index),
        nav_markdown(items),
        f"Question {index + 1} of {len(items)}",
        gr.update(visible=False),
        "",
        "",
        exam_id,
        index,
    )


def _empty_bundle(status_text: str) -> tuple:
    return (
        status_text,
        gr.update(visible=False),
        "", "", gr.update(choices=[], value=None), gr.update(choices=[], value=None),
        "", "", gr.update(visible=False), "", "", None, 0,
    )


def _results_bundle(conn, exam_id: str) -> tuple[str, str]:
    result = evaluator.stored_result(conn, exam_id) or {}
    items = exam_session.exam_questions(conn, exam_id)

    summary = [
        "## Result",
        "",
        f"**Score:** {result.get('obtained_marks', 0)} / {result.get('total_marks', 0)} "
        f"({result.get('percentage', 0)}%)",
        "",
        "| Correct | Incorrect | Unanswered | English | Professional |",
        "|---:|---:|---:|---:|---:|",
        f"| {result.get('correct', 0)} | {result.get('incorrect', 0)} | "
        f"{result.get('unanswered', 0)} | {result.get('english_score', 0)} | "
        f"{result.get('professional_score', 0)} |",
        "",
    ]
    breakdown = result.get("topic_breakdown") or {}
    if breakdown:
        summary += ["### Topic breakdown", "",
                    "| Topic | Total | Correct | Incorrect | Unanswered | Accuracy |",
                    "|---|---:|---:|---:|---:|---:|"]
        for topic, bucket in sorted(breakdown.items(), key=lambda kv: kv[1].get("correct", 0) - kv[1].get("total", 0)):
            attempted = bucket.get("correct", 0) + bucket.get("incorrect", 0)
            accuracy = f"{round(100 * bucket.get('correct', 0) / attempted)}%" if attempted else "–"
            summary.append(
                f"| {topic} | {bucket.get('total', 0)} | {bucket.get('correct', 0)} | "
                f"{bucket.get('incorrect', 0)} | {bucket.get('unanswered', 0)} | {accuracy} |"
            )

    review = ["## Answer review", ""]
    for item in items:
        saved = item.get("saved_answer")
        correct = item.get("correct_display")
        if saved is None:
            status, mark = "Unanswered", "⬜"
        elif saved == correct:
            status, mark = "Correct", "✅"
        else:
            status, mark = "Incorrect", "❌"
        options = item["options"]
        chosen = f"{saved}) {options.get(saved, '')}" if saved else "—"
        right = f"{correct}) {options.get(correct, '')}" if correct else "—"
        review += [
            "---",
            f"**Q{item['number']} · {item['topic']} · {item['section']} · {item['difficulty']}**",
            "",
            item["question"],
            "",
            f"- Your answer: **{chosen}** {mark} {status}",
            f"- Correct answer: **{right}**",
            f"- Explanation: {item.get('explanation', '')}",
        ]
        if item.get("source_reference"):
            review.append(f"- Source: {item['source_reference']}")
        review.append("")
    return "\n".join(summary), "\n".join(review)


def _folder_choices() -> list[tuple[str, str]]:
    topic_map = config.topic_map() or {}
    choices = []
    for record in topic_map.get("mappings", []):
        folder = record["folder"]
        label = f"{folder.split('/')[-1][:70]} · {folder.split('/')[0]}"
        choices.append((label, folder))
    return choices


def _generation_worker(mode, difficulty, count, duration, statuses, use_web,
                       topic_ids, folders, source_mode="auto"):
    def work(progress):
        conn = open_db()
        try:
            client = GroqClient() if config.groq_api_key() else None
            progress("Computing the blueprint...")
            result = assemble_exam(
                conn, client, mode=mode, difficulty=difficulty,
                question_count=count, duration_minutes=duration,
                statuses=statuses, generate_if_missing=client is not None,
                use_web=use_web, professional_topics=topic_ids, folders=folders,
                source_mode=source_mode,
                progress=progress,
            )
            if not result.exam_id:
                detail = ""
                if result.shortages:
                    detail = " Shortage: " + ", ".join(
                        f"{topic} ({missing})"
                        for topic, missing in sorted(result.shortages.items())
                    )
                raise RuntimeError((result.message or "Could not build an exam.") + detail)
            return result.exam_id
        finally:
            conn.close()

    return work


def on_generate(mode_label, difficulty, count, duration, allow_unverified, use_web,
                professional_topics, study_folders, source_mode_label="Any in bank"):
    if jobs.is_running():
        return (
            notice("warn", "A generation job is already running - wait for it to finish."),
        ) + (gr.skip(),) * 12
    mode = MODE_LABELS.get(mode_label, "complete")
    statuses = ("Verified", "Needs Review") if allow_unverified else ("Verified",)
    selected_topics = professional_topics or []
    topic_ids = [
        t.id for t in syllabus.professional_topics()
        if t.name in selected_topics
    ]
    if selected_topics and not topic_ids:
        return (
            notice("error", "The selected professional topics no longer match the syllabus. "
                            "Re-select them and try again."),
        ) + (gr.skip(),) * 12
    topic_ids = topic_ids or None
    worker = _generation_worker(
        mode, difficulty or "Mixed",
        int(count) if count else None,
        int(duration) if duration else DEFAULT_DURATION[mode],
        statuses, bool(use_web), topic_ids, study_folders or None,
        SOURCE_LABELS.get(source_mode_label, "auto"),
    )
    job = jobs.start(worker)
    return (
        notice("info", f"⏳ Generation started in the background (job {job.job_id}). "
                       "This page updates automatically when the exam is ready."),
        gr.update(visible=False),
        gr.skip(), gr.skip(), gr.skip(), gr.skip(), gr.skip(), gr.skip(),
        gr.update(visible=False), gr.skip(), gr.skip(), None, 0,
    )


def on_resume():
    conn = open_db()
    try:
        exam_id = exam_session.latest_in_progress(conn)
        if not exam_id:
            return _empty_bundle(notice("info", "No unfinished test to resume."))
        return _exam_bundle(conn, exam_id, 0, notice("ok", f"Resumed {exam_id}."))
    finally:
        conn.close()


def on_navigate(exam_id, index, delta):
    if not exam_id:
        return (gr.skip(),) * 6
    conn = open_db()
    try:
        items = exam_session.exam_questions(conn, exam_id)
        new_index = max(0, min((index or 0) + delta, len(items) - 1))
        item = items[new_index]
        return (
            new_index, _question_md(item, len(items)), _options_update(item),
            gr.update(choices=jump_choices(items), value=new_index),
            nav_markdown(items), f"Question {new_index + 1} of {len(items)}",
        )
    finally:
        conn.close()


def on_jump(exam_id, index):
    if not exam_id or index is None:
        return (gr.skip(),) * 6
    conn = open_db()
    try:
        items = exam_session.exam_questions(conn, exam_id)
        index = max(0, min(int(index), len(items) - 1))
        item = items[index]
        return (
            index, _question_md(item, len(items)), _options_update(item),
            gr.update(choices=jump_choices(items), value=index),
            nav_markdown(items), f"Question {index + 1} of {len(items)}",
        )
    finally:
        conn.close()


def on_answer(exam_id, index, selected):
    if not exam_id or selected is None:
        return (gr.skip(),) * 3
    conn = open_db()
    try:
        items = exam_session.exam_questions(conn, exam_id)
        index = max(0, min(index or 0, len(items) - 1))
        saved = exam_session.save_answer(conn, exam_id, items[index]["question_id"], selected)
        items = exam_session.exam_questions(conn, exam_id)
        message = (
            f"Answer saved for question {index + 1}."
            if saved else "Could not save: this test is already submitted."
        )
        return nav_markdown(items), message, gr.update(choices=jump_choices(items), value=index)
    finally:
        conn.close()


def on_submit(exam_id):
    if not exam_id:
        return ("", gr.skip(), gr.skip(), gr.skip(), gr.skip(), None, gr.update(visible=False))
    conn = open_db()
    try:
        result = exam_session.submit_exam(conn, exam_id)
        results_md, review_md = _results_bundle(conn, exam_id)
        status = notice(
            "ok", f"Test submitted: {result['obtained_marks']}/{result['total_marks']} "
                  f"({result['percentage']}%)."
        )
        return (status, gr.update(visible=False), gr.update(visible=True),
                results_md, review_md, exam_id, gr.update(visible=False))
    finally:
        conn.close()


def on_ai_review(exam_id):
    if not exam_id:
        return notice("warn", "Take and submit a test first."), ""
    conn = open_db()
    try:
        if not ai_review.wrong_items(conn, exam_id):
            return notice("info", "No mistakes to explain - every question was answered correctly."), ""
        outcome = ai_review.build_review(conn, exam_id)
        markdown = ai_review.feedback_markdown(conn, exam_id)
        if outcome["saved"]:
            status = notice("ok", f"Teacher's notes written for {outcome['saved']} question(s).")
        elif outcome["remaining"] == 0 and not outcome["errors"]:
            status = notice("info", "All mistakes already have teacher's notes.")
        else:
            status = notice("error", "Could not create notes: " + "; ".join(outcome["errors"][:2]))
        return status, markdown
    except Exception as exc:  # noqa: BLE001 - show the failure in the UI
        return notice("error", str(exc)), ""
    finally:
        conn.close()


def on_pdf(exam_id):
    if not exam_id:
        return None, notice("warn", "Take and submit a test first.")
    conn = open_db()
    try:
        path = pdf_exporter.export_exam_pdf(conn, exam_id)
        return str(path), notice("ok", f"PDF saved: `{path}`")
    except Exception as exc:  # noqa: BLE001
        return None, notice("error", str(exc))
    finally:
        conn.close()


def on_tick(exam_id):
    job = jobs.current()
    if job and job.status == "running":
        return (notice("info", f"⏳ {job.message}"),) + (gr.skip(),) * 12
    if job and job.status == "error":
        message = notice("error", job.message)
        jobs.consume()
        return (message,) + (gr.skip(),) * 12
    if job and job.status == "done":
        exam_id_ready = job.exam_id
        if exam_id_ready and exam_id_ready != exam_id:
            conn = open_db()
            try:
                bundle = _exam_bundle(
                    conn, exam_id_ready, 0,
                    notice("ok", f"Exam ready: {exam_id_ready}. Good luck!"),
                )
            finally:
                conn.close()
            jobs.consume()
            return bundle
        jobs.consume()
        return (gr.skip(),) * 13
    if not exam_id:
        return (gr.skip(),) * 13
    conn = open_db()
    try:
        row = exam_session.exam_row(conn, exam_id)
        if not row or row["status"] != "in_progress":
            return (gr.skip(),) * 13
        remaining = exam_session.remaining_seconds(conn, exam_id)
        if remaining > 0:
            return (gr.skip(), gr.skip(), _header(conn, exam_id)) + (gr.skip(),) * 10
        result = exam_session.submit_exam(conn, exam_id)
        results_md, review_md = _results_bundle(conn, exam_id)
        status = notice(
            "warn", f"Time is up - the test was submitted automatically "
                    f"({result['obtained_marks']}/{result['total_marks']})."
        )
        return (status, gr.update(visible=False), _header(conn, exam_id), gr.skip(), gr.skip(),
                gr.skip(), gr.skip(), gr.skip(), gr.update(visible=True), results_md,
                review_md, gr.skip(), gr.skip())
    finally:
        conn.close()


def build_exam_tab() -> None:
    with gr.Tab("Mock Test"):
        gr.Markdown(
            "# FPSC Library Assistant\n"
            "Practice mock tests for the FPSC Library Assistant examination "
            "(English 20 + Professional 80). These are practice questions, not official past papers."
        )
        with gr.Row():
            mode = gr.Radio(list(MODE_LABELS), value=list(MODE_LABELS)[0], label="Test type")
            difficulty = gr.Radio(["Mixed", "Easy", "Medium", "Hard"], value="Mixed", label="Difficulty")
        with gr.Row():
            count = gr.Number(label="Questions", value=100, precision=0, minimum=1, maximum=200)
            duration = gr.Number(label="Duration in minutes", value=100, precision=0, minimum=1)
        source = gr.Radio(
            list(SOURCE_LABELS), value="Any in bank", label="Question source",
            info="Filters both bank selection and generation (book, web or model knowledge).",
        )
        mode.change(
            lambda label: (
                gr.update(value={"complete": 100, "english": 20, "professional": 80}.get(
                    MODE_LABELS.get(label, "complete"), 100)),
                gr.update(value=DEFAULT_DURATION.get(MODE_LABELS.get(label, "complete"), 100)),
            ),
            mode, [count, duration],
        )
        allow_unverified = gr.Checkbox(
            value=False,
            label="Include AI-generated questions that are not evidence-verified",
            info="Only Verified questions are used by default; unverified ones are clearly labelled.",
        )
        use_web = gr.Checkbox(
            value=False,
            label="Include web-researched questions",
            info="Requires SEARCH_API_KEY (Tavily, Brave or Serper).",
        )
        professional_topics = gr.Dropdown(
            [t.name for t in syllabus.professional_topics()],
            multiselect=True, value=[],
            label="Professional topics (optional - empty = all 13)",
        )
        study_folders = gr.Dropdown(
            _folder_choices(), multiselect=True, value=[],
            label="Study folders for generation (optional - empty = all)",
        )
        with gr.Row():
            generate_btn = gr.Button("Generate New Mock Test", variant="primary", scale=3)
            resume_btn = gr.Button("Resume unfinished test", scale=1)
        status_md = gr.Markdown()

        with gr.Group(visible=False) as exam_group:
            exam_header = gr.Markdown()
            question_md = gr.Markdown()
            options = gr.Radio(choices=[], label="Choose one answer", preserved_by_key=[])
            with gr.Row():
                prev_btn = gr.Button("← Previous")
                next_btn = gr.Button("Next →")
            jump = gr.Dropdown(choices=[], label="Jump to question", value=None,
                               preserved_by_key=[])
            nav_md = gr.Markdown()
            save_md = gr.Markdown()
            submit_btn = gr.Button("Submit Test", variant="stop")
            with gr.Group(visible=False) as confirm_group:
                gr.Markdown("### Submit this test?\nYour answers cannot be changed after submission.")
                with gr.Row():
                    confirm_btn = gr.Button("Confirm submit", variant="stop")
                    cancel_btn = gr.Button("Cancel")

        with gr.Group(visible=False) as results_group:
            results_md = gr.Markdown()
            with gr.Row():
                ai_review_btn = gr.Button("Explain my mistakes (AI)", variant="primary")
                pdf_btn = gr.Button("Download assessment PDF")
            action_status = gr.Markdown()
            ai_feedback_md = gr.Markdown()
            pdf_file = gr.File(label="Assessment PDF", interactive=False)
            review_md = gr.Markdown()

        exam_state = gr.State(None)
        index_state = gr.State(0)
        timer = gr.Timer(1)

        generate_outputs = [
            status_md, exam_group, exam_header, question_md, options, jump, nav_md,
            save_md, results_group, results_md, review_md, exam_state, index_state,
        ]
        generate_btn.click(
            on_generate,
            [mode, difficulty, count, duration, allow_unverified, use_web,
             professional_topics, study_folders, source],
            generate_outputs, show_progress="full",
        )
        resume_btn.click(on_resume, [], generate_outputs)

        navigate_outputs = [index_state, question_md, options, jump, nav_md, save_md]
        prev_btn.click(lambda exam_id, index: on_navigate(exam_id, index, -1),
                       [exam_state, index_state], navigate_outputs)
        next_btn.click(lambda exam_id, index: on_navigate(exam_id, index, 1),
                       [exam_state, index_state], navigate_outputs)
        jump.input(on_jump, [exam_state, jump], navigate_outputs)
        options.input(on_answer, [exam_state, index_state, options], [nav_md, save_md, jump])
        submit_btn.click(lambda: gr.update(visible=True), None, confirm_group)
        cancel_btn.click(lambda: gr.update(visible=False), None, confirm_group)
        confirm_btn.click(
            on_submit, [exam_state],
            [status_md, exam_group, results_group, results_md, review_md, exam_state, confirm_group],
        )
        timer.tick(on_tick, [exam_state], generate_outputs)
        ai_review_btn.click(
            on_ai_review, [exam_state], [action_status, ai_feedback_md], show_progress="full"
        )
        pdf_btn.click(on_pdf, [exam_state], [pdf_file, action_status])
