"""Question bank: browse, semantic duplicate check and bank building."""

from __future__ import annotations

import json

import streamlit as st

from fpsc import config, syllabus
from fpsc.generation import dedupe
from fpsc.generation.blueprint import Quota
from fpsc.generation.generator import fill_shortages
from fpsc.generation.verifier import evidence_for, verify_and_store
from fpsc.llm.groq_client import GroqClient
from fpsc.llm.schemas import MCQ
from fpsc.stui.common import open_db, table

BANK_HEADERS = ["ID", "Section", "Topic", "Difficulty", "Status", "Question"]
DUP_HEADERS = ["Question A", "Question B", "Similarity"]


def _bank_summary() -> str:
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
        f"**Question bank:** {total} questions  \n**By status:** {status}  \n"
        f"**By section:** {sections}\n\n"
        "Only questions marked `Verified` are used by default. `Needs Review` questions are "
        "AI-generated and not evidence-verified yet."
    )


def _bank_rows(limit: int = 200) -> list[list]:
    conn = open_db()
    try:
        rows = conn.execute(
            "SELECT id, section, topic, difficulty, verification_status, question "
            "FROM questions ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    finally:
        conn.close()
    return [
        [r["id"], r["section"], r["topic"], r["difficulty"], r["verification_status"],
         (r["question"][:110] + "…") if len(r["question"]) > 110 else r["question"]]
        for r in rows
    ]


def _build_question_bank(topic_choice: str, difficulty: str, per_topic: int) -> None:
    if not config.groq_api_key():
        st.error("GROQ_API_KEY is not set. Add it to .env (or Streamlit secrets) and restart.")
        return
    conn = open_db()
    status = st.empty()
    try:
        topics = syllabus.all_topics()
        selected = topics if topic_choice == "All topics" else [
            t for t in topics if t.name == topic_choice
        ]
        if not selected:
            st.warning("No matching topic.")
            return
        quotas = [
            Quota(topic.section, topic.id, difficulty, max(0, int(per_topic)))
            for topic in selected
        ]
        client = GroqClient()
        with st.spinner("Building question bank..."):
            result = fill_shortages(
                conn, client, quotas, statuses=("Verified",),
                progress=lambda message: status.info(message),
            )
        st.success(
            f"Generated {result.generated}, verified {result.verified}, "
            f"duplicates skipped {result.duplicates}, failed batches {result.failed}, "
            f"still missing {result.remaining}."
        )
    except Exception as exc:  # noqa: BLE001 - show failures in the UI
        st.error(str(exc))
    finally:
        conn.close()


def _pending_count() -> int:
    conn = open_db()
    try:
        return conn.execute(
            "SELECT COUNT(*) AS n FROM questions WHERE verification_status='Needs Review'"
        ).fetchone()["n"]
    finally:
        conn.close()


def _verify_pending(limit: int) -> None:
    """One click: independently verify a batch of Needs Review questions."""
    if not config.groq_api_key():
        st.error("GROQ_API_KEY is not set. Add it to .env (or Streamlit secrets) and restart.")
        return
    conn = open_db()
    client = GroqClient()
    try:
        rows = conn.execute(
            "SELECT id, section, topic, topic_id, difficulty, question, options_json, "
            "correct_answer, explanation FROM questions "
            "WHERE verification_status='Needs Review' ORDER BY id LIMIT ?", (limit,),
        ).fetchall()
        if not rows:
            st.info("No pending questions to verify.")
            return
        progress = st.progress(0.0, text="Verifying questions...")
        verified = rejected = review = errors = 0
        for index, row in enumerate(rows, start=1):
            progress.progress(
                (index - 1) / len(rows),
                text=f"Verifying {row['id']} ({index}/{len(rows)})",
            )
            try:
                mcq = MCQ(
                    section=row["section"], topic=row["topic"], difficulty=row["difficulty"],
                    question=row["question"], options=json.loads(row["options_json"]),
                    correct_answer=row["correct_answer"], explanation=row["explanation"],
                )
                evidence = evidence_for(row["topic_id"] or None, row["question"])
                outcome = verify_and_store(conn, client, row["id"], mcq, row["topic"], evidence)
                if outcome.verdict == "Verified":
                    verified += 1
                elif outcome.verdict == "Rejected":
                    rejected += 1
                else:
                    review += 1
            except Exception as exc:  # noqa: BLE001 - one failure must not stop the batch
                errors += 1
                st.warning(f"{row['id']}: {exc}")
        progress.progress(1.0, text="Verification finished")
        st.success(
            f"Verified {verified}, rejected {rejected}, still needs review {review}, "
            f"errors {errors}."
        )
    finally:
        conn.close()


def render() -> None:
    st.title("Question Bank")
    st.markdown(_bank_summary())
    if st.button("Refresh"):
        st.rerun()
    table(_bank_rows(), BANK_HEADERS, width="stretch")

    st.markdown("### Semantic duplicate check")
    st.caption("Embeds every question locally and reports near-duplicates.")
    if st.button("Find semantic duplicates"):
        conn = open_db()
        try:
            with st.spinner("Embedding and comparing questions..."):
                pairs = dedupe.semantic_duplicate_pairs(conn)
        finally:
            conn.close()
        table([[p["a"], p["b"], p["score"]] for p in pairs], DUP_HEADERS,
              width="stretch")

    with st.expander("Build question bank"):
        st.markdown(
            "Generates and verifies questions per topic, skipping what is already in the "
            "bank. Resumable: stop and rerun at any time."
        )
        topic = st.selectbox("Topic", ["All topics"] + [t.name for t in syllabus.all_topics()])
        difficulty = st.selectbox("Difficulty", ["Medium", "Easy", "Hard"])
        per_topic = st.number_input("Questions per topic", min_value=1, value=2, step=1)
        if st.button("Build / top up bank", type="primary"):
            _build_question_bank(topic, difficulty, int(per_topic))

    with st.expander("Verify pending questions"):
        st.markdown(
            "Runs the independent AI check on questions marked `Needs Review` and updates "
            "their status to Verified, Needs Review or Rejected. One Groq call per question, "
            "so it respects rate limits by working in batches."
        )
        pending = _pending_count()
        st.caption(f"{pending} question(s) pending verification")
        if pending:
            verify_limit = st.number_input(
                "Questions to verify now", min_value=1, max_value=pending,
                value=min(10, pending), step=1,
            )
            if st.button("Verify pending questions", type="primary"):
                _verify_pending(int(verify_limit))
