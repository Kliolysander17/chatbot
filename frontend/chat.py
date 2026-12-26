"""Chat area: show messages, send a question, and save the reply."""

import sqlite3

import streamlit as st

from backend.config import Config
from backend.database import Database
from backend.gemini_client import ChatError, stream_reply
from frontend.sidebar import MAX_TITLE_LENGTH


def _show_question(key: str | int, text: str) -> None:
    # The container key becomes a CSS class that style.css targets.
    with st.container(key=f"question_{key}"):
        st.markdown(text)


def render_chat(config: Config, db: Database, user: dict) -> None:
    conversation_id = st.session_state.conversation_id
    messages = []
    if conversation_id is not None:
        messages = db.get_messages(user["id"], conversation_id)

    if not messages:
        st.header(f"What would you like to ask, {user['username']}?", anchor=False)
        st.caption("Type a question below. Answers can be wrong, so check important facts.")

    for index, message in enumerate(messages):
        if message["role"] == "user":
            _show_question(index, message["content"])
        else:
            st.markdown(message["content"])

    prompt = st.chat_input("Type your question")
    if prompt is None:
        return

    question = prompt.strip()
    if not question:
        st.warning("Your question is empty. Type something first.")
        return

    _show_question("new", question)
    try:
        history = messages + [{"role": "user", "content": question}]
        with st.spinner("Thinking..."):
            chunks = stream_reply(config, history)
            first = next(chunks)
        answer = st.write_stream(_prepend(first, chunks))
    except ChatError as error:
        st.error(str(error))
        return

    # Saved only after a successful reply, so failed requests leave no empty chats.
    try:
        if conversation_id is None:
            title = " ".join(question.split())[:MAX_TITLE_LENGTH]
            conversation_id = db.create_conversation(user["id"], title)
            st.session_state.conversation_id = conversation_id
        db.add_exchange(user["id"], conversation_id, question, answer)
    except sqlite3.Error:
        st.error("The reply could not be saved to the database.")
    else:
        st.rerun()  # refresh the sidebar


def _prepend(first, rest):
    yield first
    yield from rest
