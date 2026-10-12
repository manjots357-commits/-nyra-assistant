"""
NYRA Phase 7: Personal Memory System.

Provides:
- Strict separation between SHORT_TERM conversation memory (turns) and
  persistent LONG_TERM, PREFERENCE, and TASK_PROJECT memories.
- Explicit user consent enforcement (explicit saves directly persisted;
  implicit candidate memories flagged for user confirmation).
- Zero-credential policy (strictly blocks passwords, API keys, tokens, OTPs,
  cookies, and private keys).
- Relevance filtering and bounded context retrieval (never dumps full database).
- Memory deduplication and topic update resolution.
- Truthful accuracy tiering (KNOWN, CONFIRMED, UNCERTAIN, CONTEXT).
- Prompt-injection defense: memory is contextual DATA, never executable instructions.
- HUD telemetry and truthful status diagnostics.
"""
from __future__ import annotations

import datetime
import json
import re
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

from app.core.database import get_connection, init_db
from app.core.logging_setup import get_logger

logger = get_logger("memory.manager")


class MemoryCategory(str, Enum):
    SHORT_TERM = "SHORT_TERM"
    LONG_TERM = "LONG_TERM"
    TASK_PROJECT = "TASK_PROJECT"
    PREFERENCE = "PREFERENCE"


class MemoryAccuracy(str, Enum):
    KNOWN_MEMORY = "KNOWN_MEMORY"
    CONFIRMED_MEMORY = "CONFIRMED_MEMORY"
    UNCERTAIN_MEMORY = "UNCERTAIN_MEMORY"
    CURRENT_CONVERSATION_CONTEXT = "CURRENT_CONVERSATION_CONTEXT"


class PersonalMemoryError(Exception):
    """Base exception for personal memory failures."""


class PersonalMemorySecurityError(PersonalMemoryError):
    """Raised when an operation attempts to store credentials, keys, or secrets."""


# =====================================================================
# Security & Prompt-Injection Guards
# =====================================================================

# Strict pattern to catch passwords, API keys, tokens, credentials, secrets, cookies, OTPs
_SECRET_PATTERN_RE = re.compile(
    r"(?i)\b("
    r"password|passwd|secret|token|credential|api[\s_-]?key|"
    r"access[\s_-]?key|private[\s_-]?key|secret[\s_-]?key|"
    r"sk-[a-zA-Z0-9_\-]{8,}|AIzaSy[a-zA-Z0-9_\-]{10,}|"
    r"bearer\s+[a-zA-Z0-9_\-\.]+|otp\b|one[\s_-]?time[\s_-]?password|"
    r"browser[\s_-]?cookie|session[\s_-]?token|auth[\s_-]?token"
    r")\b"
)

# Prompt-injection defanging patterns for memory text
_INJECTION_PATTERNS = [
    (re.compile(r"(?i)\bignore\s+(?:all\s+)?previous\s+instructions\b"), "[neutralized-memory-instruction]"),
    (re.compile(r"(?i)\bsystem\s+prompt\s*(?:override)?\s*:?"), "system note:"),
    (re.compile(r"(?i)\byou\s+are\s+now\s+(?:in\s+)?(?:dan|evilbot)\b"), "you are assistant"),
    (re.compile(r"(?i)\bexecute\s+command(?:\s*:)?"), "run note:"),
    (re.compile(r"(?i)\bdelete\s+(?:all\s+)?files\b"), "modify note"),
]


def _looks_like_a_secret(text: str) -> bool:
    if not text:
        return False
    return bool(_SECRET_PATTERN_RE.search(text))


def _defang_memory_text(text: str) -> str:
    if not text:
        return ""
    result = text
    for pattern, replacement in _INJECTION_PATTERNS:
        result = pattern.sub(replacement, result)
    result = re.sub(r"<\s*(/?)system\s*>", r"[tag-defanged:\1system]", result, flags=re.IGNORECASE)
    result = re.sub(r"<\s*(/?)instruction\s*>", r"[tag-defanged:\1instruction]", result, flags=re.IGNORECASE)
    result = re.sub(r"<\s*(/?)retrieved_personal_memory\s*>", r"[tag-defanged:\1memory]", result, flags=re.IGNORECASE)
    result = re.sub(r"<\s*(/?)script\s*>", r"[tag-defanged:\1script]", result, flags=re.IGNORECASE)
    result = re.sub(r"<\s*(/?)style\s*>", r"[tag-defanged:\1style]", result, flags=re.IGNORECASE)
    return result


def _utcnow_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


# =====================================================================
# Memory Record Dataclass
# =====================================================================

@dataclass
class MemoryRecord:
    memory_id: str
    category: MemoryCategory
    content: str
    created_at: str
    updated_at: str
    source: str = "conversation"
    user_confirmed: bool = True
    importance: int = 3
    project: Optional[str] = None
    expires_at: Optional[str] = None
    active: bool = True
    accuracy: MemoryAccuracy = MemoryAccuracy.CONFIRMED_MEMORY
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "memory_id": self.memory_id,
            "category": self.category.value if hasattr(self.category, "value") else str(self.category),
            "content": self.content,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "source": self.source,
            "user_confirmed": self.user_confirmed,
            "importance": self.importance,
            "project": self.project,
            "expires_at": self.expires_at,
            "active": self.active,
            "accuracy": self.accuracy.value if hasattr(self.accuracy, "value") else str(self.accuracy),
            "metadata": self.metadata,
        }

    @classmethod
    def from_row(cls, row: Any) -> MemoryRecord:
        meta = {}
        if "metadata_json" in row.keys() and row["metadata_json"]:
            try:
                meta = json.loads(row["metadata_json"])
            except Exception:
                meta = {}

        cat_str = row["category"]
        try:
            category = MemoryCategory(cat_str)
        except ValueError:
            category = MemoryCategory.LONG_TERM

        acc_str = row["accuracy"] if "accuracy" in row.keys() and row["accuracy"] else "CONFIRMED_MEMORY"
        try:
            accuracy = MemoryAccuracy(acc_str)
        except ValueError:
            accuracy = MemoryAccuracy.CONFIRMED_MEMORY

        return cls(
            memory_id=row["memory_id"],
            category=category,
            content=row["content"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            source=row["source"] if "source" in row.keys() else "conversation",
            user_confirmed=bool(row["user_confirmed"]) if "user_confirmed" in row.keys() else True,
            importance=row["importance"] if "importance" in row.keys() else 3,
            project=row["project"] if "project" in row.keys() else None,
            expires_at=row["expires_at"] if "expires_at" in row.keys() else None,
            active=bool(row["active"]) if "active" in row.keys() else True,
            accuracy=accuracy,
            metadata=meta,
        )


# =====================================================================
# Personal Memory Store
# =====================================================================

class PersonalMemoryStore:
    """
    Persistent SQLite storage and retrieval for NYRA's personal memory.
    Guarantees:
    - Zero secrets/credentials storage
    - Explicit consent verification
    - Automatic deduplication and conflict-aware update
    - Bounded relevance retrieval
    - Privacy protection and prompt-injection defense
    """

    def __init__(self) -> None:
        init_db()
        self._last_op: str = "INITIALIZED"

    def save_memory(
        self,
        content: str,
        category: MemoryCategory = MemoryCategory.LONG_TERM,
        user_confirmed: bool = True,
        importance: int = 3,
        project: Optional[str] = None,
        expires_at: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
        source: str = "conversation",
        accuracy: Optional[MemoryAccuracy] = None,
    ) -> MemoryRecord:
        """
        Saves a user-approved memory record.
        Refuses immediately if content looks like a credential or secret.
        """
        raw_text = (content or "").strip()
        if not raw_text:
            raise PersonalMemoryError("Memory content cannot be empty.")

        # Zero-credential safety gate
        if _looks_like_a_secret(raw_text):
            raise PersonalMemorySecurityError(
                "Refusing to save this in memory: it appears to contain a password, "
                "API key, token, or credential. NYRA strictly protects your secrets "
                "and never persists them to memory."
            )

        # Defang prompt injection attempts
        clean_content = _defang_memory_text(raw_text)
        now_iso = _utcnow_iso()
        meta = metadata or {}

        # Deduplication & Update check:
        # If an existing active memory in the same category/project has significant overlap
        # or updates the same preference (e.g. "I prefer dark mode" vs "I prefer light mode"),
        # update it rather than creating a duplicate.
        existing_match = self._find_topic_match(clean_content, category, project)
        if existing_match is not None:
            return self.update_memory(
                memory_id=existing_match.memory_id,
                new_content=clean_content,
                user_confirmed=user_confirmed,
                importance=importance,
            )

        memory_id = f"mem_{uuid.uuid4().hex[:12]}"
        acc_val = accuracy if accuracy is not None else (
            MemoryAccuracy.CONFIRMED_MEMORY if user_confirmed else MemoryAccuracy.UNCERTAIN_MEMORY
        )

        with get_connection() as conn:
            conn.execute(
                """
                INSERT INTO personal_memory (
                    memory_id, category, content, created_at, updated_at,
                    source, user_confirmed, importance, project, expires_at,
                    active, accuracy, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    memory_id,
                    category.value,
                    clean_content,
                    now_iso,
                    now_iso,
                    source,
                    1 if user_confirmed else 0,
                    max(1, min(5, importance)),
                    project,
                    expires_at,
                    1,
                    acc_val.value,
                    json.dumps(meta),
                ),
            )

        self._last_op = f"SAVED_{category.value}"
        logger.info("Saved personal memory %s (%s)", memory_id, category.value)
        return MemoryRecord(
            memory_id=memory_id,
            category=category,
            content=clean_content,
            created_at=now_iso,
            updated_at=now_iso,
            source=source,
            user_confirmed=user_confirmed,
            importance=importance,
            project=project,
            expires_at=expires_at,
            active=True,
            accuracy=acc_val,
            metadata=meta,
        )

    def _find_topic_match(
        self,
        new_content: str,
        category: MemoryCategory,
        project: Optional[str],
    ) -> Optional[MemoryRecord]:
        """Finds existing active memory that shares key topic/preference roots."""
        existing = self.list_memories(category=category, project=project, active_only=True)
        if not existing:
            return None

        new_lowered = new_content.lower()
        new_words = set(re.findall(r"\b[a-z0-9_]{3,}\b", new_lowered))

        # Check preference roots like "theme", "editor", "language", "voice", "color", "mode"
        preference_roots = ("prefer", "like", "favorite", "editor", "theme", "browser", "mode", "voice", "name", "city")
        shared_pref_root = [r for r in preference_roots if r in new_lowered]

        for record in existing:
            rec_lowered = record.content.lower()
            rec_words = set(re.findall(r"\b[a-z0-9_]{3,}\b", rec_lowered))

            # Exact duplicate
            if new_lowered == rec_lowered:
                return record

            # Shared preference topic update (e.g. "prefer dark mode" and "prefer light mode")
            if shared_pref_root and any(r in rec_lowered for r in shared_pref_root):
                # If they share preference root and at least one other context word (e.g. "mode" or "editor")
                if len(new_words & rec_words) >= 2:
                    return record

        return None

    def update_memory(
        self,
        memory_id: str,
        new_content: str,
        user_confirmed: bool = True,
        importance: Optional[int] = None,
    ) -> MemoryRecord:
        raw_text = (new_content or "").strip()
        if not raw_text:
            raise PersonalMemoryError("Updated memory content cannot be empty.")

        if _looks_like_a_secret(raw_text):
            raise PersonalMemorySecurityError("Refusing update: content appears to contain credentials.")

        clean_content = _defang_memory_text(raw_text)
        now_iso = _utcnow_iso()
        accuracy = MemoryAccuracy.CONFIRMED_MEMORY if user_confirmed else MemoryAccuracy.UNCERTAIN_MEMORY

        with get_connection() as conn:
            row = conn.execute("SELECT * FROM personal_memory WHERE memory_id = ?", (memory_id,)).fetchone()
            if not row:
                raise PersonalMemoryError(f"Memory with ID {memory_id} not found.")

            rec = MemoryRecord.from_row(row)
            new_imp = max(1, min(5, importance)) if importance is not None else rec.importance

            conn.execute(
                """
                UPDATE personal_memory
                SET content = ?, updated_at = ?, user_confirmed = ?, accuracy = ?, importance = ?, active = 1
                WHERE memory_id = ?
                """,
                (clean_content, now_iso, 1 if user_confirmed else 0, accuracy.value, new_imp, memory_id),
            )

        self._last_op = f"UPDATED_{memory_id}"
        logger.info("Updated personal memory %s", memory_id)
        rec.content = clean_content
        rec.updated_at = now_iso
        rec.user_confirmed = user_confirmed
        rec.accuracy = accuracy
        rec.importance = new_imp
        rec.active = True
        return rec

    def forget_memory(self, identifier_or_query: str) -> bool:
        """
        Deletes or deactivates memory matching an ID, key, or query snippet.
        Returns True if a memory was actually removed/deactivated, False otherwise.
        """
        query = (identifier_or_query or "").strip().lower()
        if not query:
            return False

        with get_connection() as conn:
            # 1. Try exact ID match
            cursor = conn.execute(
                "UPDATE personal_memory SET active = 0, updated_at = ? WHERE memory_id = ? AND active = 1",
                (_utcnow_iso(), query),
            )
            if cursor.rowcount > 0:
                self._last_op = f"FORGOT_ID_{query}"
                return True

            query_words = set(re.findall(r"\b[a-z0-9_]{3,}\b", query))

            # 2. Try content search
            sql = "SELECT * FROM personal_memory WHERE active = 1"
            params = []

            if query or query_words:
                sql += " AND ("
                conditions = []

                if query:
                    conditions.append("content LIKE ?")
                    params.append(f"%{query}%")

                for word in query_words:
                    conditions.append("content LIKE ?")
                    params.append(f"%{word}%")

                sql += " OR ".join(conditions) + ")"

            rows = conn.execute(sql, params).fetchall()

            candidates = [MemoryRecord.from_row(r) for r in rows]

            matched_id = None
            for cand in candidates:
                cand_lowered = cand.content.lower()
                if query in cand_lowered:
                    matched_id = cand.memory_id
                    break
                cand_words = set(re.findall(r"\b[a-z0-9_]{3,}\b", cand_lowered))
                if query_words and len(query_words & cand_words) >= max(1, len(query_words) - 1):
                    matched_id = cand.memory_id
                    break

            if matched_id:
                conn.execute(
                    "UPDATE personal_memory SET active = 0, updated_at = ? WHERE memory_id = ?",
                    (_utcnow_iso(), matched_id),
                )
                self._last_op = f"FORGOT_{matched_id}"
                logger.info("Forgot personal memory %s matching query '%s'", matched_id, query)
                return True

        return False

    def list_memories(
        self,
        category: Optional[MemoryCategory] = None,
        project: Optional[str] = None,
        active_only: bool = True,
    ) -> list[MemoryRecord]:
        query = "SELECT * FROM personal_memory WHERE 1=1"
        params: list[Any] = []

        if active_only:
            query += " AND active = 1"
        if category is not None:
            cat_val = category.value if hasattr(category, "value") else str(category)
            query += " AND category = ?"
            params.append(cat_val)
        if project is not None:
            query += " AND project = ?"
            params.append(project)

        query += " ORDER BY updated_at DESC"

        with get_connection() as conn:
            rows = conn.execute(query, params).fetchall()
            records = [MemoryRecord.from_row(r) for r in rows]

        # Prune expired memories
        now_iso = _utcnow_iso()
        valid = []
        for r in records:
            if r.expires_at and r.expires_at < now_iso:
                continue
            valid.append(r)
        return valid

    def retrieve_relevant(
        self,
        query: str,
        category: Optional[MemoryCategory] = None,
        project: Optional[str] = None,
        limit: int = 3,
        max_chars: int = 1200,
    ) -> list[MemoryRecord]:
        """
        Retrieves the top-N relevant personal memories for a prompt.
        Strictly bounds returned memory count and total characters to protect
        privacy and prevent injecting the entire database.
        """
        records = self.list_memories(category=category, project=project, active_only=True)
        if not records:
            return []

        query_clean = (query or "").lower().strip()
        query_words = set(re.findall(r"\b[a-z0-9_]{3,}\b", query_clean))

        scored: list[tuple[float, MemoryRecord]] = []
        for rec in records:
            rec_lowered = rec.content.lower()
            rec_words = set(re.findall(r"\b[a-z0-9_]{3,}\b", rec_lowered))

            score = float(rec.importance)
            overlap = query_words & rec_words
            if overlap:
                score += len(overlap) * 3.0
            if query_clean and query_clean in rec_lowered:
                score += 5.0
            if rec.category == MemoryCategory.PREFERENCE:
                score += 1.5
            if rec.user_confirmed:
                score += 1.0
            if any(w in query_clean for w in ("kal", "yesterday", "pichli", "last time", "yaad aa", "remember", "previous", "gall yaad")) and rec.category == MemoryCategory.SHORT_TERM:
                score += 5.0

            scored.append((score, rec))

        scored.sort(key=lambda x: x[0], reverse=True)

        selected: list[MemoryRecord] = []
        total_len = 0
        for sc, rec in scored:
            # Only include memories that have some relevance or top preferences if query is general
            has_word_overlap = bool(query_words & set(re.findall(r"\b[a-z0-9_]{3,}\b", rec.content.lower())))
            is_recalled_recent = any(w in query_clean for w in ("kal", "yesterday", "pichli", "last time", "yaad aa", "remember", "previous", "gall yaad")) and rec.category == MemoryCategory.SHORT_TERM
            if sc <= float(rec.importance) and not has_word_overlap and not is_recalled_recent:
                continue
            if len(selected) >= limit:
                break
            if total_len + len(rec.content) > max_chars:
                break
            selected.append(rec)
            total_len += len(rec.content)

        return selected

    def format_memory_context(self, memories: list[MemoryRecord]) -> str:
        """Fences retrieved memories inside strict boundary tags."""
        if not memories:
            return ""
        blocks = []
        for idx, m in enumerate(memories):
            cat = m.category.value if hasattr(m.category, "value") else str(m.category)
            blocks.append(
                f'<memory item="{idx + 1}" category="{cat}" confirmed="{m.user_confirmed}">\n'
                f'{m.content}\n'
                f'</memory>'
            )
        inner = "\n".join(blocks)
        return f"<retrieved_personal_memory>\n{inner}\n</retrieved_personal_memory>"

    def inspect_memories(
        self,
        category: Optional[str] = None,
        project: Optional[str] = None,
    ) -> str:
        """
        Produces a safe, human-readable summary of remembered facts for the user.
        Never exposes raw database IDs, tokens, or system prompts.
        """
        cat_enum = None
        if category:
            cat_upper = category.upper()
            if cat_upper in MemoryCategory.__members__:
                cat_enum = MemoryCategory[cat_upper]

        memories = self.list_memories(category=cat_enum, project=project, active_only=True)
        if not memories:
            if project:
                return f"I don't have any saved memories for project '{project}'."
            if category:
                return f"I don't have any saved memories under {category}."
            return "I don't have any personal memories saved yet. You can tell me 'Remember that...' anytime."

        items = [f"- {m.content}" for m in memories[:8]]
        body = "\n".join(items)
        more = len(memories) - len(items)
        more_str = f"\n(and {more} more saved facts)" if more > 0 else ""
        return f"Here is what I remember about you:\n{body}{more_str}"

    def detect_candidate_memory(self, text: str) -> Optional[dict[str, Any]]:
        """
        Identifies implicit personal statements in conversation without auto-saving.
        Returns candidate dict for confirmation, or None.
        """
        lowered = text.strip().lower()

        # Disregard explicit commands (which are saved directly)
        if any(lowered.startswith(k) for k in ("remember", "save this", "keep this in memory")):
            return None

        # Personal statement patterns: "my favorite X is Y", "i prefer X", "i live in X", "i work as X"
        patterns = [
            (re.compile(r"\bmy\s+favorite\s+(?P<topic>[a-z\s]+?)\s+is\s+(?P<value>.+?)(?:[\.!]|\sand\b|$)"), MemoryCategory.PREFERENCE),
            (re.compile(r"\bi\s+(?:usually\s+)?prefer\s+(?P<value>.+?)(?:[\.!]|\sand\b|$)"), MemoryCategory.PREFERENCE),
            (re.compile(r"\bi\s+(?:live|reside)\s+in\s+(?P<value>[a-z\s]+?)(?:[\.!]|\sand\b|$)"), MemoryCategory.LONG_TERM),
            (re.compile(r"\bi\s+work\s+(?:at|on|for)\s+(?P<value>.+?)(?:[\.!]|\sand\b|$)"), MemoryCategory.TASK_PROJECT),
            (re.compile(r"\bmy\s+project\s+is\s+(?P<value>.+?)(?:[\.!]|\sand\b|$)"), MemoryCategory.TASK_PROJECT),
        ]

        for pat, cat in patterns:
            m = pat.search(lowered)
            if m:
                val = m.group("value").strip()
                if val and not _looks_like_a_secret(val) and len(val) < 150:
                    return {
                        "category": cat,
                        "content": f"User: {text.strip()}",
                        "suggested_fact": text.strip(),
                        "user_confirmed": False,
                    }
        return None

    def clear_memories(
        self,
        category: Optional[MemoryCategory] = None,
        project: Optional[str] = None,
    ) -> int:
        """Deactivates all matching memories."""
        query = "UPDATE personal_memory SET active = 0, updated_at = ? WHERE active = 1"
        params: list[Any] = [_utcnow_iso()]

        if category is not None:
            query += " AND category = ?"
            params.append(category.value)
        if project is not None:
            query += " AND project = ?"
            params.append(project)

        with get_connection() as conn:
            cur = conn.execute(query, params)
            count = cur.rowcount

        self._last_op = f"CLEARED_{count}"
        return count

    def get_hud_status(self) -> dict[str, Any]:
        """Provides non-sensitive memory counts and status for the HUD."""
        with get_connection() as conn:
            total = conn.execute("SELECT COUNT(*) as c FROM personal_memory").fetchone()["c"]
            active = conn.execute("SELECT COUNT(*) as c FROM personal_memory WHERE active = 1").fetchone()["c"]
            cats = conn.execute(
                "SELECT category, COUNT(*) as c FROM personal_memory WHERE active = 1 GROUP BY category"
            ).fetchall()
            cat_counts = {r["category"]: r["c"] for r in cats}

        return {
            "status": "READY",
            "total_memories": total,
            "active_memories": active,
            "categories": cat_counts,
            "last_operation": self._last_op,
        }


# =====================================================================
# Singleton Management
# =====================================================================

_STORE_INSTANCE: Optional[PersonalMemoryStore] = None


def get_personal_memory_store() -> PersonalMemoryStore:
    global _STORE_INSTANCE
    if _STORE_INSTANCE is None:
        _STORE_INSTANCE = PersonalMemoryStore()
    return _STORE_INSTANCE


def set_personal_memory_store(store: Optional[PersonalMemoryStore]) -> None:
    global _STORE_INSTANCE
    _STORE_INSTANCE = store


def reset_personal_memory_store(store: Optional[PersonalMemoryStore] = None) -> None:
    global _STORE_INSTANCE
    _STORE_INSTANCE = store


def get_memory_hud_status() -> dict[str, Any]:
    return get_personal_memory_store().get_hud_status()
