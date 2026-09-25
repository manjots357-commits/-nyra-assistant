"""
Thread-safe state for the Phase 3 wake-word background listener.

Separate from app.voice.state.VoiceStateHolder (STANDBY/LISTENING/...)
because "is the wake-word listener running" and "what is CYBER AI doing
right now" are different questions — the wake-word listener stays
enabled the whole time CYBER AI cycles through STANDBY -> LISTENING ->
THINKING -> SPEAKING -> STANDBY for a single command.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass


@dataclass
class _WakeWordStatus:
    enabled: bool = False
    engine: str = ""
    last_detected_at: str = ""
    last_error: str = ""


class WakeWordStateHolder:
    """Written from the background listener thread (app.voice.wake_service),
    read from the FastAPI event-loop thread (GET /api/status)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._status = _WakeWordStatus()

    def set_enabled(self, enabled: bool, engine: str = "") -> None:
        with self._lock:
            self._status.enabled = enabled
            if engine:
                self._status.engine = engine

    def set_detected(self, when_iso: str) -> None:
        with self._lock:
            self._status.last_detected_at = when_iso

    def set_error(self, message: str) -> None:
        with self._lock:
            self._status.last_error = message

    def clear_error(self) -> None:
        with self._lock:
            self._status.last_error = ""

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "enabled": self._status.enabled,
                "engine": self._status.engine,
                "last_detected_at": self._status.last_detected_at,
                "last_error": self._status.last_error,
            }


# Process-wide singleton, mirroring app.voice.state.voice_state.
wake_word_state = WakeWordStateHolder()
