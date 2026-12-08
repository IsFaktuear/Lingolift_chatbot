"""LingoLift — pure English-only chatbot, Muse-style UI.

One page that opens straight into the thread view. The left sidebar
holds New chat, Search chats, and the chat history (newest first);
the main area is the active thread. No lessons, no vocabulary page,
no XP, no dashboard.

Multi-user accounts: the whole app is gated behind a login screen
(Masuk / Daftar). Every thread belongs to one user, and the sidebar
only ever shows the logged-in user's chats. Accounts live in the
same SQLite database (users table); passwords are stored only as
salted PBKDF2 hashes — see storage.py.
"""

import streamlit as st

from services import TutorService
from storage import get_store
from ui.chat import ChatPage
from ui.styles import configure_page


@st.cache_resource(show_spinner=False)
def _store():
    return get_store()


def _login_user(user: dict) -> None:
    """Store the logged-in user in the session and reset thread state."""
    st.session_state.user = user
    st.session_state.pop("active_thread_id", None)
    st.session_state.search_chats = ""


def _render_auth(store) -> None:
    """Centred login screen with Masuk / Daftar tabs."""
    _, col, _ = st.columns([1, 2, 1])
    with col:
        st.markdown(
            '<div class="auth-brand">🦉 LingoLift</div>'
            '<div class="auth-sub">Practice English with your AI tutor. '
            "Log in or create an account to start chatting.</div>",
            unsafe_allow_html=True,
        )
        tab_login, tab_register = st.tabs(["Masuk", "Daftar"])

        with tab_login:
            with st.form("login-form", clear_on_submit=False):
                username = st.text_input("Username", key="login-username")
                password = st.text_input(
                    "Password", type="password", key="login-password"
                )
                if st.form_submit_button("Masuk", type="primary", use_container_width=True):
                    user = store.verify_user(username, password)
                    if user is None:
                        st.error("Wrong username or password. Please try again.")
                    else:
                        _login_user(user)
                        st.rerun()

        with tab_register:
            with st.form("register-form", clear_on_submit=False):
                username = st.text_input("Username", key="register-username")
                password = st.text_input(
                    "Password", type="password", key="register-password"
                )
                confirm = st.text_input(
                    "Confirm password", type="password", key="register-confirm"
                )
                st.caption("Username: 3-20 characters, letters, numbers, underscore only. Password: at least 6 characters.")
                if st.form_submit_button("Daftar", type="primary", use_container_width=True):
                    if password != confirm:
                        st.error("Passwords do not match.")
                    else:
                        try:
                            user = store.create_user(username, password)
                        except ValueError as exc:
                            st.error(str(exc))
                        else:
                            _login_user(user)
                            st.rerun()


def _active_thread_id(store, user_id, threads):
    """Return a valid active thread id for this user, creating one when needed."""
    active = st.session_state.get("active_thread_id")
    ids = {t["id"] for t in threads}
    if active in ids:
        return active
    if threads:
        st.session_state.active_thread_id = threads[0]["id"]
        return threads[0]["id"]
    new_id = store.create_thread(user_id)
    st.session_state.active_thread_id = new_id
    return new_id


def _render_sidebar(store, user):
    """Muse-style sidebar: user, log out, New chat, Search chats, history."""
    user_id = user["id"]
    with st.sidebar:
        st.markdown(
            '<div class="sidebar-brand">🦉 LingoLift</div>'
            '<div class="sidebar-sub">English tutor</div>',
            unsafe_allow_html=True,
        )
        st.markdown(
            f'<div class="sidebar-user">Signed in as <b>{user["username"]}</b></div>',
            unsafe_allow_html=True,
        )
        if st.button("Log out", use_container_width=True, key="logout"):
            st.session_state.pop("user", None)
            st.session_state.pop("active_thread_id", None)
            st.session_state.search_chats = ""
            st.rerun()

        if st.button(
            "+ New chat", type="primary", use_container_width=True, key="new-chat"
        ):
            threads = store.list_threads(user_id)
            if threads and not store.get_thread_messages(threads[0]["id"], user_id):
                # Reuse the still-empty newest thread instead of piling up blanks.
                st.session_state.active_thread_id = threads[0]["id"]
            else:
                st.session_state.active_thread_id = store.create_thread(user_id)
            st.session_state.search_chats = ""
            st.rerun()

        st.text_input(
            "Search chats",
            key="search_chats",
            placeholder="Search chats...",
            label_visibility="collapsed",
        )
        query = st.session_state.get("search_chats", "")
        threads = store.list_threads(user_id, search=query)

        st.markdown('<div class="sidebar-label">Chats</div>', unsafe_allow_html=True)
        if not threads:
            st.caption("No chats yet. Start a new one above.")
        for thread in threads:
            is_active = thread["id"] == st.session_state.get("active_thread_id")
            label = (
                (":material/push_pin: " if thread.get("is_pinned") else "")
                + ("● " if is_active else "")
                + thread["title"]
            )
            col_open, col_menu = st.columns([5, 1])
            with col_open:
                if st.button(
                    label,
                    key=f"open-{thread['id']}",
                    use_container_width=True,
                ):
                    st.session_state.active_thread_id = thread["id"]
                    st.rerun()
            with col_menu:
                with st.popover("..."):
                    pin_label = (
                        ":material/push_pin: Unpin"
                        if thread.get("is_pinned")
                        else ":material/push_pin: Pin"
                    )
                    if st.button(
                        pin_label,
                        key=f"menu-pin-{thread['id']}",
                        use_container_width=True,
                    ):
                        store.set_pinned(
                            thread["id"], user_id, not thread.get("is_pinned")
                        )
                        st.rerun()
                    if st.button(
                        ":material/edit: Rename",
                        key=f"menu-rename-{thread['id']}",
                        use_container_width=True,
                    ):
                        st.session_state.rename_thread_id = thread["id"]
                        st.rerun()
                    if st.button(
                        ":material/archive: Archive",
                        key=f"menu-archive-{thread['id']}",
                        use_container_width=True,
                    ):
                        store.set_archived(thread["id"], user_id, True)
                        if st.session_state.get("active_thread_id") == thread["id"]:
                            st.session_state.pop("active_thread_id", None)
                        st.rerun()
                    if st.button(
                        ":material/delete: Delete",
                        key=f"menu-delete-{thread['id']}",
                        use_container_width=True,
                    ):
                        st.session_state.delete_thread_id = thread["id"]
                        st.rerun()

        archived = store.list_archived_threads(user_id)
        if archived:
            with st.expander(f"Archived ({len(archived)})"):
                for thread in archived:
                    st.markdown(
                        f'<div class="archived-title">{thread["title"]}</div>',
                        unsafe_allow_html=True,
                    )
                    if st.button(
                        ":material/unarchive: Unarchive",
                        key=f"unarchive-{thread['id']}",
                        use_container_width=True,
                    ):
                        store.set_archived(thread["id"], user_id, False)
                        st.rerun()
                    if st.button(
                        ":material/delete: Delete",
                        key=f"archived-delete-{thread['id']}",
                        use_container_width=True,
                    ):
                        st.session_state.delete_thread_id = thread["id"]
                        st.rerun()

    return threads


@st.dialog("Rename chat")
def _rename_dialog(store, user_id):
    """Rename the thread selected from its "..." menu."""
    thread_id = st.session_state.get("rename_thread_id")
    thread = store.get_thread(thread_id, user_id) if thread_id is not None else None
    if thread is None:
        st.session_state.pop("rename_thread_id", None)
        st.rerun()
        return
    new_title = st.text_input(
        "Chat title",
        value=thread["title"],
        key=f"rename-dialog-{thread_id}",
    )
    save, cancel = st.columns(2)
    if save.button("Save", type="primary", use_container_width=True):
        store.rename_thread(thread_id, user_id, new_title)
        st.session_state.pop("rename_thread_id", None)
        st.rerun()
    if cancel.button("Cancel", use_container_width=True):
        st.session_state.pop("rename_thread_id", None)
        st.rerun()


@st.dialog("Delete this chat?")
def _delete_dialog(store, user_id):
    """Confirm deletion of the thread selected from its "..." menu."""
    thread_id = st.session_state.get("delete_thread_id")
    thread = store.get_thread(thread_id, user_id) if thread_id is not None else None
    if thread is None:
        st.session_state.pop("delete_thread_id", None)
        st.rerun()
        return
    st.write(f'"{thread["title"]}" and all its messages will be permanently deleted.')
    yes, no = st.columns(2)
    if yes.button("Yes, delete", type="primary", use_container_width=True):
        store.delete_thread(thread_id, user_id)
        if st.session_state.get("active_thread_id") == thread_id:
            st.session_state.pop("active_thread_id", None)
        st.session_state.pop("delete_thread_id", None)
        st.rerun()
    if no.button("Cancel", use_container_width=True):
        st.session_state.pop("delete_thread_id", None)
        st.rerun()


def main() -> None:
    configure_page()
    store = _store()

    user = st.session_state.get("user")
    if user is None:
        _render_auth(store)
        return

    tutor = TutorService()
    chat = ChatPage(tutor, store)

    if st.session_state.get("rename_thread_id") is not None:
        _rename_dialog(store, user["id"])
    if st.session_state.get("delete_thread_id") is not None:
        _delete_dialog(store, user["id"])

    threads = _render_sidebar(store, user)
    thread_id = _active_thread_id(store, user["id"], threads)
    active = next(
        (t for t in store.list_threads(user["id"]) if t["id"] == thread_id), None
    )
    title = active["title"] if active else "New chat"

    _head, action = st.columns([6, 1])
    with action:
        if st.button("Clear chat", key="clear-chat", use_container_width=True):
            chat._clear_chat_dialog(thread_id, user["id"])

    chat.render(thread_id, title, user["id"])


if __name__ == "__main__":
    main()
