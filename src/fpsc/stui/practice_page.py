"""Practice Questions: multi-format generation, grading and progress."""

from __future__ import annotations

import json

import streamlit as st

from fpsc.ingest import document_topics, documents
from fpsc.llm import access
from fpsc.practice import service
from fpsc.stui.common import open_db, table, user_id


def _uid() -> int:
    uid = user_id()
    if uid is None:
        st.error("Please sign in first.")
        st.stop()
    return uid


def _scope_and_topic(conn, uid: int) -> tuple[str | None, str | None]:
    docs = documents.list_documents(conn, uid)
    labels = {"All my documents": None} | {d["title"]: d["id"] for d in docs}
    choice = st.selectbox("Study material", list(labels), key="practice-scope")
    document_id = labels[choice]

    topics = document_topics.topics_for_user(conn, uid)
    if document_id:
        topics = [t for t in topics if t["document_id"] == document_id]
    names = ["Any important concept"] + sorted({t["topic"] for t in topics})
    focus = st.selectbox("Topic focus", names, key="practice-topic")
    return document_id, (None if focus == names[0] else focus)


def _render_item(item: dict) -> None:
    with st.container(border=True):
        st.markdown(
            f"**{item['question_type']} · {item['topic']} · {item['difficulty']}**"
        )
        st.markdown(item["prompt"])
        options = json.loads(item["options_json"] or "{}")
        key = f"ans-{item['id']}"
        if item["question_type"] in service.OBJECTIVE_TYPES:
            labels = [f"{letter}) {text}" for letter, text in options.items()]
            choice = st.radio("Choose one", labels, index=None, key=key)
            answer = choice[0] if choice else ""
        else:
            answer = st.text_area("Your answer", key=key, height=120)

        if st.button("Check answer", key=f"check-{item['id']}"):
            conn = open_db()
            try:
                client, _ = access.client_for(conn, user_id())
                st.session_state[f"result-{item['id']}"] = service.evaluate_item(
                    conn, user_id(), item["id"], answer, client
                )
            except Exception as exc:  # noqa: BLE001 - show failures in the UI
                st.error(str(exc))
            finally:
                conn.close()

        result = st.session_state.get(f"result-{item['id']}")
        if result:
            icon = {"correct": "✅", "partially_correct": "🟡"}.get(result["verdict"], "❌")
            st.markdown(
                f"{icon} **{result['verdict'].replace('_', ' ').title()}** - {result['score']}/100"
            )
            st.markdown(result["feedback"])


def _progress(conn, uid: int) -> None:
    data = service.progress(conn, uid)
    if not data:
        return
    st.markdown("### Your progress")
    table(
        [[kind, bucket["correct"], bucket["partial"], bucket["wrong"], f"{bucket['accuracy']}%"]
         for kind, bucket in data.items()],
        ["Type", "Correct", "Partial", "Wrong", "Accuracy"],
    )


def render() -> None:
    uid = _uid()
    st.title("Practice Questions")
    st.caption(
        "Generate questions in several formats from your documents, answer them, "
        "and get graded with explanations."
    )
    conn = open_db()
    try:
        if not documents.list_documents(conn, uid):
            st.info("Upload study material in **My Documents** first.")
            return
        document_id, topic = _scope_and_topic(conn, uid)

        with st.expander("Generate questions", expanded=True):
            types = st.multiselect(
                "Question types", service.PRACTICE_TYPES,
                default=["MCQ", "Short answer"], key="practice-types",
            )
            difficulty = st.selectbox("Difficulty", ["Easy", "Medium", "Hard"],
                                      index=1, key="practice-difficulty")
            count = st.number_input("How many", min_value=1, max_value=10, value=5,
                                    step=1, key="practice-count")
            if st.button("Generate questions", type="primary"):
                try:
                    client, source = access.client_for(conn, uid)
                    with st.spinner(f"Writing questions ({source} API)..."):
                        items = service.generate_items(
                            conn, uid, client, document_id=document_id, topic=topic,
                            question_types=types, difficulty=difficulty, count=int(count),
                        )
                    st.session_state["practice_items"] = items
                    st.success(f"Generated {len(items)} question(s).")
                except Exception as exc:  # noqa: BLE001
                    st.error(str(exc))

        if not st.session_state.get("practice_items"):
            recent = service.list_items(conn, uid, limit=10)
            if recent and st.button("Load my 10 most recent questions"):
                st.session_state["practice_items"] = recent
                st.rerun()

        for item in st.session_state.get("practice_items", []):
            _render_item(item)

        _progress(conn, uid)

        st.markdown("### Ask your own question")
        question = st.text_input("Your question about the material", key="practice-ask")
        if st.button("Get answer", disabled=not question.strip()):
            try:
                client, source = access.client_for(conn, uid)
                with st.spinner(f"Thinking ({source} API)..."):
                    result = service.ask_question(conn, uid, question, client, document_id)
            except Exception as exc:  # noqa: BLE001
                st.error(str(exc))
            else:
                st.markdown(result["answer"])
                if result["sources"]:
                    st.caption("Sources: " + " · ".join(result["sources"][:4]))
    finally:
        conn.close()
