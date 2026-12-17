"""
SQLite access layer for CYBER AI (Phase 1 scope: activity log + system
status snapshot table + a permissions/audit table used by later phases).

Kept intentionally small and dependency-light. Later phases (memory,
tool registry) build on the same connection helper rather than opening
their own separate databases.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from app.core.config import settings

DB_PATH: Path = settings.data_dir / "cyber_ai.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS activity_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    source TEXT NOT NULL,           -- e.g. "voice", "dashboard", "system"
    event TEXT NOT NULL,
    detail TEXT,
    level TEXT NOT NULL DEFAULT 'info'   -- info | warning | error
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    permission_level INTEGER NOT NULL,
    confirmed INTEGER NOT NULL DEFAULT 0,
    result TEXT,          -- success | failed | denied | cancelled
    detail TEXT
);

CREATE TABLE IF NOT EXISTS memory_kv (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Phase 9/10: the CYBER SINGH EPISODES production workflow. One row
-- per episode; the full Episode record (state, assets, YouTube/social
-- status, metadata) is kept as one JSON blob in data_json rather than
-- a wide column list, so the workflow can grow new fields later
-- without a schema migration -- see app/core/episodes.py.
CREATE TABLE IF NOT EXISTS episodes (
    episode_id TEXT PRIMARY KEY,
    data_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Phase 7: Cyber Personal Memory System. Structured, categorized,
-- long-term persistent memory with explicit consent, project scoping,
-- importance ranking, and accuracy classification.
CREATE TABLE IF NOT EXISTS personal_memory (
    memory_id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'conversation',
    user_confirmed INTEGER NOT NULL DEFAULT 1,
    importance INTEGER NOT NULL DEFAULT 3,
    project TEXT,
    expires_at TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    accuracy TEXT NOT NULL DEFAULT 'CONFIRMED_MEMORY',
    metadata_json TEXT NOT NULL DEFAULT '{}'
);
"""


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with get_connection() as conn:
        conn.executescript(SCHEMA)


def log_activity(source: str, event: str, detail: str = "", level: str = "info") -> None:
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO activity_log (timestamp, source, event, detail, level) "
            "VALUES (?, ?, ?, ?, ?)",
            (_utcnow(), source, event, detail, level),
        )


def recent_activity(limit: int = 50) -> list[dict]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT timestamp, source, event, detail, level FROM activity_log "
            "ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def clear_activity() -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM activity_log")
