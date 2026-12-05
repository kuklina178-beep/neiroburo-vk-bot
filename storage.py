"""SQLite persistence for per-user conversation history and handoff state."""

from contextlib import contextmanager
from dataclasses import dataclass
import json
import sqlite3
from typing import Iterator, List, Optional


@dataclass
class UserSession:
    """Stored state for a single VK user conversation."""

    user_id: int
    history: List[dict]
    paused_for_human: bool
    selected_service: str
    fallback_step: int


class ConversationStore:
    """Lightweight SQLite store for dialogue context and human handoff flags."""

    def __init__(self, db_path: str = "bot_state.db") -> None:
        self.db_path = db_path
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_sessions (
                    user_id INTEGER PRIMARY KEY,
                    history_json TEXT NOT NULL DEFAULT '[]',
                    paused_for_human INTEGER NOT NULL DEFAULT 0,
                    selected_service TEXT NOT NULL DEFAULT '',
                    fallback_step INTEGER NOT NULL DEFAULT 0,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS processed_events (
                    event_id TEXT PRIMARY KEY,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )

    def is_duplicate_event(self, event_id: Optional[str]) -> bool:
        """Record an event_id and return True if it was already processed."""
        if not event_id:
            return False
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO processed_events (event_id) VALUES (?)",
                (event_id,),
            )
            return cur.rowcount == 0

    def get_session(self, user_id: int) -> UserSession:
        """Load an existing user session or return a clean default session."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT history_json, paused_for_human, selected_service, fallback_step
                FROM user_sessions
                WHERE user_id = ?
                """,
                (user_id,),
            ).fetchone()

        if not row:
            return UserSession(
                user_id=user_id,
                history=[],
                paused_for_human=False,
                selected_service="",
                fallback_step=0,
            )

        history = json.loads(row[0]) if row[0] else []
        return UserSession(
            user_id=user_id,
            history=history,
            paused_for_human=bool(row[1]),
            selected_service=row[2] or "",
            fallback_step=int(row[3] or 0),
        )

    def save_session(self, session: UserSession, max_history: int = 14) -> None:
        """Persist updated conversation state, trimming history to max_history."""
        trimmed = session.history[-max_history:]
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO user_sessions (user_id, history_json, paused_for_human, selected_service, fallback_step, updated_at)
                VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(user_id) DO UPDATE SET
                    history_json = excluded.history_json,
                    paused_for_human = excluded.paused_for_human,
                    selected_service = excluded.selected_service,
                    fallback_step = excluded.fallback_step,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (
                    session.user_id,
                    json.dumps(trimmed, ensure_ascii=False),
                    int(session.paused_for_human),
                    session.selected_service,
                    session.fallback_step,
                ),
            )

    def reset_session(self, user_id: int) -> UserSession:
        """Clear a user's history and handoff pause flag."""
        clean = UserSession(
            user_id=user_id,
            history=[],
            paused_for_human=False,
            selected_service="",
            fallback_step=0,
        )
        self.save_session(clean)
        return clean
