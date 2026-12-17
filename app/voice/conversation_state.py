"""
Thread-safe live conversation state for Cyber's display.

Separate from app.voice.state.VoiceStateHolder (STANDBY/LISTENING/
THINKING/SPEAKING/ERROR -- "what is Cyber doing right now") and from
app.voice.wake_state.WakeWordStateHolder ("is the wake-word listener
running") because "what was actually said, by whom, in what order" is a
third, different question. Same established pattern as both of those:
a dataclass behind a lock, one process-wide singleton, snapshot() for
readers.

Written from the voice pipeline's worker thread (app.voice.pipeline,
app.voice.wake_service) and read from the FastAPI event-loop thread
(GET /api/status, GET /api/conversation). Every entry here comes from a
REAL event -- a real transcription, a real spoken response, a real
command dispatch, a real blocked/confirmation-required action. Nothing
in this module invents, simulates, or predicts state.

Deliberately NOT a memory system: this is the live display buffer for
the current session only, bounded to MAX_TURNS and dropped on reset().
Persistent user memory (app/memory/tools.py), episode/project knowledge
(app/knowledge/), and command/permission state (app/security/) each
stay exactly where they already are.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone

# Bounded so a long-running session can never grow this without limit.
# The display only ever shows the most recent turns anyway.
MAX_TURNS = 60

ROLE_USER = "user"
ROLE_CYBER = "cyber"

# task_status values -- all set only from real dispatch/result events.
TASK_IDLE = ""
TASK_RUNNING = "RUNNING"
TASK_DONE = "DONE"
TASK_BLOCKED = "BLOCKED"
TASK_FAILED = "FAILED"


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class _ConversationStatus:
    turns: list = field(default_factory=list)
    # The command/action Cyber is actually running right now, if any --
    # e.g. "open_chrome". Empty when nothing is executing.
    active_task: str = ""
    task_status: str = TASK_IDLE
    task_detail: str = ""
    # Set when an action was refused or needs explicit confirmation, so
    # the display can show that honestly instead of implying success.
    blocked_reason: str = ""
    started_at: str = ""


class ConversationStateHolder:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._status = _ConversationStatus()

    # ------------------------- turns -------------------------

    def _add_turn(self, role: str, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        with self._lock:
            if not self._status.started_at:
                self._status.started_at = _utcnow()
            self._status.turns.append({"role": role, "text": text, "at": _utcnow()})
            if len(self._status.turns) > MAX_TURNS:
                del self._status.turns[: len(self._status.turns) - MAX_TURNS]

    def add_user_turn(self, text: str) -> None:
        """One real transcription of what the user actually said."""
        self._add_turn(ROLE_USER, text)

    def add_cyber_turn(self, text: str) -> None:
        """One real response Cyber actually spoke."""
        self._add_turn(ROLE_CYBER, text)

    # ------------------------- task -------------------------

    def set_task_running(self, task: str, detail: str = "") -> None:
        with self._lock:
            self._status.active_task = task or ""
            self._status.task_status = TASK_RUNNING if task else TASK_IDLE
            self._status.task_detail = detail or ""
            self._status.blocked_reason = ""

    def set_task_done(self, task: str = "", detail: str = "") -> None:
        with self._lock:
            if task:
                self._status.active_task = task
            self._status.task_status = TASK_DONE
            if detail:
                self._status.task_detail = detail

    def set_task_failed(self, task: str = "", detail: str = "") -> None:
        with self._lock:
            if task:
                self._status.active_task = task
            self._status.task_status = TASK_FAILED
            if detail:
                self._status.task_detail = detail

    def set_blocked(self, reason: str, task: str = "") -> None:
        """An action was refused, or is waiting on explicit confirmation
        (app/security/confirmation.py). Never implies the action ran."""
        with self._lock:
            if task:
                self._status.active_task = task
            self._status.task_status = TASK_BLOCKED
            self._status.blocked_reason = (reason or "").strip()

    def clear_task(self) -> None:
        with self._lock:
            self._status.active_task = ""
            self._status.task_status = TASK_IDLE
            self._status.task_detail = ""
            self._status.blocked_reason = ""

    # ------------------------- read/reset -------------------------

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "turns": [dict(t) for t in self._status.turns],
                "turn_count": len(self._status.turns),
                "active_task": self._status.active_task,
                "task_status": self._status.task_status,
                "task_detail": self._status.task_detail,
                "blocked_reason": self._status.blocked_reason,
                "started_at": self._status.started_at,
            }

    def reset(self) -> None:
        with self._lock:
            self._status = _ConversationStatus()


# Process-wide singleton, mirroring app.voice.state.voice_state and
# app.voice.wake_state.wake_word_state.
conversation_state = ConversationStateHolder()
