"""Chat interface (Streamlit)."""

import sqlite3
import sys
from pathlib import Path

import streamlit as st

# Make backend/ and frontend/ importable when the app is run from frontend/.
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from backend.config import ConfigError, load_config  # noqa: E402
from backend.database import Database  # noqa: E402
from backend.gemini_client import ChatError, stream_reply  # noqa: E402
from frontend.auth_page import render_auth_page  # noqa: E402
from frontend.sidebar import MAX_TITLE_LENGTH, render_sidebar  # noqa: E402

st.set_page_config(page_title="Q&A Chatbot", page_icon="💬")
st.title("Q&A Chatbot")

try:
    config = load_config()
    db = Database(ROOT_DIR / "data" / "chatbot.db")
except ConfigError as error:
    st.error(str(error))
    st.stop()
except (sqlite3.Error, OSError):
    st.error("The database could not be opened. Check the data folder.")
    st.stop()

if "user" not in st.session_state:
    render_auth_page(db)
    st.stop()

user = st.session_state.user
user_id = user["id"]
st.session_state.setdefault("conversation_id", None)
render_sidebar(db, user)

conversation_id = st.session_state.conversation_id
messages = db.get_messages(user_id, conversation_id) if conversation_id is not None else []

if not messages:
    st.write("Type a question below to begin.")

for message in messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

prompt = st.chat_input("Type your question")

if prompt is not None:
    question = prompt.strip()
    if not question:
        st.warning("Your question is empty. Type something first.")
        st.stop()

    with st.chat_message("user"):
        st.markdown(question)

    with st.chat_message("assistant"):
        try:
            history = messages + [{"role": "user", "content": question}]
            answer = st.write_stream(stream_reply(config, history))
        except ChatError as error:
            st.error(str(error))
            st.stop()

    # Saved only after a successful reply, so failed requests leave no empty chats.
    try:
        if conversation_id is None:
            title = " ".join(question.split())[:MAX_TITLE_LENGTH]
            conversation_id = db.create_conversation(user_id, title)
            st.session_state.conversation_id = conversation_id
        db.add_exchange(user_id, conversation_id, question, answer)
    except sqlite3.Error:
        st.error("The reply could not be saved to the database.")
    else:
        st.rerun()  # refresh the sidebar
