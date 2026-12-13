"""Mock test page: generation, exam screen, timer, autosave and submission."""

from __future__ import annotations

import streamlit as st

from fpsc import config, syllabus
from fpsc.auth import users
from fpsc.exam import ai_review, evaluator, session as exam_session, templates
from fpsc.export import pdf as pdf_exporter
from fpsc.generation.assembly import assemble_exam
from fpsc.llm import access
from fpsc.stui.common import (
    flash,
    format_seconds,
    job_owner,
    nav_markdown,
    open_db,
    show_flash,
    table,
    user_id,
)
from fpsc.ui import jobs

MODE_LABELS = {
    "Complete mock test (100 marks)": "complete",
    "English only (20 marks)": "english",
    "Professional only (80 marks)": "professional",
}
DEFAULT_DURATION = {"complete": 100, "english": 20, "professional": 80}


def _folder_choices() -> list[str]:
    topic_map = config.topic_map() or {}
    return [record["folder"] for record in topic_map.get("mappings", [])]


def _defaults() -> None:
    st.session_state.setdefault("mode_label", list(MODE_LABELS)[0])
    st.session_state.setdefault("q_count", 100)
    st.session_state.setdefault("q_duration", 100)
    st.session_state.setdefault("q_difficulty", "Mixed")
    st.session_state.setdefault("q_allow_unverified", False)
    st.session_state.setdefault("q_use_web", False)
    st.session_state.setdefault("q_topics", [])
    st.session_state.setdefault("q_folders", [])
    st.session_state.setdefault("q_allow_reuse", False)
    st.session_state.setdefault("q_bank_scope_label", "All my questions + shared FPSC bank")


def _mode_changed() -> None:
    mode = MODE_LABELS.get(st.session_state["mode_label"], "complete")
    st.session_state["q_count"] = {"complete": 100, "english": 20, "professional": 80}[mode]
    st.session_state["q_duration"] = DEFAULT_DURATION[mode]


def _uid() -> int:
    uid = user_id()
    if uid is None:
        st.error("Please sign in first.")
        st.stop()
    return uid


def _generation_worker(mode, difficulty, count, duration, statuses, use_web, topic_ids, folders,
                       allow_reuse, uid, bank_scope="all"):
    def work(progress):
        conn = open_db()
        try:
            client, source = access.client_for(conn, uid)
            progress(f"Using the {'custom' if source == 'custom' else 'default'} API key...")
            progress("Computing the blueprint...")
            result = assemble_exam(
                conn, client, mode=mode, difficulty=difficulty,
                question_count=count, duration_minutes=duration,
                statuses=statuses, generate_if_missing=True,
                use_web=use_web, professional_topics=topic_ids, folders=folders,
                allow_reuse=allow_reuse,
                progress=progress,
                user_id=uid,
                bank_scope=bank_scope,
            )
            if not result.exam_id:
                detail = ""
                if result.shortages:
                    detail = " Shortage: " + ", ".join(
                        f"{topic} ({missing})" for topic, missing in sorted(result.shortages.items())
                    )
                if result.errors:
                    detail += " Details: " + " | ".join(result.errors[:3])
                raise RuntimeError((result.message or "Could not build an exam.") + detail)
            return result.exam_id
        finally:
            conn.close()

    return work


@st.fragment(run_every=2)
def _job_poller() -> None:
    owner = job_owner()
    job = jobs.current(owner)
    if job is None:
        return
    if job.status == "running":
        st.info(f"⏳ {job.message}")
        if st.button("Cancel generation", key="cancel-generation"):
            jobs.request_cancel(owner)
            st.rerun()
        return
    if job.status == "error":
        st.error(job.message)
        if st.button("Dismiss"):
            jobs.consume(owner)
            st.rerun(scope="app")
        return
    exam_id = job.exam_id
    jobs.consume(owner)
    if exam_id:
        st.session_state["exam_id"] = exam_id
        st.session_state["q_index"] = 0
        st.session_state["results_visible"] = False
        st.session_state["save_message"] = ""
        st.rerun(scope="app")


@st.fragment(run_every=5)
def _timer(exam_id: str) -> None:
    conn = open_db()
    try:
        row = exam_session.exam_row(conn, exam_id)
        remaining = exam_session.remaining_seconds(conn, exam_id)
        expired = exam_session.time_up(conn, exam_id)
        if expired:
            exam_session.submit_exam(conn, exam_id)
    finally:
        conn.close()
    if expired:
        st.session_state["results_visible"] = True
        flash("warn", "Time is up - the test was submitted automatically.")
        st.rerun(scope="app")
        return
    if row and row["status"] == "ready":
        st.markdown(
            f"⏱ **{format_seconds(remaining)}** available - the timer starts with your first answer."
        )
        return
    st.markdown(f"⏱ **{format_seconds(remaining)}** remaining")


def _render_unfinished(uid: int) -> None:
    conn = open_db()
    try:
        exams = exam_session.unfinished_exams(conn, uid)
    finally:
        conn.close()
    if not exams:
        return
    with st.expander(f"Unfinished tests ({len(exams)})", expanded=False):
        st.caption("Saved automatically. A test counts as Completed only after it is submitted.")
        for exam in exams:
            label_col, resume_col, abandon_col = st.columns([5, 1, 1])
            state = "not started" if exam["status"] == "ready" else "in progress"
            label_col.markdown(
                f"`{exam['id']}` · {exam['answered']}/{exam['total']} answered · {state}"
            )
            if resume_col.button("Resume", key=f"resume-{exam['id']}", width="stretch"):
                st.session_state["exam_id"] = exam["id"]
                st.session_state["q_index"] = 0
                st.session_state["results_visible"] = False
                st.rerun()
            if abandon_col.button("Abandon", key=f"abandon-{exam['id']}", width="stretch"):
                conn = open_db()
                try:
                    exam_session.abandon_exam(conn, exam["id"])
                finally:
                    conn.close()
                st.rerun()


def _render_saved_tests(uid: int) -> None:
    conn = open_db()
    try:
        saved = templates.list_templates(conn, uid)
    finally:
        conn.close()
    if not saved:
        return
    with st.expander(f"Saved tests ({len(saved)})", expanded=False):
        for template in saved:
            label_col, start_col, delete_col = st.columns([5, 1, 1])
            label_col.markdown(
                f"**{template['title']}** · {template['questions']} questions · "
                f"{template['mode']} · saved {template['created_at'][:10]}"
            )
            if start_col.button("Start", key=f"start-{template['id']}", width="stretch"):
                conn = open_db()
                try:
                    new_exam = templates.clone_template_to_exam(conn, template["id"], uid)
                finally:
                    conn.close()
                st.session_state["exam_id"] = new_exam
                st.session_state["q_index"] = 0
                st.session_state["results_visible"] = False
                st.rerun()
            if delete_col.button("Delete", key=f"delete-{template['id']}", width="stretch"):
                conn = open_db()
                try:
                    templates.delete_template(conn, template["id"])
                finally:
                    conn.close()
                st.rerun()


def _render_generator() -> None:
    uid = _uid()
    st.radio("Test type", list(MODE_LABELS), horizontal=True, key="mode_label", on_change=_mode_changed)
    st.radio("Difficulty", ["Mixed", "Easy", "Medium", "Hard"], horizontal=True, key="q_difficulty")

    count_col, duration_col = st.columns(2)
    count_col.number_input("Questions", min_value=1, max_value=200, step=1, key="q_count")
    duration_col.number_input("Duration in minutes", min_value=1, max_value=300, step=1, key="q_duration")

    st.checkbox(
        "Include AI-generated questions that are not evidence-verified",
        key="q_allow_unverified",
        help="Only Verified questions are used by default; unverified ones are clearly labelled.",
    )
    st.checkbox(
        "Include web-researched questions",
        key="q_use_web",
        help="Requires SEARCH_API_KEY (Tavily, Brave or Serper).",
    )
    st.multiselect(
        "Professional topics (optional - empty = all 13)",
        [t.name for t in syllabus.professional_topics()],
        key="q_topics",
    )
    st.multiselect(
        "Study folders for generation (optional - empty = all)",
        _folder_choices(),
        key="q_folders",
    )
    from fpsc.generation.availability import SCOPE_LABELS

    st.selectbox(
        "Question source", list(SCOPE_LABELS), key="q_bank_scope_label",
        help="Which questions may be used for this mock test.",
    )
    st.checkbox(
        "Allow reuse of old questions if the bank is too small",
        key="q_allow_reuse",
        help="Off by default: every new test uses questions that were never used before.",
    )

    generate_col, resume_col = st.columns([3, 1])
    if generate_col.button("Generate New Mock Test", type="primary", width="stretch"):
        if jobs.is_running(job_owner()):
            st.warning("A generation job is already running - wait for it to finish.")
        else:
            mode = MODE_LABELS.get(st.session_state["mode_label"], "complete")
            statuses = (
                ("Verified", "Needs Review")
                if st.session_state["q_allow_unverified"] else ("Verified",)
            )
            topic_ids = [
                t.id for t in syllabus.professional_topics()
                if t.name in st.session_state["q_topics"]
            ] or None
            worker = _generation_worker(
                mode, st.session_state["q_difficulty"] or "Mixed",
                int(st.session_state["q_count"]), int(st.session_state["q_duration"]),
                statuses, bool(st.session_state["q_use_web"]), topic_ids,
                st.session_state["q_folders"] or None,
                bool(st.session_state["q_allow_reuse"]),
                user_id(),
                SCOPE_LABELS[st.session_state["q_bank_scope_label"]],
            )
            jobs.start(worker, owner=job_owner())
            st.rerun()
    if resume_col.button("Resume unfinished test", width="stretch"):
        conn = open_db()
        try:
            exam_id = exam_session.latest_in_progress(conn, uid)
        finally:
            conn.close()
        if exam_id:
            st.session_state["exam_id"] = exam_id
            st.session_state["q_index"] = 0
            st.session_state["results_visible"] = False
            st.rerun()
        else:
            st.info("No unfinished test to resume.")

    _render_unfinished(uid)
    _render_saved_tests(uid)


def _render_exam() -> None:
    exam_id = st.session_state["exam_id"]
    conn = open_db()
    try:
        row = exam_session.exam_row(conn, exam_id)
        items = exam_session.exam_questions(conn, exam_id)
    finally:
        conn.close()
    if row and row["user_id"] not in (None, _uid()):
        st.error("This test belongs to another account.")
        st.session_state["exam_id"] = None
        st.stop()
    if not row or not items:
        st.session_state["exam_id"] = None
        st.rerun()
        return
    if row["status"] == "submitted":
        st.session_state["results_visible"] = True
        st.rerun()
        return

    _timer(exam_id)
    st.markdown(f"#### Exam `{row['id']}`")
    st.caption(f"{row['mode'].capitalize()} · {row['total_marks']} marks")

    index = max(0, min(st.session_state.get("q_index", 0), len(items) - 1))
    st.session_state["q_index"] = index
    item = items[index]

    st.markdown(f"### Question {item['number']} of {len(items)}")
    st.caption(f"{item['section']} · {item['topic']} · {item['difficulty']}")
    st.markdown(item["question"])

    labels = [f"{letter}) {text}" for letter, text in item["options"].items()]
    saved = item["saved_answer"]
    default = list(item["options"]).index(saved) if saved in item["options"] else None
    key = f"ans-{exam_id}-{item['question_id']}"

    def _save_answer() -> None:
        value = st.session_state.get(key)
        if not value:
            return
        conn = open_db()
        try:
            saved_ok = exam_session.save_answer(conn, exam_id, item["question_id"], value[0])
        finally:
            conn.close()
        st.session_state["save_message"] = (
            f"Answer saved for question {item['number']}." if saved_ok
            else "Could not save: this test is already submitted."
        )

    kwargs = {} if key in st.session_state else {"index": default}
    st.radio("Choose one answer", labels, key=key, on_change=_save_answer, **kwargs)

    prev_col, next_col = st.columns(2)
    if prev_col.button("← Previous", disabled=index == 0, width="stretch"):
        st.session_state["q_index"] = index - 1
        st.session_state["save_message"] = ""
        st.rerun()
    if next_col.button("Next →", disabled=index == len(items) - 1, width="stretch"):
        st.session_state["q_index"] = index + 1
        st.session_state["save_message"] = ""
        st.rerun()

    jump_labels = [f"Question {i['number']}" + (" ✓" if i["answered"] else "") for i in items]
    jump_col, go_col = st.columns([5, 1])
    target = jump_col.selectbox(
        "Jump to question", range(len(items)), index=index,
        format_func=lambda i: jump_labels[i],
    )
    if go_col.button("Go", width="stretch"):
        st.session_state["q_index"] = int(target)
        st.session_state["save_message"] = ""
        st.rerun()

    st.markdown(nav_markdown(items))
    if st.session_state.get("save_message"):
        st.caption(st.session_state["save_message"])

    if st.button("Save & exit"):
        st.session_state["exam_id"] = None
        flash("info", "Test saved as unfinished - resume it from the Mock Test page.")
        st.rerun()

    st.divider()
    if st.button("Submit Test", type="primary"):
        st.session_state["confirm_submit"] = True
    if st.session_state.get("confirm_submit"):
        unanswered = sum(1 for item in items if not item["answered"])
        if unanswered:
            st.warning(
                f"Submit this test? {unanswered} of {len(items)} question(s) are unanswered. "
                "Answers cannot be changed after submission."
            )
        else:
            st.warning("Submit this test? Your answers cannot be changed after submission.")
        yes_col, no_col = st.columns(2)
        if yes_col.button("Confirm submit", type="primary", width="stretch"):
            conn = open_db()
            try:
                exam_session.submit_exam(conn, exam_id)
            finally:
                conn.close()
            st.session_state["confirm_submit"] = False
            st.session_state["results_visible"] = True
            st.rerun()
        if no_col.button("Cancel", width="stretch"):
            st.session_state["confirm_submit"] = False
            st.rerun()


def _run_ai_review(exam_id: str) -> None:
    conn = open_db()
    placeholder = st.empty()
    try:
        client, _ = access.client_for(conn, _uid())
        if not ai_review.wrong_items(conn, exam_id):
            st.info("No mistakes to explain - every question was answered correctly.")
            return
        with st.spinner("Writing teacher's notes..."):
            outcome = ai_review.build_review(
                conn, exam_id, client=client,
                progress=lambda message: placeholder.info(message),
            )
        if outcome["saved"]:
            flash("ok", f"Teacher's notes written for {outcome['saved']} question(s).")
        elif outcome["remaining"] == 0 and not outcome["errors"]:
            flash("info", "All mistakes already have teacher's notes.")
        else:
            flash("error", "Could not create notes: " + "; ".join(outcome["errors"][:2]))
        st.rerun()
    except Exception as exc:  # noqa: BLE001 - show the failure in the UI
        st.error(str(exc))
    finally:
        conn.close()


def _make_pdf(exam_id: str) -> None:
    conn = open_db()
    try:
        path = pdf_exporter.export_exam_pdf(conn, exam_id)
    except Exception as exc:  # noqa: BLE001 - show the failure in the UI
        st.error(str(exc))
        return
    finally:
        conn.close()
    st.success(f"PDF created: `{path}`")
    st.download_button(
        "⬇ Save assessment PDF", path.read_bytes(), file_name=path.name, mime="application/pdf"
    )


def _render_results() -> None:
    exam_id = st.session_state["exam_id"]
    conn = open_db()
    try:
        owner = exam_session.exam_row(conn, exam_id)
        if owner and owner["user_id"] not in (None, _uid()):
            st.error("This test belongs to another account.")
            st.session_state["exam_id"] = None
            st.stop()
        result = evaluator.stored_result(conn, exam_id) or {}
        items = exam_session.exam_questions(conn, exam_id)
        feedback = ai_review.feedback_markdown(conn, exam_id)
    finally:
        conn.close()

    unanswered = result.get("unanswered", 0)
    summary = (
        f"{result.get('obtained_marks', 0)}/{result.get('total_marks', 0)} "
        f"({result.get('percentage', 0)}%)"
    )
    if unanswered:
        st.warning(f"Test submitted with {unanswered} unanswered question(s): {summary}.")
    else:
        st.success(f"Test completed - all questions answered: {summary}.")

    cols = st.columns(4)
    cols[0].metric("Score", f"{result.get('obtained_marks', 0)} / {result.get('total_marks', 0)}")
    cols[1].metric("Percentage", f"{result.get('percentage', 0)}%")
    cols[2].metric("Correct", result.get("correct", 0))
    cols[3].metric("Incorrect", result.get("incorrect", 0))
    cols = st.columns(3)
    cols[0].metric("Unanswered", result.get("unanswered", 0))
    cols[1].metric("English", result.get("english_score", 0))
    cols[2].metric("Professional", result.get("professional_score", 0))

    breakdown = result.get("topic_breakdown") or {}
    if breakdown:
        st.markdown("### Topic breakdown")
        rows = []
        for topic, bucket in sorted(
            breakdown.items(), key=lambda kv: kv[1].get("correct", 0) - kv[1].get("total", 0)
        ):
            attempted = bucket.get("correct", 0) + bucket.get("incorrect", 0)
            accuracy = f"{round(100 * bucket.get('correct', 0) / attempted)}%" if attempted else "–"
            rows.append([
                topic, bucket.get("total", 0), bucket.get("correct", 0),
                bucket.get("incorrect", 0), bucket.get("unanswered", 0), accuracy,
            ])
        table(rows, ["Topic", "Total", "Correct", "Incorrect", "Unanswered", "Accuracy"])

    st.markdown("### Actions")
    ai_col, pdf_col = st.columns(2)
    if ai_col.button("Explain my mistakes (AI)", type="primary", width="stretch"):
        _run_ai_review(exam_id)
    if pdf_col.button("Download assessment PDF", width="stretch"):
        _make_pdf(exam_id)

    if feedback:
        st.markdown(feedback)

    st.markdown("### Save this test")
    title_col, save_col = st.columns([3, 1])
    template_title = title_col.text_input(
        "Test title", key="template_title", placeholder="e.g. Weekly mock 1"
    )
    if save_col.button("Save this test", width="stretch"):
        conn = open_db()
        try:
            template_id = templates.save_exam_as_template(
                conn, exam_id, template_title, user_id=_uid()
            )
        finally:
            conn.close()
        st.success(
            f"Saved as `{template_id}` - start it from Saved tests on the Mock Test page."
        )

    st.markdown("## Answer review")
    for item in items:
        saved = item.get("saved_answer")
        correct = item.get("correct_display")
        if saved is None:
            mark = "⬜ Unanswered"
        elif saved == correct:
            mark = "✅ Correct"
        else:
            mark = "❌ Incorrect"
        with st.expander(
            f"Q{item['number']} · {item['topic']} · {item['section']} · {item['difficulty']} · {mark}"
        ):
            st.markdown(item["question"])
            for letter, text in item["options"].items():
                st.markdown(f"- **{letter})** {text}")
            chosen = f"{saved}) {item['options'].get(saved, '')}" if saved else "—"
            right = f"{correct}) {item['options'].get(correct, '')}" if correct else "—"
            st.markdown(
                f"- Your answer: **{chosen}**\n"
                f"- Correct answer: **{right}**\n"
                f"- Explanation: {item.get('explanation', '')}"
            )
            if item.get("source_reference"):
                st.markdown(f"- Source: {item['source_reference']}")

    st.divider()
    if st.button("Start a new test"):
        st.session_state["exam_id"] = None
        st.session_state["results_visible"] = False
        st.session_state["confirm_submit"] = False
        st.session_state["save_message"] = ""
        st.rerun()


def render() -> None:
    _defaults()
    show_flash()
    st.title("Mock Test")
    st.caption(
        "Practice questions for the FPSC Library Assistant examination "
        "(English 20 + Professional 80) - not official past papers."
    )

    if st.session_state.get("exam_id"):
        if st.session_state.get("results_visible"):
            _render_results()
        else:
            _render_exam()
        return

    _render_generator()
    if jobs.current(job_owner()) is not None:
        _job_poller()
