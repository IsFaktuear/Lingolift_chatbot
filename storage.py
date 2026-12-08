"""Local persistence for LingoLift (pure-chatbot version).

Stores user accounts, chat threads and their messages in a small
SQLite database (stdlib only, no new dependencies). The database
lives under <repo>/data/ so it never gets committed.

Schema:
  users(id, username UNIQUE, password_hash, salt, created_at)
  threads(id, user_id, title, is_pinned, is_archived, created_at, updated_at)
  messages(id, thread_id, role, content, created_at)

Passwords are never stored in plaintext: each password is hashed
with PBKDF2-HMAC-SHA256 (200,000 iterations) and a per-user random
salt, and verified with hmac.compare_digest.

Thread titles come from the first user message, truncated to
40 characters. Migration: a database from the old lesson/XP version
has its messages moved into a single "General" thread, and the old
xp_events / lessons_done / lesson_scores / vocabulary tables are
dropped. Threads created before user accounts existed have
user_id NULL: they are intentionally left hidden from every user
(never deleted, never silently assigned to the first registrant).
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

DB_PATH = Path(__file__).resolve().parent / "data" / "lingolift.db"

TITLE_MAX_LEN = 40
DEFAULT_TITLE = "New chat"
LEGACY_TITLE = "General"

# Password hashing: PBKDF2-HMAC-SHA256, 200k iterations, per-user salt.
PBKDF2_ITERATIONS = 200_000
USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,20}$")
MIN_PASSWORD_LEN = 6


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def thread_title_for(text: str) -> str:
    """Title for a thread: first user message, one line, truncated."""
    title = " ".join((text or "").strip().split())
    if not title:
        return DEFAULT_TITLE
    if len(title) > TITLE_MAX_LEN:
        return title[:TITLE_MAX_LEN].rstrip() + "…"
    return title


def matches_query(title: str, snippet: str, query: str) -> bool:
    """Case-insensitive substring match used by the sidebar search.

    Kept as a pure function so the search logic can be unit-tested
    without a database.
    """
    q = (query or "").strip().lower()
    if not q:
        return True
    return q in (title or "").lower() or q in (snippet or "").lower()


def _hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), PBKDF2_ITERATIONS
    ).hex()


def _normalize_username(username: str) -> str:
    """Usernames are stored lowercased, so uniqueness is case-insensitive."""
    return (username or "").strip().lower()


class Store:
    """Thin SQLite wrapper. Opens a short-lived connection per operation so
    it stays safe across Streamlit reruns."""

    def __init__(self, path: Path | str = DB_PATH) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Migration first: on a legacy DB the old messages table already
        # exists without thread_id, so _init_schema's CREATE TABLE IF NOT
        # EXISTS would leave it untouched and the index would fail.
        self._migrate_legacy_messages()
        self._init_schema()
        self._migrate_threads_user_id()
        self._migrate_threads_pinned()
        self._migrate_threads_archived()
        self._drop_legacy_tables()

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path)
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._db() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    salt TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS threads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER REFERENCES users(id),
                    title TEXT NOT NULL,
                    is_pinned INTEGER NOT NULL DEFAULT 0,
                    is_archived INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    thread_id INTEGER NOT NULL REFERENCES threads(id),
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_messages_thread
                    ON messages(thread_id, id);
                CREATE INDEX IF NOT EXISTS idx_threads_user
                    ON threads(user_id, updated_at DESC, id DESC);
                """
            )

    def _migrate_threads_user_id(self) -> None:
        """Add threads.user_id to databases created before accounts existed.

        Existing threads keep user_id NULL and therefore stay hidden from
        every user (see the module docstring): they are never deleted and
        never assigned to anyone automatically.
        """
        with self._db() as conn:
            cols = [row[1] for row in conn.execute("PRAGMA table_info(threads)")]
            if "user_id" not in cols:
                conn.execute("ALTER TABLE threads ADD COLUMN user_id INTEGER")

    def _migrate_threads_pinned(self) -> None:
        """Add threads.is_pinned to databases created before pinning
        existed. Existing threads default to 0 (not pinned)."""
        with self._db() as conn:
            cols = [row[1] for row in conn.execute("PRAGMA table_info(threads)")]
            if "is_pinned" not in cols:
                conn.execute(
                    "ALTER TABLE threads ADD COLUMN is_pinned INTEGER NOT NULL DEFAULT 0"
                )

    def _migrate_threads_archived(self) -> None:
        """Add threads.is_archived to databases created before archiving
        existed. Existing threads default to 0 (not archived)."""
        with self._db() as conn:
            cols = [row[1] for row in conn.execute("PRAGMA table_info(threads)")]
            if "is_archived" not in cols:
                conn.execute(
                    "ALTER TABLE threads ADD COLUMN is_archived INTEGER NOT NULL DEFAULT 0"
                )

    def _migrate_legacy_messages(self) -> None:
        """Move pre-thread messages (old schema, no thread_id column)
        into a single "General" thread. No-op on a fresh or migrated DB."""
        with self._db() as conn:
            exists = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master "
                "WHERE type = 'table' AND name = 'messages'"
            ).fetchone()[0]
            if not exists:
                return  # fresh DB: _init_schema creates the new table
            cols = [row[1] for row in conn.execute("PRAGMA table_info(messages)")]
            if "thread_id" in cols:
                return
            # Legacy table exists without thread_id: rebuild it with one.
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS threads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            cur = conn.execute(
                "INSERT INTO threads (title, created_at, updated_at) VALUES (?, ?, ?)",
                (LEGACY_TITLE, _now(), _now()),
            )
            thread_id = cur.lastrowid
            conn.execute(
                """
                CREATE TABLE messages_new (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    thread_id INTEGER NOT NULL REFERENCES threads(id),
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "INSERT INTO messages_new (id, thread_id, role, content, created_at) "
                "SELECT id, ?, role, content, created_at FROM messages",
                (thread_id,),
            )
            conn.execute("DROP TABLE messages")
            conn.execute("ALTER TABLE messages_new RENAME TO messages")

    def _drop_legacy_tables(self) -> None:
        with self._db() as conn:
            for table in ("xp_events", "lessons_done", "lesson_scores", "vocabulary"):
                conn.execute(f"DROP TABLE IF EXISTS {table}")

    # -- users -----------------------------------------------------------
    def create_user(self, username: str, password: str) -> dict:
        """Register a new user. Returns {"id": ..., "username": ...}.

        Raises ValueError on an invalid username, a too-short password,
        or a username that is already taken (case-insensitive).
        """
        username = _normalize_username(username)
        if not USERNAME_RE.match(username):
            raise ValueError(
                "Username must be 3-20 characters: letters, numbers, underscore only."
            )
        if len(password or "") < MIN_PASSWORD_LEN:
            raise ValueError(
                f"Password must be at least {MIN_PASSWORD_LEN} characters."
            )
        salt = secrets.token_hex(16)
        password_hash = _hash_password(password, salt)
        try:
            with self._db() as conn:
                cur = conn.execute(
                    "INSERT INTO users (username, password_hash, salt, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    (username, password_hash, salt, _now()),
                )
                return {"id": int(cur.lastrowid), "username": username}
        except sqlite3.IntegrityError:
            raise ValueError("Username already taken.") from None

    def verify_user(self, username: str, password: str) -> dict | None:
        """Return {"id": ..., "username": ...} when the credentials match,
        otherwise None. Comparison is constant-time; unknown usernames
        and wrong passwords are indistinguishable to the caller."""
        username = _normalize_username(username)
        with self._db() as conn:
            row = conn.execute(
                "SELECT id, username, password_hash, salt FROM users "
                "WHERE username = ?",
                (username,),
            ).fetchone()
        if row is None:
            return None
        user_id, stored_username, stored_hash, salt = row
        candidate = _hash_password(password or "", salt)
        if not hmac.compare_digest(candidate, stored_hash):
            return None
        return {"id": int(user_id), "username": stored_username}

    def get_user_by_id(self, user_id: int) -> dict | None:
        with self._db() as conn:
            row = conn.execute(
                "SELECT id, username FROM users WHERE id = ?", (user_id,)
            ).fetchone()
        if row is None:
            return None
        return {"id": int(row[0]), "username": row[1]}

    # -- threads ---------------------------------------------------------
    def _thread_owner(self, conn, thread_id: int) -> int | None:
        """Owner user_id of a thread, or None when it does not exist
        (or was created before accounts existed)."""
        row = conn.execute(
            "SELECT user_id FROM threads WHERE id = ?", (thread_id,)
        ).fetchone()
        return None if row is None else row[0]

    def _require_thread_owner(self, conn, thread_id: int, user_id: int) -> None:
        """Raise ValueError unless the thread exists and belongs to user_id.

        Threads with a NULL owner are owned by nobody, so no user can
        open, rename, delete, clear, or post to them.
        """
        owner = self._thread_owner(conn, thread_id)
        if owner is None or int(owner) != int(user_id):
            raise ValueError("Thread not found.")

    def create_thread(self, user_id: int, title: str = DEFAULT_TITLE) -> int:
        with self._db() as conn:
            cur = conn.execute(
                "INSERT INTO threads (user_id, title, created_at, updated_at) "
                "VALUES (?, ?, ?, ?)",
                (user_id, title, _now(), _now()),
            )
            return int(cur.lastrowid)

    def get_or_create_first_thread(self, user_id: int) -> int:
        """Return the newest thread id of this user, creating one when
        the user has no threads yet."""
        threads = self.list_threads(user_id)
        if threads:
            return threads[0]["id"]
        return self.create_thread(user_id)

    def get_thread(self, thread_id: int, user_id: int) -> dict | None:
        """One thread owned by user_id, archived or not, or None."""
        with self._db() as conn:
            row = conn.execute(
                "SELECT id, title, is_pinned, is_archived, created_at, updated_at "
                "FROM threads WHERE id = ? AND user_id = ?",
                (thread_id, user_id),
            ).fetchone()
        if row is None:
            return None
        tid, title, pinned, archived, c, u = row
        return {
            "id": tid, "title": title, "is_pinned": bool(pinned),
            "is_archived": bool(archived), "created_at": c, "updated_at": u,
        }

    def list_threads(self, user_id: int, search: str | None = None) -> list[dict]:
        """This user's non-archived threads only: pinned first, then
        newest first. Archived threads never appear here, and never
        match a search. With `search`, keep only threads whose title
        or any message contains the query (case-insensitive)."""
        q = (search or "").strip()
        with self._db() as conn:
            if q:
                like = f"%{q}%"
                rows = conn.execute(
                    """
                    SELECT DISTINCT t.id, t.title, t.is_pinned, t.is_archived, t.created_at, t.updated_at
                    FROM threads t
                    LEFT JOIN messages m ON m.thread_id = t.id
                    WHERE t.user_id = ? AND t.is_archived = 0 AND (t.title LIKE ? OR m.content LIKE ?)
                    ORDER BY t.is_pinned DESC, t.updated_at DESC, t.id DESC
                    """,
                    (user_id, like, like),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, title, is_pinned, is_archived, created_at, updated_at FROM threads "
                    "WHERE user_id = ? AND is_archived = 0 "
                    "ORDER BY is_pinned DESC, updated_at DESC, id DESC",
                    (user_id,),
                ).fetchall()
        return [
            {"id": tid, "title": title, "is_pinned": bool(pinned),
             "is_archived": bool(archived), "created_at": c, "updated_at": u}
            for tid, title, pinned, archived, c, u in rows
        ]

    def list_archived_threads(self, user_id: int) -> list[dict]:
        """This user's archived threads only, newest first."""
        with self._db() as conn:
            rows = conn.execute(
                "SELECT id, title, is_pinned, is_archived, created_at, updated_at "
                "FROM threads WHERE user_id = ? AND is_archived = 1 "
                "ORDER BY updated_at DESC, id DESC",
                (user_id,),
            ).fetchall()
        return [
            {"id": tid, "title": title, "is_pinned": bool(pinned),
             "is_archived": bool(archived), "created_at": c, "updated_at": u}
            for tid, title, pinned, archived, c, u in rows
        ]

    def set_archived(self, thread_id: int, user_id: int, archived: bool) -> None:
        """Archive or unarchive a thread owned by user_id. A pinned
        archived thread stays archived (pin only affects ordering
        among the non-archived list)."""
        with self._db() as conn:
            self._require_thread_owner(conn, thread_id, user_id)
            conn.execute(
                "UPDATE threads SET is_archived = ?, updated_at = ? WHERE id = ?",
                (1 if archived else 0, _now(), thread_id),
            )

    def set_pinned(self, thread_id: int, user_id: int, pinned: bool) -> None:
        """Pin or unpin a thread owned by user_id."""
        with self._db() as conn:
            self._require_thread_owner(conn, thread_id, user_id)
            conn.execute(
                "UPDATE threads SET is_pinned = ?, updated_at = ? WHERE id = ?",
                (1 if pinned else 0, _now(), thread_id),
            )

    def rename_thread(self, thread_id: int, user_id: int, title: str) -> None:
        title = " ".join(title.strip().split()) or DEFAULT_TITLE
        with self._db() as conn:
            self._require_thread_owner(conn, thread_id, user_id)
            conn.execute(
                "UPDATE threads SET title = ?, updated_at = ? WHERE id = ?",
                (title, _now(), thread_id),
            )

    def delete_thread(self, thread_id: int, user_id: int) -> None:
        with self._db() as conn:
            self._require_thread_owner(conn, thread_id, user_id)
            conn.execute("DELETE FROM messages WHERE thread_id = ?", (thread_id,))
            conn.execute("DELETE FROM threads WHERE id = ?", (thread_id,))

    # -- messages --------------------------------------------------------
    def add_message(
        self, thread_id: int, user_id: int, role: str, content: str
    ) -> None:
        """Append a message to a thread owned by user_id (ownership is
        enforced here); a first user message also names the thread, and
        any message bumps the thread so it sorts newest-first."""
        with self._db() as conn:
            self._require_thread_owner(conn, thread_id, user_id)
            conn.execute(
                "INSERT INTO messages (thread_id, role, content, created_at) "
                "VALUES (?, ?, ?, ?)",
                (thread_id, role, content, _now()),
            )
            if role == "user":
                row = conn.execute(
                    "SELECT title FROM threads WHERE id = ?", (thread_id,)
                ).fetchone()
                if row and row[0] == DEFAULT_TITLE:
                    conn.execute(
                        "UPDATE threads SET title = ? WHERE id = ?",
                        (thread_title_for(content), thread_id),
                    )
            conn.execute(
                "UPDATE threads SET updated_at = ? WHERE id = ?",
                (_now(), thread_id),
            )

    def get_thread_messages(self, thread_id: int, user_id: int) -> list[dict[str, str]]:
        with self._db() as conn:
            self._require_thread_owner(conn, thread_id, user_id)
            rows = conn.execute(
                "SELECT role, content FROM messages "
                "WHERE thread_id = ? ORDER BY id ASC",
                (thread_id,),
            ).fetchall()
        return [{"role": role, "content": content} for role, content in rows]

    def clear_thread(self, thread_id: int, user_id: int) -> None:
        """Delete all messages in a thread owned by user_id and reset
        its title."""
        with self._db() as conn:
            self._require_thread_owner(conn, thread_id, user_id)
            conn.execute("DELETE FROM messages WHERE thread_id = ?", (thread_id,))
            conn.execute(
                "UPDATE threads SET title = ?, updated_at = ? WHERE id = ?",
                (DEFAULT_TITLE, _now(), thread_id),
            )


def get_store(path: Path | str = DB_PATH) -> Store:
    return Store(path)
