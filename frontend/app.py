"""Chat interface (Streamlit)."""

import sys
from pathlib import Path

import streamlit as st

# Make backend/ importable when the app is run from frontend/.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.config import ConfigError, load_config  # noqa: E402
from backend.gemini_client import ChatError, stream_reply  # noqa: E402

st.set_page_config(page_title="Q&A Chatbot", page_icon="💬")
st.title("Q&A Chatbot")

try:
    config = load_config()
except ConfigError as error:
    st.error(str(error))
    st.stop()

if "messages" not in st.session_state:
    st.session_state.messages = []

with st.sidebar:
    if st.button("Start new chat", width="stretch"):
        st.session_state.messages = []
        st.rerun()

if not st.session_state.messages:
    st.write("Type a question below to begin.")

for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

prompt = st.chat_input("Type your question")

if prompt is not None:
    if not prompt.strip():
        st.warning("Your question is empty. Type something first.")
        st.stop()

    question = {"role": "user", "content": prompt.strip()}
    with st.chat_message("user"):
        st.markdown(question["content"])

    with st.chat_message("assistant"):
        try:
            history = st.session_state.messages + [question]
            answer = st.write_stream(stream_reply(config, history))
        except ChatError as error:
            st.error(str(error))
        else:
            # Saved only on success, so questions and answers stay paired.
            st.session_state.messages += [question, {"role": "assistant", "content": answer}]
