"""
Phase 12: real enforcement state for the permission model declared in
app/security/permissions.py::PermissionLevel.

Before this phase, PermissionLevel was declared on every Command but
never actually checked anywhere -- app/ai/orchestrator.py::execute_command()
ran whatever matched, regardless of its permission level (Security Rule
6 in CURRENT_STATE.md said "blocked until Phase 12" as a stated
intent, not an enforced fact). This module holds the pending-
confirmation state and audit-log writer that execute_command() now
uses; the actual gate/dispatch logic lives in app/ai/orchestrator.py
(it already owns command execution and error formatting -- see that
module for _run_matched_command()/execute_command()/
resolve_pending_confirmation()).

Flow: a SAFE/LOW_RISK command still runs immediately, exactly as
before. A CONFIRM_REQUIRED/HIGH_RISK command does NOT run its handler
-- instead a PendingConfirmation is stored here and a spoken prompt is
returned asking for "yes"/"no". The action only actually runs if a
following utterance resolves it (app/ai/commands.py's confirm_yes/
confirm_no commands). Every attempt -- asked, confirmed, denied,
superseded by a newer request, or expired -- is written to the
audit_log table, regardless of outcome, per PermissionLevel.HIGH_RISK's
own documented contract ("must ask... AND is logged to the audit table
regardless of outcome").

No command anywhere in COMMAND_REGISTRY is currently CONFIRM_REQUIRED
or HIGH_RISK (see app/ai/commands.py's module docstring for the running
list of what's deliberately deferred and why) -- so this mechanism has
nothing to gate today through real voice use. It exists, and is fully
exercised by tests/test_phase12.py via synthetic commands built with
the exact same Command/CommandContext shape as the real registry, so
that a future CONFIRM_REQUIRED/HIGH_RISK command can be wired to voice
safely later, instead of the enforcement being retrofitted under
pressure at that point.
"""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.core.database import get_connection
from app.core.logging_setup import get_logger
from app.security.permissions import PermissionLevel

logger = get_logger("security.confirmation")

# How long a pending confirmation stays valid before it silently expires
# -- so an old, forgotten "are you sure?" from minutes ago can never be
# resolved by an unrelated later "yes"/"no".
PENDING_CONFIRMATION_TTL_SECONDS = 120.0


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class PendingConfirmation:
    """
    Everything needed to actually run the gated command later, exactly
    as app/ai/orchestrator.py::find_command() resolved it the first
    time -- `command` is kept as a generic object (not type-hinted to
    app.ai.commands.Command) purely to avoid an import-order dependency
    from this module back to that one; it is always a real Command in
    practice.
    """
    command: object
    match: object
    context: object
    transcript: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    created_at: float = field(default_factory=time.monotonic)

    def is_expired(self) -> bool:
        return (time.monotonic() - self.created_at) > PENDING_CONFIRMATION_TTL_SECONDS


class ConfirmationStore:
    """
    Holds at most ONE pending confirmation at a time -- this project's
    voice pipeline is already single-utterance-at-a-time (see
    app/voice/state.py), so there is never more than one command
    genuinely "in flight" waiting on a yes/no. Thread-safe: the
    wake-word service and the dashboard's voice-test endpoint can both
    drive the pipeline.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pending: PendingConfirmation | None = None

    def set(self, pending: PendingConfirmation) -> PendingConfirmation | None:
        """Stores `pending`, replacing (and returning) whatever was
        previously pending, if anything -- the caller is responsible
        for audit-logging a superseded prior request."""
        with self._lock:
            previous = self._pending
            if previous is not None and previous.is_expired():
                previous = None
            self._pending = pending
            return previous

    def get(self) -> PendingConfirmation | None:
        with self._lock:
            if self._pending is not None and self._pending.is_expired():
                self._pending = None
            return self._pending

    def consume(self, *, expected_id: str | None = None) -> PendingConfirmation | None:
        """Claim the current approval once; a mismatched ID leaves it untouched."""
        with self._lock:
            pending = self._pending
            if pending is None:
                return None
            if pending.is_expired():
                self._pending = None
                return None
            if expected_id is not None and pending.id != expected_id:
                return None
            self._pending = None
            return pending

    def clear(self) -> None:
        with self._lock:
            self._pending = None


# Process-wide store -- mirrors app/voice/tts.py's _edge_cooldown pattern
# (a module-level singleton, reset between tests via reset_confirmation_store()).
_store = ConfirmationStore()


def get_confirmation_store() -> ConfirmationStore:
    return _store


def reset_confirmation_store() -> None:
    """Test seam: drops any pending confirmation. Safe to call anytime."""
    _store.clear()


def audit_log_entry(
    command_name: str,
    permission: PermissionLevel,
    *,
    confirmed: bool,
    result: str,
    detail: str = "",
) -> None:
    """
    Writes one row to the audit_log table (see app/core/database.py's
    schema) -- the permanent record of a CONFIRM_REQUIRED/HIGH_RISK
    attempt, regardless of outcome. `result` is a short free-text
    status ("pending", "success", "failed", "cancelled", "superseded",
    "expired").
    """
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO audit_log (timestamp, tool_name, permission_level, confirmed, result, detail) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (_utcnow(), command_name, int(permission), int(confirmed), result, detail),
        )
