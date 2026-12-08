from html import escape

import streamlit as st

from services import TutorError, TutorService
from storage import Store

AVATARS = {"assistant": "🦉", "user": "🙂"}

GREETING = "Hi! I'm your English tutor. What would you like to practice today?"


def markdown_code(text: str) -> str:
    """Escape text and turn `backticks` into <code> for the HTML notice."""
    parts = escape(text).split("`")
    return "".join(f"<code>{p}</code>" if i % 2 else p for i, p in enumerate(parts))


class ChatPage:
    """The main thread view: messages of one thread + input at the bottom.

    The sidebar (app.py) owns thread selection; this page only renders
    the active thread. Messages are read from SQLite on every render,
    so switching threads always shows the stored conversation. Every
    store call is scoped to the logged-in user via `user_id`.
    """

    def __init__(self, tutor: TutorService, store: Store) -> None:
        self.tutor = tutor
        self.store = store

    def render(self, thread_id: int, title: str, user_id: int) -> None:
        st.markdown(
            f'<div class="thread-title">{escape(title)}</div>',
            unsafe_allow_html=True,
        )

        problem = self.tutor.setup_problem()
        if problem:
            st.markdown(
                '<div class="notice"><b>Demo mode — AI is not connected.</b><br>'
                + markdown_code(problem)
                + "<br>After fixing it, stop the app (Ctrl+C) and run "
                "<code>streamlit run app.py</code> again.</div>",
                unsafe_allow_html=True,
            )

        messages = self.store.get_thread_messages(thread_id, user_id)
        if not messages:
            messages = [{"role": "assistant", "content": GREETING}]
        for message in messages:
            with st.chat_message(message["role"], avatar=AVATARS.get(message["role"])):
                st.markdown(message["content"])

        prompt = st.chat_input("Message LingoLift in English...")
        if prompt:
            self._send_message(thread_id, messages, prompt, user_id)

    @st.dialog("Clear this chat?")
    def _clear_chat_dialog(self, thread_id: int, user_id: int) -> None:
        st.write("All messages in this thread will be deleted.")
        yes, no = st.columns(2)
        if yes.button("Yes, clear", type="primary", use_container_width=True):
            self.store.clear_thread(thread_id, user_id)
            st.rerun()
        if no.button("Cancel", use_container_width=True):
            st.rerun()

    def _send_message(
        self, thread_id: int, messages: list[dict[str, str]], prompt: str, user_id: int
    ) -> None:
        with st.chat_message("user", avatar=AVATARS["user"]):
            st.markdown(prompt)

        if not self.tutor.is_live:
            # Demo: show a canned reply, but save nothing.
            with st.chat_message("assistant", avatar=AVATARS["assistant"]):
                st.markdown(self.tutor.DEMO_MESSAGE)
            return

        history = [*messages, {"role": "user", "content": prompt}]
        with st.chat_message("assistant", avatar=AVATARS["assistant"]):
            try:
                answer = st.write_stream(self.tutor.reply_stream(history))
            except TutorError as exc:
                st.error(
                    "I couldn't reach the AI service. Check your API key, base URL "
                    "and model in `.env`."
                )
                st.caption(str(exc))
                return  # nothing saved

        if not isinstance(answer, str) or not answer.strip():
            st.warning("The AI returned an empty reply. Try again.")
            return

        self.store.add_message(thread_id, user_id, "user", prompt)
        self.store.add_message(thread_id, user_id, "assistant", answer)
        st.rerun()
