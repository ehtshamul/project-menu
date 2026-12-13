"""Chat with your uploaded documents: conversations, RAG answers and sources."""

from __future__ import annotations

import streamlit as st

from fpsc.chat import service
from fpsc.ingest import documents
from fpsc.llm import access
from fpsc.stui.common import open_db, user_id
from fpsc import config

GENERAL_LABEL = "General question (not from documents)"


def _uid() -> int:
    uid = user_id()
    if uid is None:
        st.error("Please sign in first.")
        st.stop()
    return uid


def _scope(docs: list[dict]) -> tuple[dict, str | None, bool]:
    labels: dict[str, str | None] = {"All my documents": None}
    for doc in docs:
        labels[doc["title"]] = doc["id"]
    labels[GENERAL_LABEL] = "__general__"
    choice = st.selectbox("Answer from", list(labels), key="chat-scope")
    value = labels[choice]
    return labels, (value if value != "__general__" else None), value == "__general__"


def _save_feedback(message_id, rating: str, comment: str | None = None) -> None:
    conn = open_db()
    try:
        service.add_feedback(conn, user_id(), "message", message_id, rating, comment)
    finally:
        conn.close()


def _show_message(message: dict, feedback: dict | None, can_regenerate: bool,
                  on_regenerate) -> None:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])
        citations = message.get("citations") or []
        if citations:
            with st.expander(f"Sources ({len(citations)})"):
                for citation in citations:
                    st.markdown(
                        f"- **{citation['title']}**, page {citation['page']}  \n"
                        f"  {citation['snippet'][:180]}..."
                    )
        if message["role"] != "assistant" or not message.get("id"):
            return
        up_col, down_col, regen_col = st.columns([1, 1, 3])
        if up_col.button("👍 Helpful", key=f"up-{message['id']}"):
            _save_feedback(message["id"], "up")
            st.toast("Thanks for the feedback!")
        if down_col.button("👎 Needs work", key=f"down-{message['id']}"):
            st.session_state[f"open-feedback-{message['id']}"] = True
        if can_regenerate and regen_col.button("🔄 Regenerate", key=f"regen-{message['id']}"):
            on_regenerate()
        if feedback:
            st.caption(
                "Your rating: " + ("👍 helpful" if feedback["rating"] == "up" else "👎 needs work")
            )
        if st.session_state.get(f"open-feedback-{message['id']}"):
            comment = st.text_input("What should be improved?",
                                    key=f"comment-{message['id']}")
            if st.button("Send feedback", key=f"send-{message['id']}"):
                _save_feedback(message["id"], "down", comment)
                st.success("Thanks - future answers will adapt to this.")


def render() -> None:
    uid = _uid()
    st.title("Chat with Documents")
    st.caption("Ask about your uploaded material - answers are grounded in your documents "
               "and cite the page they come from.")

    conn = open_db()
    try:
        docs = documents.list_documents(conn, uid)
        conversations = service.list_conversations(conn, uid, mode="chat")

        if not docs:
            st.info("You have no uploaded documents yet. Add some in **My Documents** - "
                    "or use the general mode below.")

        selector_col, new_col, delete_col = st.columns([4, 1, 1])
        by_id = {conversation["id"]: conversation for conversation in conversations}
        options = list(by_id)
        current = st.session_state.get("chat_id")
        index = options.index(current) if current in options else 0
        selected = selector_col.selectbox(
            "Conversation", options, index=index,
            format_func=lambda key: by_id[key]["title"],
            key="conversation-picker",
        ) if options else None
        if selected:
            st.session_state["chat_id"] = selected
        if new_col.button("New chat", width="stretch"):
            st.session_state["chat_id"] = service.create_conversation(conn, uid)["id"]
            st.rerun()
        chat_id = st.session_state.get("chat_id")
        if delete_col.button("Delete chat", width="stretch", disabled=not chat_id):
            service.delete_conversation(conn, chat_id, uid)
            st.session_state.pop("chat_id", None)
            st.rerun()

        if docs:
            _, scope_document, general = _scope(docs)
        else:
            scope_document, general = None, True

        def regenerate() -> None:
            target = st.session_state.get("chat_id")
            if not target:
                return
            try:
                client, source = access.client_for(conn, uid)
                with st.spinner(f"Regenerating ({source} API)..."):
                    service.regenerate(conn, uid, target, client,
                                       document_id=scope_document, general=general)
            except Exception as exc:  # noqa: BLE001 - show failures in the UI
                st.error(str(exc))
            else:
                st.rerun()

        history = service.messages(conn, chat_id, uid) if chat_id else []
        feedback_map = service.feedback_for(
            conn, "message", [str(m["id"]) for m in history if m.get("id")]
        )
        if history:
            height = int((config.settings().get("chat") or {}).get("history_height", 620))
            with st.container(height=height):
                for position, message in enumerate(history):
                    is_last = position == len(history) - 1 and message["role"] == "assistant"
                    _show_message(
                        message, feedback_map.get(str(message.get("id"))), is_last, regenerate
                    )

        prompt = st.chat_input("Ask about your documents...")
        if prompt:
            try:
                if not chat_id:
                    conversation = service.create_conversation(conn, uid, title=prompt[:60])
                    chat_id = conversation["id"]
                    st.session_state["chat_id"] = chat_id
                client, source = access.client_for(conn, uid)
                with st.spinner(f"Thinking ({source} API)..."):
                    service.answer(
                        conn, uid, chat_id, prompt, client,
                        document_id=scope_document, general=general,
                    )
                conversation = service.get_conversation(conn, chat_id, uid)
                if conversation and conversation["title"] == "New chat":
                    service.rename_conversation(conn, chat_id, uid, prompt[:60])
            except Exception as exc:  # noqa: BLE001 - show failures in the UI
                st.error(str(exc))
            else:
                st.rerun()
    finally:
        conn.close()
