"""Sidebar: account, and create, open, rename, and delete conversations."""

import streamlit as st

from backend.database import Database

MAX_TITLE_LENGTH = 60


def _open(conversation_id: int | None) -> None:
    st.session_state.conversation_id = conversation_id


def _log_out() -> None:
    st.session_state.clear()  # removes the user and the open chat


def render_sidebar(db: Database, user: dict) -> None:
    user_id = user["id"]
    current_id = st.session_state.conversation_id

    with st.sidebar:
        st.write(f"Signed in as **{user['username']}**")
        st.button("Log out", width="stretch", on_click=_log_out)
        st.divider()
        st.button("New chat", width="stretch", on_click=_open, args=(None,))

        for conversation in db.list_conversations(user_id):
            st.button(
                conversation["title"],
                key=f"open_{conversation['id']}",
                width="stretch",
                type="secondary" if conversation["id"] != current_id else "primary",
                on_click=_open,
                args=(conversation["id"],),
            )

        if current_id is not None:
            with st.expander("Chat options"):
                _render_actions(db, user_id, current_id)


def _render_actions(db: Database, user_id: int, conversation_id: int) -> None:
    with st.form(f"rename_{conversation_id}", clear_on_submit=True, border=False):
        title = st.text_input("New name", max_chars=MAX_TITLE_LENGTH)
        if st.form_submit_button("Rename chat", width="stretch"):
            if title.strip():
                db.rename_conversation(user_id, conversation_id, title.strip())
                st.rerun()
            st.error("The name is empty. Type a name first.")

    with st.popover("Delete chat", width="stretch"):
        st.write("This permanently deletes the chat.")
        if st.button("Yes, delete it", key=f"delete_{conversation_id}"):
            db.delete_conversation(user_id, conversation_id)
            _open(None)
            st.rerun()
