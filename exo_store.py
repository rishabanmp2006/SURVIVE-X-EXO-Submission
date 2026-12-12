"""Persistent SQLite conversation & AI settings store for SURVIVE-X: EXO V2.

Stores Mission AI and Knowledge AI conversations, messages, citations, and answer-length
preferences cleanly without encrypted vaults or multi-user accounts.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent
DEFAULT_AI_STORE_PATH = ROOT_DIR / "exo_ai_history.sqlite"
VALID_LENGTHS = ("quick", "balanced", "detailed")


class AIHistoryStore:
    def __init__(self, db_path: Path | str = DEFAULT_AI_STORE_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS ai_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                mode TEXT NOT NULL,
                mission_id TEXT,
                title TEXT NOT NULL,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                citations_json TEXT NOT NULL DEFAULT '[]',
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_conv_mode ON conversations(mode, updated_at DESC);
            CREATE INDEX IF NOT EXISTS idx_msg_conv ON messages(conversation_id, id ASC);
            """
        )
        columns = {row["name"] for row in self.conn.execute("PRAGMA table_info(conversations)")}
        if "owner" not in columns:
            self.conn.execute("ALTER TABLE conversations ADD COLUMN owner TEXT NOT NULL DEFAULT 'handheld'")
        self.conn.commit()

    def get_conversation(self, conversation_id, owner="handheld"):
        row = self.conn.execute("SELECT * FROM conversations WHERE id=? AND owner=?",
                                (conversation_id, owner)).fetchone()
        return dict(row) if row else None

    def get_answer_length(self) -> str:
        row = self.conn.execute("SELECT value FROM ai_settings WHERE key='answer_length'").fetchone()
        val = str(row["value"]) if row else "balanced"
        return val if val in VALID_LENGTHS else "balanced"

    def set_answer_length(self, length: str) -> str:
        val = length if length in VALID_LENGTHS else "balanced"
        self.conn.execute(
            "INSERT INTO ai_settings(key, value) VALUES('answer_length', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (val,),
        )
        self.conn.commit()
        return val

    def create_conversation(self, mode: str, title: str, mission_id: str | None = None, *, owner: str = "handheld") -> int:
        now = time.time()
        cur = self.conn.execute(
            "INSERT INTO conversations(mode, mission_id, title, created_at, updated_at, owner) VALUES (?, ?, ?, ?, ?, ?)",
            (mode, mission_id, title[:80], now, now, owner),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def add_message(self, conversation_id: int, role: str, content: str, citations: list[str] | None = None) -> None:
        now = time.time()
        self.conn.execute(
            "INSERT INTO messages(conversation_id, role, content, citations_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (conversation_id, role, content, json.dumps(list(citations or [])), now),
        )
        if role == "You" and content.strip():
            row = self.conn.execute("SELECT title FROM conversations WHERE id=?", (conversation_id,)).fetchone()
            if row and row["title"] in ("New Conversation", "Mission AI", "Knowledge AI"):
                self.conn.execute("UPDATE conversations SET title=? WHERE id=?", (content.strip()[:48], conversation_id))
        self.conn.execute("UPDATE conversations SET updated_at=? WHERE id=?", (now, conversation_id))
        self.conn.commit()

    def list_conversations(self, mode: str, *, limit: int = 12, owner: str = "handheld", mission_id=None) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT c.id, c.mode, c.mission_id, c.title, c.updated_at,
                   COUNT(m.id) AS message_count
            FROM conversations c
            LEFT JOIN messages m ON m.conversation_id = c.id
            WHERE c.mode = ? AND c.owner = ? AND (? IS NULL OR c.mission_id = ?)
            GROUP BY c.id
            HAVING message_count > 0
            ORDER BY c.updated_at DESC
            LIMIT ?
            """,
            (mode, owner, mission_id, mission_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_messages(self, conversation_id: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT role, content, citations_json, created_at FROM messages WHERE conversation_id=? ORDER BY id ASC",
            (conversation_id,),
        ).fetchall()
        out = []
        for r in rows:
            try:
                cites = json.loads(r["citations_json"] or "[]")
            except ValueError:
                cites = []
            out.append({"role": r["role"], "content": r["content"], "citations": cites, "created_at": r["created_at"]})
        return out

    def latest_conversation_id(self, mode: str, mission_id=None) -> int | None:
        rows = self.list_conversations(mode, limit=1, mission_id=mission_id)
        return int(rows[0]["id"]) if rows else None

    def clear_conversation(self, conversation_id: int) -> None:
        self.conn.execute("DELETE FROM messages WHERE conversation_id=?", (conversation_id,))
        self.conn.execute("DELETE FROM conversations WHERE id=?", (conversation_id,))
        self.conn.commit()

    def close(self) -> None:
        try:
            self.conn.close()
        except sqlite3.Error:
            pass
