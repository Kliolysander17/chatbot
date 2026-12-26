"""Entry point of the Streamlit app."""

import sqlite3
import sys
from pathlib import Path

import streamlit as st

# Make backend/ and frontend/ importable when the app is run from frontend/.
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from backend.config import ConfigError, load_config  # noqa: E402
from backend.database import Database  # noqa: E402
from frontend.auth_page import render_auth_page  # noqa: E402
from frontend.chat import render_chat  # noqa: E402
from frontend.sidebar import render_sidebar  # noqa: E402

st.set_page_config(page_title="Q&A Chatbot", page_icon="💬")
st.html(Path(__file__).with_name("style.css"))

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
st.session_state.setdefault("conversation_id", None)
render_sidebar(db, user)
render_chat(config, db, user)
