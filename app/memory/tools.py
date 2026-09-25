"""
Phase 11: local memory for CYBER AI -- simple, flat key/value storage
for user preferences and short project notes, backed by
app/core/database.py's `memory_kv` table (pre-staged since Phase 1,
unused until now).

PRIVACY / DATA BOUNDARIES:
- This is CYBER AI's own local SQLite database (data/cyber_ai.db) --
  no network call anywhere in this module, nothing here is ever sent
  anywhere.
- remember() refuses a key or value that LOOKS like a credential
  (password, token, api_key, secret, ...) -- see _looks_like_a_secret()
  below. This is a best-effort, content-based safety net, not a
  substitute for the user's own judgment about what to tell an
  assistant -- it catches "remember my password is X", not every
  possible way a secret could be phrased.
- Keys and values are both length-capped (MAX_KEY_CHARS /
  MAX_VALUE_CHARS) so memory can't be used to persist an unbounded
  blob.

DELETION: unlike delete_file (Phase 7) / git_add,commit,push (Phase 8)
/ youtube_delete,social_delete (Phase 9/10), forget() actually deletes
-- and IS wired to a voice command (see app/ai/commands.py). Those
earlier deletions all stayed CONFIRM_REQUIRED/unwired because they
touch a real file or an external account/service; forget() only ever
removes one row from CYBER AI's own local preference store, so gating
a privacy feature ("forget what I told you") behind a confirmation
system that doesn't exist yet would be actively user-hostile, not
safer. clear_all_memory() (a full wipe, not one named fact) is the
higher-blast-radius equivalent and stays CONFIRM_REQUIRED and unwired,
exactly like every other bulk/irreversible action in this project --
see app/security/permissions.py.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from app.core.database import get_connection
from app.core.logging_setup import get_logger

logger = get_logger("memory.tools")


class MemoryError(Exception):
    """A memory operation was refused (unsafe key, value too long, looks
    like a credential, ...). Caught by app/ai/orchestrator.py's generic
    error handler exactly like every other tools-layer error in this
    project -- never a crash, never silent."""


MAX_KEY_CHARS = 100
MAX_VALUE_CHARS = 2000

# Best-effort guard against accidentally persisting a credential. Checked
# against BOTH the key and the value -- "remember my api key is X" and
# "remember my note is my api key is X" are both refused. A bare
# "token"/"secret"/"password"/"credential" is deliberately enough on its
# own to refuse (voice input is natural spoken phrasing -- "my github
# token", "the API token" -- not programmatic identifiers), and
# `[\s_-]?` between "api"/"private"/"secret"/"access" and "key" matches
# a spoken space exactly as readily as a typed underscore or hyphen.
_SECRET_PATTERN_RE = re.compile(
    r"\b(password|passwd|secret|token|credential|"
    r"api[\s_-]?key|access[\s_-]?key|private[\s_-]?key|secret[\s_-]?key)\b",
    re.IGNORECASE,
)


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _looks_like_a_secret(text: str) -> bool:
    return bool(_SECRET_PATTERN_RE.search(text or ""))


def _validate_key(key: str) -> str:
    key = (key or "").strip()
    if not key:
        raise MemoryError("No memory key given.")
    if len(key) > MAX_KEY_CHARS:
        raise MemoryError(f"Memory key is too long (max {MAX_KEY_CHARS} characters).")
    return key


def remember(key: str, value: str) -> None:
    key = _validate_key(key)
    value = (value or "").strip()
    if not value:
        raise MemoryError("No value given to remember.")
    if len(value) > MAX_VALUE_CHARS:
        raise MemoryError(f"Value is too long (max {MAX_VALUE_CHARS} characters).")
    if _looks_like_a_secret(key) or _looks_like_a_secret(value):
        raise MemoryError(
            "Refusing to remember this -- it looks like it contains a "
            "credential or secret, which CYBER AI never persists to memory."
        )
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO memory_kv (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (key, value, _utcnow()),
        )
    try:
        from app.memory.manager import get_personal_memory_store, MemoryCategory
        get_personal_memory_store().save_memory(
            content=f"{key} is {value}",
            category=MemoryCategory.PREFERENCE if any(k in key.lower() for k in ("prefer", "like", "favorite", "editor", "theme", "mode")) else MemoryCategory.LONG_TERM,
            source="memory_tools",
        )
    except Exception as exc:
        logger.debug("Mirroring to PersonalMemoryStore skipped: %s", exc)
    logger.info("Remembered: %s", key)


def recall(key: str) -> str | None:
    """Returns the stored value for `key`, or None if nothing is
    stored under it -- that's a normal, expected result, not an
    error."""
    key = _validate_key(key)
    with get_connection() as conn:
        row = conn.execute("SELECT value FROM memory_kv WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def forget(key: str) -> bool:
    """Deletes the memory for `key`. Returns True if something was
    actually deleted, False if there was nothing stored under that key
    -- "forget X" when there's nothing to forget is a normal, harmless
    no-op, not an error."""
    key = _validate_key(key)
    with get_connection() as conn:
        cursor = conn.execute("DELETE FROM memory_kv WHERE key = ?", (key,))
        deleted = cursor.rowcount > 0
    if deleted:
        try:
            from app.memory.manager import get_personal_memory_store
            get_personal_memory_store().forget_memory(key)
        except Exception as exc:
            logger.debug("Mirroring forget to PersonalMemoryStore skipped: %s", exc)
        logger.info("Forgot: %s", key)
    return deleted


def list_memories() -> list[dict]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT key, value, updated_at FROM memory_kv ORDER BY key"
        ).fetchall()
    return [dict(r) for r in rows]


def clear_all_memory() -> int:
    """Deletes EVERY stored memory. NOT wired to any voice command (see
    app/ai/commands.py's module docstring and
    app/security/permissions.py's "memory_clear_all" entry) -- reachable
    only through direct code/API use. Returns the number of rows
    deleted."""
    with get_connection() as conn:
        cursor = conn.execute("DELETE FROM memory_kv")
        rowcount = cursor.rowcount
    try:
        from app.memory.manager import get_personal_memory_store
        get_personal_memory_store().clear_memories()
    except Exception as exc:
        logger.debug("Mirroring clear to PersonalMemoryStore skipped: %s", exc)
    return rowcount
