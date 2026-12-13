"""Learning Modes: Teacher Mode (explain + check) and Student Mode (ask + grade)."""

from __future__ import annotations

import streamlit as st

from fpsc import config
from fpsc.chat import service
from fpsc.ingest import documents
from fpsc.learning import tutor
from fpsc.llm import access
from fpsc.stui.common import open_db, user_id

MODES = {"🎓 Teacher Mode": "teacher", "📝 Student Mode": "student"}
PLACEHOLDERS = {
    "teacher": "Ask me to explain a topic...",
    "student": "Answer the question, or type 'start' for one...",
}


def _uid() -> int:
    uid = user_id()
    if uid is None:
        st.error("Please sign in first.")
        st.stop()
    return uid


def _conversation_picker(conn, uid: int, mode: str, state_key: str) -> str | None:
    conversations = service.list_conversations(conn, uid, mode=mode)
    by_id = {conversation["id"]: conversation for conversation in conversations}
    options = list(by_id)
    current = st.session_state.get(state_key)
    index = options.index(current) if current in options else 0
    selector, new_col, delete_col = st.columns([4, 1, 1])
    selected = selector.selectbox(
        "Session", options, index=index,
        format_func=lambda key: by_id[key]["title"], key=f"picker-{mode}",
    ) if options else None
    if selected:
        st.session_state[state_key] = selected
    if new_col.button("New session", width="stretch"):
        conversation = service.create_conversation(conn, uid, title="New session", mode=mode)
        st.session_state[state_key] = conversation["id"]
        st.rerun()
    chat_id = st.session_state.get(state_key)
    if delete_col.button("Delete", width="stretch", disabled=not chat_id):
        service.delete_conversation(conn, chat_id, uid)
        st.session_state.pop(state_key, None)
        st.rerun()
    return st.session_state.get(state_key)


def _gaps_section(conn, uid: int) -> None:
    gaps = tutor.list_gaps(conn, uid)
    if not gaps:
        return
    with st.expander(f"Your weak areas ({len(gaps)})", expanded=False):
        for gap in gaps:
            st.markdown(f"- **{gap['topic']}** · missed {gap['misses']} time(s)")


def render() -> None:
    uid = _uid()
    st.title("Learning Modes")
    st.caption(
        "Learn with a teacher or practise with an examiner - both use your uploaded documents."
    )
    mode_label = st.radio("Mode", list(MODES), horizontal=True)
    mode = MODES[mode_label]

    conn = open_db()
    try:
        docs = documents.list_documents(conn, uid)
        if docs:
            labels = {"All my documents": None} | {d["title"]: d["id"] for d in docs}
            choice = st.selectbox("Study material", list(labels), key=f"scope-{mode}")
            scope_document = labels[choice]
        else:
            st.info("Upload study material in **My Documents** first.")
            scope_document = None
        difficulty = (
            st.selectbox("Question difficulty", ["Easy", "Medium", "Hard"], index=1,
                         key="learn-difficulty")
            if mode == "student" else None
        )

        state_key = f"learn-chat-{mode}"
        chat_id = _conversation_picker(conn, uid, mode, state_key)
        _gaps_section(conn, uid)

        history = service.messages(conn, chat_id, uid) if chat_id else []
        if history:
            height = int((config.settings().get("chat") or {}).get("history_height", 620))
            with st.container(height=height):
                for message in history:
                    with st.chat_message(message["role"]):
                        st.markdown(message["content"])

        prompt = st.chat_input(PLACEHOLDERS[mode])
        if prompt:
            try:
                if not chat_id:
                    conversation = service.create_conversation(
                        conn, uid, title=prompt[:60], mode=mode
                    )
                    chat_id = conversation["id"]
                    st.session_state[state_key] = chat_id
                client, source = access.client_for(conn, uid)
                with st.spinner(f"Thinking ({source} API)..."):
                    if mode == "teacher":
                        tutor.teacher_turn(conn, uid, chat_id, prompt, client,
                                           document_id=scope_document)
                    else:
                        tutor.student_turn(conn, uid, chat_id, prompt, client,
                                           document_id=scope_document,
                                           difficulty=difficulty or "Medium")
                conversation = service.get_conversation(conn, chat_id, uid)
                if conversation and conversation["title"] == "New session":
                    service.rename_conversation(conn, chat_id, uid, prompt[:60])
            except Exception as exc:  # noqa: BLE001 - show failures in the UI
                st.error(str(exc))
            else:
                st.rerun()
    finally:
        conn.close()
