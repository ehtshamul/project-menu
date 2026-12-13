"""Question bank: browse, semantic duplicate check and bank building."""

from __future__ import annotations

import json

import streamlit as st

from fpsc import config, syllabus
from fpsc.generation import dedupe, doc_generation
from fpsc.generation.blueprint import Quota
from fpsc.generation.generator import fill_shortages
from fpsc.generation.verifier import evidence_for, verify_and_store
from fpsc.ingest import document_topics
from fpsc.llm import access
from fpsc.llm.schemas import MCQ
from fpsc.stui.common import open_db, table, user_id

BANK_HEADERS = ["ID", "Section", "Topic", "Difficulty", "Status", "Question"]
DUP_HEADERS = ["Question A", "Question B", "Similarity"]


def _bank_summary() -> str:
    uid = user_id()
    conn = open_db()
    try:
        total = conn.execute(
            "SELECT COUNT(*) AS n FROM questions WHERE user_id IS NULL OR user_id=?",
            (uid,),
        ).fetchone()["n"]
        status_rows = conn.execute(
            "SELECT verification_status, COUNT(*) AS n FROM questions "
            "WHERE user_id IS NULL OR user_id=? GROUP BY verification_status", (uid,)
        ).fetchall()
        section_rows = conn.execute(
            "SELECT section, COUNT(*) AS n FROM questions "
            "WHERE user_id IS NULL OR user_id=? GROUP BY section", (uid,)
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
            "FROM questions WHERE user_id IS NULL OR user_id=? ORDER BY id DESC LIMIT ?",
            (user_id(), limit),
        ).fetchall()
    finally:
        conn.close()
    return [
        [r["id"], r["section"], r["topic"], r["difficulty"], r["verification_status"],
         (r["question"][:110] + "…") if len(r["question"]) > 110 else r["question"]]
        for r in rows
    ]


def _build_question_bank(topic_choice: str, difficulty: str, per_topic: int) -> None:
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
        client, source = access.client_for(conn, user_id())
        status.caption(f"Using the {source} API key.")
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
        for error in result.errors[:5]:
            st.warning(error)
        if result.topics:
            table(
                [[t["topic"], t["difficulty"], t["requested"], t["generated"],
                  t["verified"], t["failed"]] for t in result.topics],
                ["Topic", "Difficulty", "Requested", "Generated", "Verified", "Failed"],
            )
    except Exception as exc:  # noqa: BLE001 - show failures in the UI
        st.error(str(exc))
    finally:
        conn.close()


def _document_topic_options() -> dict[str, dict]:
    conn = open_db()
    try:
        topics = document_topics.topics_for_user(conn, user_id())
    finally:
        conn.close()
    return {
        f"{t['title']} · {t['topic']} (p. {t['page_start']}-{t['page_end']})": t
        for t in topics
    }


def _generate_from_document_topic(option: dict, section: str, difficulty: str,
                                  count: int) -> None:
    conn = open_db()
    status = st.empty()
    try:
        from fpsc.chat import service as chat_service

        client, source = access.client_for(conn, user_id())
        status.caption(f"Using the {source} API key.")
        with st.spinner("Generating questions from your document..."):
            result = doc_generation.generate_for_document_topic(
                conn, client,
                user_id=user_id(),
                document_id=option["document_id"],
                topic=option["topic"],
                difficulty=difficulty,
                count=int(count),
                section=section,
                page_start=option["page_start"],
                page_end=option["page_end"],
                style_notes=chat_service.style_notes(conn, user_id()),
                progress=lambda message: status.info(message),
            )
        st.success(
            f"Generated {result.generated}, verified {result.verified}, "
            f"duplicates skipped {result.duplicates}, failed {result.failed}."
        )
        for error in result.errors[:3]:
            st.warning(error)
    except Exception as exc:  # noqa: BLE001 - show failures in the UI
        st.error(str(exc))
    finally:
        conn.close()


def _pending_count() -> int:
    conn = open_db()
    try:
        return conn.execute(
            "SELECT COUNT(*) AS n FROM questions WHERE verification_status='Needs Review' "
            "AND (user_id IS NULL OR user_id=?)", (user_id(),)
        ).fetchone()["n"]
    finally:
        conn.close()


def _verify_pending(limit: int) -> None:
    """One click: independently verify a batch of Needs Review questions."""
    conn = open_db()
    try:
        client, source = access.client_for(conn, user_id())
        st.caption(f"Using the {source} API key.")
        rows = conn.execute(
            "SELECT id, section, topic, topic_id, difficulty, question, options_json, "
            "correct_answer, explanation FROM questions "
            "WHERE verification_status='Needs Review' AND (user_id IS NULL OR user_id=?) "
            "ORDER BY id LIMIT ?", (user_id(), limit),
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


def _review_section() -> None:
    """Manual review of questions that could not be auto-verified."""
    conn = open_db()
    try:
        rows = conn.execute(
            "SELECT id, topic, substr(question, 1, 90) AS preview, verification_json "
            "FROM questions WHERE verification_status='Needs Review' "
            "AND (user_id IS NULL OR user_id=?) ORDER BY id DESC LIMIT 100",
            (user_id(),),
        ).fetchall()
    finally:
        conn.close()
    with st.expander("Review questions (admin)"):
        if not rows:
            st.caption("Nothing is waiting for review.")
            return
        labels = {f"{r['id']} · {r['topic']}: {r['preview']}": r for r in rows}
        choice = st.selectbox("Question", list(labels), key="review-question")
        row = labels[choice]
        st.caption(f"Stored reason: {row['verification_json'] or 'none'}")
        approve_col, reject_col = st.columns(2)
        if approve_col.button("Approve as Verified", type="primary", key="review-approve"):
            conn = open_db()
            try:
                conn.execute(
                    "UPDATE questions SET verification_status='Verified', verification_json=? "
                    "WHERE id=?",
                    (json.dumps({"verdict": "Verified",
                                 "notes": "Manually reviewed and approved."}), row["id"]),
                )
                conn.commit()
            finally:
                conn.close()
            st.success("Approved.")
            st.rerun()
        if reject_col.button("Reject", key="review-reject"):
            conn = open_db()
            try:
                conn.execute(
                    "UPDATE questions SET verification_status='Rejected', verification_json=? "
                    "WHERE id=?",
                    (json.dumps({"verdict": "Rejected",
                                 "notes": "Manually reviewed and rejected."}), row["id"]),
                )
                conn.commit()
            finally:
                conn.close()
            st.warning("Rejected.")
            st.rerun()


def _question_feedback_section() -> None:
    conn = open_db()
    try:
        rows = conn.execute(
            "SELECT id, topic, substr(question, 1, 80) AS preview FROM questions "
            "WHERE user_id=? ORDER BY id DESC LIMIT 50", (user_id(),)
        ).fetchall()
    finally:
        conn.close()
    with st.expander("Rate generated questions"):
        if not rows:
            st.caption("No questions of your own yet - generate some from your documents first.")
            return
        labels = {f"{r['id']} · {r['topic']}: {r['preview']}": r["id"] for r in rows}
        choice = st.selectbox("Question", list(labels), key="fb-question")
        rating = st.radio("Rating", ["👍 Good", "👎 Needs improvement"], horizontal=True,
                          key="fb-rating")
        comment = st.text_area("What should be improved? (optional)", key="fb-comment")
        if st.button("Send question feedback", key="fb-send"):
            from fpsc.chat import service as chat_service

            conn = open_db()
            try:
                chat_service.add_feedback(
                    conn, user_id(), "question", labels[choice],
                    "up" if rating.startswith("👍") else "down", comment,
                )
            finally:
                conn.close()
            st.success("Thanks - your feedback guides future question generation.")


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

    with st.expander("Build question bank from my documents", expanded=True):
        st.markdown(
            "Topics are extracted automatically from the documents you uploaded. "
            "Choose a topic to generate and verify questions from your own material."
        )
        options = _document_topic_options()
        if not options:
            st.info("No document topics yet. Upload a document in **My Documents** - "
                    "its topics will appear here automatically.")
        else:
            choice = st.selectbox("Topic", list(options), key="doc-topic-choice")
            section_col, difficulty_col, count_col = st.columns(3)
            section = section_col.selectbox("Section", ["Professional", "English"],
                                            key="doc-section")
            difficulty = difficulty_col.selectbox("Difficulty", ["Medium", "Easy", "Hard"],
                                                  key="doc-difficulty")
            count = count_col.number_input("Questions", min_value=1, max_value=10,
                                           value=5, step=1, key="doc-count")
            if st.button("Generate questions from topic", type="primary"):
                _generate_from_document_topic(options[choice], section, difficulty, int(count))

    if st.session_state.get("user", {}).get("role") == "admin":
        with st.expander("Build FPSC syllabus bank (admin)"):
            st.markdown(
                "Generates and verifies questions per syllabus topic, skipping what is "
                "already in the bank. Resumable: stop and rerun at any time."
            )
            topic = st.selectbox("Topic", ["All topics"] + [t.name for t in syllabus.all_topics()],
                                 key="syllabus-topic")
            difficulty = st.selectbox("Difficulty", ["Medium", "Easy", "Hard"],
                                      key="syllabus-difficulty")
            per_topic = st.number_input("Questions per topic", min_value=1, value=2, step=1,
                                        key="syllabus-count")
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

    _question_feedback_section()
    if st.session_state.get("user", {}).get("role") == "admin":
        _review_section()
