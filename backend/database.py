"""SQLite storage. Every query uses ? parameters to prevent SQL injection."""

import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    instructions TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS attachments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    data BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS project_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    data BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS email_codes (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    purpose TEXT NOT NULL,
    email TEXT NOT NULL,
    code_hash TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    tries INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, purpose)
);
"""

# Columns added after the first version: table -> {column: type}
NEW_COLUMNS = {
    "users": {
        "email_verified": "INTEGER NOT NULL DEFAULT 0",
        "settings": "TEXT",
        "avatar": "BLOB",
        "avatar_mime": "TEXT",
        "totp_secret": "TEXT",
        "totp_enabled": "INTEGER NOT NULL DEFAULT 0",
        "totp_last_step": "INTEGER NOT NULL DEFAULT 0",
        "recovery_codes": "TEXT",
    },
    "sessions": {
        "user_agent": "TEXT NOT NULL DEFAULT ''",
        "created_at": "INTEGER NOT NULL DEFAULT 0",
        "last_seen": "INTEGER NOT NULL DEFAULT 0",
    },
    "conversations": {"updated_at": "INTEGER NOT NULL DEFAULT 0"},
}


class Database:
    """All conversation methods require user_id, so users only reach their own data."""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA)
            self._upgrade(conn)
            for table, columns in NEW_COLUMNS.items():
                existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
                for column, kind in columns.items():
                    if column not in existing:  # names come from the constant above
                        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
            # Chats from before this column count as used today.
            conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE updated_at = 0", (int(time.time()),)
            )

    def _upgrade(self, conn: sqlite3.Connection) -> None:
        """Add columns that databases from earlier versions do not have."""
        columns = [row["name"] for row in conn.execute("PRAGMA table_info(users)")]
        if columns and "email" not in columns:
            conn.execute("ALTER TABLE users ADD COLUMN email TEXT")
        if columns:
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_email ON users (email)")
            if "google_sub" not in columns:
                conn.execute("ALTER TABLE users ADD COLUMN google_sub TEXT")
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_google ON users (google_sub)")
        columns = [row["name"] for row in conn.execute("PRAGMA table_info(conversations)")]
        if "project_id" not in columns:
            conn.execute(
                "ALTER TABLE conversations ADD COLUMN "
                "project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL"
            )
        columns = [row["name"] for row in conn.execute("PRAGMA table_info(messages)")]
        if columns and "feedback" not in columns:
            conn.execute("ALTER TABLE messages ADD COLUMN feedback INTEGER")
        if columns and "sources" not in columns:
            conn.execute("ALTER TABLE messages ADD COLUMN sources TEXT")  # JSON list
            conn.execute("ALTER TABLE messages ADD COLUMN suggestions TEXT")  # HTML from Google
        if columns and "feedback_note" not in columns:
            conn.execute("ALTER TABLE messages ADD COLUMN feedback_note TEXT")

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Open a connection, commit on success, and always close it."""
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def create_user(
        self, username: str, password_hash: str, email: str | None = None
    ) -> int | None:
        """Return the new user's id, or None if the username or email is taken."""
        try:
            with self._connect() as conn:
                cursor = conn.execute(
                    "INSERT INTO users (username, password_hash, email) VALUES (?, ?, ?)",
                    (username, password_hash, email),
                )
                return cursor.lastrowid
        except sqlite3.IntegrityError:
            return None

    def get_user(self, username: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, username, password_hash FROM users WHERE username = ?",
                (username,),
            ).fetchone()
            return dict(row) if row else None

    def get_user_by_google(self, sub: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, username FROM users WHERE google_sub = ?", (sub,)
            ).fetchone()
            return dict(row) if row else None

    def link_google(self, user_id: int, sub: str, email: str) -> bool:
        """Connect a Google account. It also fills in a missing, unused email."""
        try:
            with self._connect() as conn:
                cursor = conn.execute(
                    "UPDATE users SET google_sub = ? WHERE id = ? AND google_sub IS NULL",
                    (sub, user_id),
                )
                conn.execute(
                    "UPDATE OR IGNORE users SET email = ? WHERE id = ? AND email IS NULL",
                    (email, user_id),
                )
                return cursor.rowcount == 1
        except sqlite3.IntegrityError:
            return False

    def has_google(self, user_id: int) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM users WHERE id = ? AND google_sub IS NOT NULL", (user_id,)
            ).fetchone()
            return row is not None

    def get_password_hash(self, user_id: int) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT password_hash FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            return row["password_hash"] if row else None

    def set_password_hash(self, user_id: int, password_hash: str) -> None:
        """Save a new password and log out every session of this user."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, user_id)
            )
            conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))

    def delete_user(self, user_id: int) -> None:
        """Delete the account. Foreign keys remove its chats, projects, and sessions."""
        with self._connect() as conn:
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))

    def add_session(
        self, token_hash: str, user_id: int, expires_at: int, user_agent: str = ""
    ) -> None:
        now = int(time.time())
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO sessions (token_hash, user_id, expires_at, user_agent, created_at, "
                "last_seen) VALUES (?, ?, ?, ?, ?, ?)",
                (token_hash, user_id, expires_at, user_agent, now, now),
            )

    def get_session_user(self, token_hash: str, now: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT u.id, u.username FROM sessions AS s "
                "JOIN users AS u ON u.id = s.user_id "
                "WHERE s.token_hash = ? AND s.expires_at > ?",
                (token_hash, now),
            ).fetchone()
            if row:
                conn.execute(
                    "UPDATE sessions SET last_seen = ? WHERE token_hash = ? AND last_seen < ?",
                    (now, token_hash, now - 60),
                )
            return dict(row) if row else None

    def delete_session(self, token_hash: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))

    def owns_conversation(self, user_id: int, conversation_id: int) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM conversations WHERE id = ? AND user_id = ?",
                (conversation_id, user_id),
            ).fetchone()
            return row is not None

    def create_conversation(self, user_id: int, title: str, project_id: int | None = None) -> int:
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO conversations (user_id, title, updated_at) VALUES (?, ?, ?)",
                (user_id, title, int(time.time())),
            )
        if project_id is not None:
            self.move_conversation(user_id, cursor.lastrowid, project_id)
        return cursor.lastrowid

    def list_conversations(self, user_id: int) -> list[dict]:
        """Return the user's conversations, newest first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, title, project_id FROM conversations WHERE user_id = ? "
                "ORDER BY id DESC",
                (user_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def get_conversation(self, user_id: int, conversation_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, title, project_id FROM conversations WHERE id = ? AND user_id = ?",
                (conversation_id, user_id),
            ).fetchone()
            return dict(row) if row else None

    def move_conversation(self, user_id: int, conversation_id: int, project_id: int | None) -> bool:
        """Put a chat in a project, or take it out with None. Both must be the user's."""
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE conversations SET project_id = ? WHERE id = ? AND user_id = ? "
                "AND (? IS NULL OR EXISTS "
                "(SELECT 1 FROM projects WHERE id = ? AND user_id = ?))",
                (project_id, conversation_id, user_id, project_id, project_id, user_id),
            )
            return cursor.rowcount == 1

    def create_project(self, user_id: int, name: str, instructions: str) -> int:
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO projects (user_id, name, instructions) VALUES (?, ?, ?)",
                (user_id, name, instructions),
            )
            return cursor.lastrowid

    def list_projects(self, user_id: int) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, name, instructions FROM projects WHERE user_id = ? ORDER BY id DESC",
                (user_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def get_project(self, user_id: int, project_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, name, instructions FROM projects WHERE id = ? AND user_id = ?",
                (project_id, user_id),
            ).fetchone()
            return dict(row) if row else None

    def update_project(self, user_id: int, project_id: int, name: str, instructions: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE projects SET name = ?, instructions = ? WHERE id = ? AND user_id = ?",
                (name, instructions, project_id, user_id),
            )
            return cursor.rowcount == 1

    def delete_project(self, user_id: int, project_id: int) -> bool:
        """Delete a project. Its chats are kept and leave the project."""
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM projects WHERE id = ? AND user_id = ?", (project_id, user_id)
            )
            return cursor.rowcount == 1

    def rename_conversation(self, user_id: int, conversation_id: int, title: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE conversations SET title = ? WHERE id = ? AND user_id = ?",
                (title, conversation_id, user_id),
            )
            return cursor.rowcount == 1

    def delete_conversation(self, user_id: int, conversation_id: int) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM conversations WHERE id = ? AND user_id = ?",
                (conversation_id, user_id),
            )
            return cursor.rowcount == 1

    def add_exchange(
        self,
        user_id: int,
        conversation_id: int,
        question: str,
        answer: str,
        files: list[dict] | None = None,
        web: dict | None = None,
        replace_from: int | None = None,
    ) -> int | None:
        """Save a question and answer together. Return the answer's id, or None if not allowed."""
        with self._connect() as conn:
            owned = conn.execute(
                "SELECT 1 FROM conversations WHERE id = ? AND user_id = ?",
                (conversation_id, user_id),
            ).fetchone()
            if owned is None:
                return None
            if replace_from is not None:  # an edited or regenerated question
                conn.execute(
                    "DELETE FROM messages WHERE conversation_id = ? AND id >= ?",
                    (conversation_id, replace_from),
                )
            insert = "INSERT INTO messages (conversation_id, role, content) VALUES (?, ?, ?)"
            question_id = conn.execute(insert, (conversation_id, "user", question)).lastrowid
            conn.executemany(
                "INSERT INTO attachments (message_id, name, mime_type, data) VALUES (?, ?, ?, ?)",
                [(question_id, f["name"], f["mime_type"], f["data"]) for f in files or []],
            )
            answer_id = conn.execute(insert, (conversation_id, "assistant", answer)).lastrowid
            conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?",
                (int(time.time()), conversation_id),
            )
            if web:
                conn.execute(
                    "UPDATE messages SET sources = ?, suggestions = ? WHERE id = ?",
                    (json.dumps(web["sources"]), web["suggestions"], answer_id),
                )
            return answer_id

    def set_feedback(
        self, user_id: int, message_id: int, value: int | None, note: str = ""
    ) -> bool:
        """Rate an answer: 1 good, -1 bad, None to clear."""
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE messages SET feedback = ?, feedback_note = ? WHERE id = ? AND role = 'assistant' "
                "AND conversation_id IN (SELECT id FROM conversations WHERE user_id = ?)",
                (value, note, message_id, user_id),
            )
            return cursor.rowcount == 1

    def get_messages(
        self, user_id: int, conversation_id: int, with_data: bool = False
    ) -> list[dict]:
        """Return the messages with their files. File contents only if with_data is True."""
        with self._connect() as conn:
            messages = [
                dict(row) | {"files": [], "sources": json.loads(row["sources"] or "[]")}
                for row in conn.execute(
                    "SELECT m.id, m.role, m.content, m.feedback, m.sources, "
                    "COALESCE(m.suggestions, '') != '' AS has_suggestions FROM messages AS m "
                    "JOIN conversations AS c ON c.id = m.conversation_id "
                    "WHERE c.id = ? AND c.user_id = ? ORDER BY m.id",
                    (conversation_id, user_id),
                )
            ]
            by_id = {message["id"]: message for message in messages}
            columns = "a.id, a.message_id, a.name, a.mime_type" + (", a.data" if with_data else "")
            rows = conn.execute(
                f"SELECT {columns} FROM attachments AS a "  # columns are fixed text above
                "JOIN messages AS m ON m.id = a.message_id "
                "JOIN conversations AS c ON c.id = m.conversation_id "
                "WHERE c.id = ? AND c.user_id = ? ORDER BY a.id",
                (conversation_id, user_id),
            )
            for row in rows:
                file = dict(row)
                by_id[file.pop("message_id")]["files"].append(file)
            return messages

    def get_attachment(self, user_id: int, attachment_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT a.name, a.mime_type, a.data FROM attachments AS a "
                "JOIN messages AS m ON m.id = a.message_id "
                "JOIN conversations AS c ON c.id = m.conversation_id "
                "WHERE a.id = ? AND c.user_id = ?",
                (attachment_id, user_id),
            ).fetchone()
            return dict(row) if row else None

    def add_project_file(self, user_id: int, project_id: int, file: dict) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO project_files (project_id, name, mime_type, data) "
                "SELECT id, ?, ?, ? FROM projects WHERE id = ? AND user_id = ?",
                (file["name"], file["mime_type"], file["data"], project_id, user_id),
            )
            return cursor.rowcount == 1

    def get_project_files(self, user_id: int, project_id: int) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT f.id, f.name, f.mime_type, f.data FROM project_files AS f "
                "JOIN projects AS p ON p.id = f.project_id "
                "WHERE p.id = ? AND p.user_id = ? ORDER BY f.id",
                (project_id, user_id),
            )
            return [dict(row) for row in rows]

    def delete_project_file(self, user_id: int, project_id: int, file_id: int) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM project_files WHERE id = ? AND project_id IN "
                "(SELECT id FROM projects WHERE id = ? AND user_id = ?)",
                (file_id, project_id, user_id),
            )
            return cursor.rowcount == 1

    def get_suggestions(self, user_id: int, message_id: int) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT m.suggestions FROM messages AS m "
                "JOIN conversations AS c ON c.id = m.conversation_id "
                "WHERE m.id = ? AND c.user_id = ?",
                (message_id, user_id),
            ).fetchone()
            return row["suggestions"] if row else None

    def get_rated_answers(self, user_id: int, value: int, limit: int = 3) -> list[dict]:
        """The user's latest answers rated 1 (good) or -1 (bad)."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT m.content, m.feedback_note AS note FROM messages AS m "
                "JOIN conversations AS c ON c.id = m.conversation_id "
                "WHERE c.user_id = ? AND m.feedback = ? ORDER BY m.id DESC LIMIT ?",
                (user_id, value, limit),
            )
            return [dict(row) for row in rows]

    def search_conversations(self, user_id: int, query: str) -> list[dict]:
        """Find the user's chats by title or message text."""
        # % and _ are wildcards in LIKE, so escape them to search for them literally.
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT c.id, c.title, c.project_id FROM conversations AS c "
                "WHERE c.user_id = ? AND (c.title LIKE ? ESCAPE '\\' OR EXISTS ("
                "SELECT 1 FROM messages AS m WHERE m.conversation_id = c.id "
                "AND m.content LIKE ? ESCAPE '\\')) ORDER BY c.id DESC LIMIT 30",
                (user_id, pattern, pattern),
            )
            return [dict(row) for row in rows]

    def get_user_by_email(self, email: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, username, password_hash FROM users WHERE email = ?", (email,)
            ).fetchone()
            return dict(row) if row else None

    def get_email(self, user_id: int) -> str | None:
        with self._connect() as conn:
            row = conn.execute("SELECT email FROM users WHERE id = ?", (user_id,)).fetchone()
            return row["email"] if row else None

    def add_email(self, user_id: int, email: str) -> bool:
        """Set the email of an account that has none. False if it cannot be used."""
        try:
            with self._connect() as conn:
                cursor = conn.execute(
                    "UPDATE users SET email = ? WHERE id = ? AND email IS NULL", (email, user_id)
                )
                return cursor.rowcount == 1
        except sqlite3.IntegrityError:
            return False

    def delete_conversations(self, user_id: int, conversation_ids: list[int]) -> int:
        """Delete several chats. Chats of other users are ignored."""
        with self._connect() as conn:
            cursor = conn.executemany(
                "DELETE FROM conversations WHERE id = ? AND user_id = ?",
                [(conversation_id, user_id) for conversation_id in conversation_ids],
            )
            return cursor.rowcount

    # ---- account and settings (callers pass the logged-in user's id) ----

    def _run(self, query: str, values: tuple) -> int:
        with self._connect() as conn:
            return conn.execute(query, values).rowcount

    def _one(self, query: str, values: tuple) -> sqlite3.Row | None:
        with self._connect() as conn:
            return conn.execute(query, values).fetchone()

    def get_account(self, user_id: int) -> dict:
        row = self._one(
            "SELECT email, email_verified, google_sub IS NOT NULL AS google, "
            "password_hash != '!' AS has_password, totp_enabled AS two_factor, "
            "avatar IS NOT NULL AS has_avatar FROM users WHERE id = ?",
            (user_id,),
        )
        flags = ("email_verified", "google", "has_password", "two_factor", "has_avatar")
        return {"email": row["email"]} | {name: bool(row[name]) for name in flags}

    def get_settings(self, user_id: int) -> str | None:
        row = self._one("SELECT settings FROM users WHERE id = ?", (user_id,))
        return row["settings"] if row else None

    def set_settings(self, user_id: int, settings: str) -> None:
        self._run("UPDATE users SET settings = ? WHERE id = ?", (settings, user_id))

    def rename_user(self, user_id: int, username: str) -> bool:
        try:
            return self._run("UPDATE users SET username = ? WHERE id = ?", (username, user_id)) == 1
        except sqlite3.IntegrityError:
            return False

    def set_avatar(self, user_id: int, data: bytes | None, mime_type: str | None) -> None:
        self._run(
            "UPDATE users SET avatar = ?, avatar_mime = ? WHERE id = ?", (data, mime_type, user_id)
        )

    def get_avatar(self, user_id: int) -> tuple[bytes, str] | None:
        row = self._one("SELECT avatar, avatar_mime FROM users WHERE id = ?", (user_id,))
        return (row["avatar"], row["avatar_mime"]) if row and row["avatar"] else None

    def set_email(self, user_id: int, email: str) -> bool:
        """Change the email. It becomes unverified and old codes stop working."""
        try:
            changed = self._run(
                "UPDATE users SET email = ?, email_verified = 0 WHERE id = ?", (email, user_id)
            )
        except sqlite3.IntegrityError:
            return False
        self._run("DELETE FROM email_codes WHERE user_id = ?", (user_id,))
        return changed == 1

    def mark_email_verified(self, user_id: int) -> None:
        self._run("UPDATE users SET email_verified = 1 WHERE id = ?", (user_id,))

    def save_code(self, user_id: int, purpose: str, email: str, code_hash: str) -> None:
        self._run(
            "INSERT OR REPLACE INTO email_codes (user_id, purpose, email, code_hash, expires_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (user_id, purpose, email, code_hash, int(time.time()) + 15 * 60),
        )

    def use_code(self, user_id: int, purpose: str, email: str, code_hash: str) -> bool:
        """True once for the right code. Each code allows five tries."""
        key = (user_id, purpose, email, int(time.time()))
        where = "user_id = ? AND purpose = ? AND email = ? AND expires_at > ? AND tries < 5"
        with self._connect() as conn:
            counted = conn.execute(f"UPDATE email_codes SET tries = tries + 1 WHERE {where}", key)
            if counted.rowcount == 0:  # no code, expired, or out of tries
                return False
            cursor = conn.execute(
                "DELETE FROM email_codes WHERE user_id = ? AND purpose = ? AND email = ? "
                "AND expires_at > ? AND tries <= 5 AND code_hash = ?",
                (*key, code_hash),
            )
            return cursor.rowcount == 1

    def unlink_google(self, user_id: int) -> None:
        self._run("UPDATE users SET google_sub = NULL WHERE id = ?", (user_id,))

    def list_sessions(self, user_id: int) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT rowid AS id, token_hash, user_agent, created_at, last_seen FROM sessions "
                "WHERE user_id = ? AND expires_at > ? ORDER BY last_seen DESC",
                (user_id, int(time.time())),
            )
            return [dict(row) for row in rows]

    def delete_session_by_id(self, user_id: int, session_id: int) -> bool:
        return self._run(
            "DELETE FROM sessions WHERE rowid = ? AND user_id = ?", (session_id, user_id)
        ) == 1

    def delete_all_sessions(self, user_id: int) -> None:
        self._run("DELETE FROM sessions WHERE user_id = ?", (user_id,))

    def get_two_factor(self, user_id: int) -> dict:
        row = self._one(
            "SELECT totp_secret, totp_enabled, totp_last_step FROM users WHERE id = ?", (user_id,)
        )
        return {
            "secret": row["totp_secret"],
            "enabled": bool(row["totp_enabled"]),
            "last_step": row["totp_last_step"],
        }

    def set_two_factor(
        self, user_id: int, secret: str | None, enabled: bool, recovery: list[str]
    ) -> None:
        self._run(
            "UPDATE users SET totp_secret = ?, totp_enabled = ?, totp_last_step = 0, "
            "recovery_codes = ? WHERE id = ?",
            (secret, int(enabled), json.dumps(recovery), user_id),
        )

    def set_totp_step(self, user_id: int, step: int) -> None:
        self._run("UPDATE users SET totp_last_step = ? WHERE id = ?", (step, user_id))

    def use_recovery_code(self, user_id: int, code_hash: str) -> bool:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")  # so one code cannot be used twice at once
            row = conn.execute(
                "SELECT recovery_codes FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            codes = json.loads(row["recovery_codes"] or "[]")
            if code_hash not in codes:
                return False
            codes.remove(code_hash)
            conn.execute(
                "UPDATE users SET recovery_codes = ? WHERE id = ?", (json.dumps(codes), user_id)
            )
            return True

    def clear_ratings(self, user_id: int) -> None:
        self._run(
            "UPDATE messages SET feedback = NULL, feedback_note = NULL WHERE conversation_id IN "
            "(SELECT id FROM conversations WHERE user_id = ?)",
            (user_id,),
        )

    def delete_older_than(self, user_id: int, moment: int) -> None:
        self._run(
            "DELETE FROM conversations WHERE user_id = ? AND updated_at < ?", (user_id, moment)
        )
