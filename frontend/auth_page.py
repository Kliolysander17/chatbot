"""Log in and sign up forms."""

import sqlite3

import streamlit as st

from backend.auth import AuthError, log_in, register
from backend.database import Database


def render_auth_page(db: Database) -> None:
    st.title("Q&A Chatbot", anchor=False)
    st.write("Ask questions, get answers, and keep every chat for later.")
    login_tab, signup_tab = st.tabs(["Log in", "Sign up"])
    with login_tab:
        _render_form(db, "login", "Log in", log_in)
    with signup_tab:
        _render_form(db, "signup", "Create account", register)


def _render_form(db: Database, key: str, button_label: str, action) -> None:
    with st.form(key):
        username = st.text_input("Username", key=f"{key}_username")
        password = st.text_input("Password", type="password", key=f"{key}_password")
        submitted = st.form_submit_button(button_label, type="primary", width="stretch")

    if submitted:
        try:
            user = action(db, username, password)
        except AuthError as error:
            st.error(str(error))
        except sqlite3.Error:
            st.error("The database is unavailable. Try again.")
        else:
            st.session_state.clear()
            st.session_state.user = user
            st.rerun()
