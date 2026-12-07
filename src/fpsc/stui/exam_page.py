"""Mock test page: generation, exam screen, timer, autosave and submission."""

from __future__ import annotations

import streamlit as st

from fpsc import config, syllabus
from fpsc.exam import ai_review, evaluator, session as exam_session
from fpsc.export import pdf as pdf_exporter
from fpsc.generation.assembly import assemble_exam
from fpsc.llm.groq_client import GroqClient
from fpsc.stui.common import (
    flash,
    format_seconds,
    nav_markdown,
    open_db,
    show_flash,
    table,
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


def _mode_changed() -> None:
    mode = MODE_LABELS.get(st.session_state["mode_label"], "complete")
    st.session_state["q_count"] = {"complete": 100, "english": 20, "professional": 80}[mode]
    st.session_state["q_duration"] = DEFAULT_DURATION[mode]


def _generation_worker(mode, difficulty, count, duration, statuses, use_web, topic_ids, folders):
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
                progress=progress,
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
            exam_session.start_exam(conn, result.exam_id)
            return result.exam_id
        finally:
            conn.close()

    return work


@st.fragment(run_every=2)
def _job_poller() -> None:
    job = jobs.current()
    if job is None:
        return
    if job.status == "running":
        st.info(f"⏳ {job.message}")
        return
    if job.status == "error":
        st.error(job.message)
        if st.button("Dismiss"):
            jobs.consume()
            st.rerun(scope="app")
        return
    exam_id = job.exam_id
    jobs.consume()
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
    st.markdown(f"⏱ **{format_seconds(remaining)}** remaining")


def _render_generator() -> None:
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

    generate_col, resume_col = st.columns([3, 1])
    if generate_col.button("Generate New Mock Test", type="primary", width="stretch"):
        if jobs.is_running():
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
            )
            jobs.start(worker)
            st.rerun()
    if resume_col.button("Resume unfinished test", width="stretch"):
        conn = open_db()
        try:
            exam_id = exam_session.latest_in_progress(conn)
        finally:
            conn.close()
        if exam_id:
            st.session_state["exam_id"] = exam_id
            st.session_state["q_index"] = 0
            st.session_state["results_visible"] = False
            st.rerun()
        else:
            st.info("No unfinished test to resume.")


def _render_exam() -> None:
    exam_id = st.session_state["exam_id"]
    conn = open_db()
    try:
        row = exam_session.exam_row(conn, exam_id)
        items = exam_session.exam_questions(conn, exam_id)
    finally:
        conn.close()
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

    st.divider()
    if st.button("Submit Test", type="primary"):
        st.session_state["confirm_submit"] = True
    if st.session_state.get("confirm_submit"):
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
    if not config.groq_api_key():
        st.error("GROQ_API_KEY is not set. Add it to .env (or Streamlit secrets) and restart.")
        return
    conn = open_db()
    placeholder = st.empty()
    try:
        if not ai_review.wrong_items(conn, exam_id):
            st.info("No mistakes to explain - every question was answered correctly.")
            return
        with st.spinner("Writing teacher's notes..."):
            outcome = ai_review.build_review(
                conn, exam_id, progress=lambda message: placeholder.info(message)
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
        result = evaluator.stored_result(conn, exam_id) or {}
        items = exam_session.exam_questions(conn, exam_id)
        feedback = ai_review.feedback_markdown(conn, exam_id)
    finally:
        conn.close()

    st.success(
        f"Test submitted: {result.get('obtained_marks', 0)}/{result.get('total_marks', 0)} "
        f"({result.get('percentage', 0)}%)."
    )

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
    if jobs.current() is not None:
        _job_poller()
