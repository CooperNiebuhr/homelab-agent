from __future__ import annotations
import os
import sqlite3
import time
from dataclasses import dataclass

DB_PATH = os.getenv("AGENT_DB_PATH", "/data/agent.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
  session_id TEXT PRIMARY KEY,
  created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id TEXT NOT NULL,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  FOREIGN KEY(session_id) REFERENCES sessions(session_id)
);

CREATE INDEX IF NOT EXISTS idx_messages_session_time ON messages(session_id, created_at);
"""

def _conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn

_CONN = _conn()

def ensure_session(session_id: str) -> None:
    now = int(time.time())
    _CONN.execute(
        "INSERT OR IGNORE INTO sessions(session_id, created_at) VALUES(?, ?)",
        (session_id, now),
    )
    _CONN.commit()

def append_message(session_id: str, role: str, content: str) -> None:
    ensure_session(session_id)
    now = int(time.time())
    _CONN.execute(
        "INSERT INTO messages(session_id, role, content, created_at) VALUES(?, ?, ?, ?)",
        (session_id, role, content, now),
    )
    _CONN.commit()

def get_messages(session_id: str, limit: int = 30) -> list[dict]:
    ensure_session(session_id)
    rows = _CONN.execute(
        "SELECT role, content FROM messages WHERE session_id=? ORDER BY id DESC LIMIT ?",
        (session_id, limit),
    ).fetchall()
    rows = list(reversed(rows))
    return [{"role": r["role"], "content": r["content"]} for r in rows]
