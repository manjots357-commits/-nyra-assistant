"""
Shared, thread-safe voice state for CYBER AI.

The dashboard polls this to drive the AI-core orb animation (section 17
of the master spec: STANDBY / LISTENING / THINKING / SPEAKING / ERROR).
A single process-wide instance is used because Phase 2 has exactly one
voice pipeline running at a time (no concurrent listens).
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from enum import Enum


class VoiceState(str, Enum):
    STANDBY = "STANDBY"
    IDLE = "STANDBY"
    LISTENING = "LISTENING"
    THINKING = "THINKING"
    SPEAKING = "SPEAKING"
    CONVERSATION = "CONVERSATION"
    ERROR = "ERROR"


@dataclass
class _VoiceStatus:
    state: VoiceState = VoiceState.STANDBY
    last_transcript: str = ""
    last_response: str = ""
    last_error: str = ""
    # Live "N seconds remaining" countdown while state == LISTENING —
    # driven by app.voice.microphone's on_progress callback, polled by
    # the dashboard (see /api/status) and printed by the CLI.
    listen_elapsed: float = 0.0
    listen_total: float = 0.0
    # Phase 3 Human Voice additions
    first_audio_latency: float = 0.0
    speaking_started_at: float = 0.0
    speaking_ended_at: float = 0.0
    interrupted: bool = False
    interruption_count: int = 0
    current_chunk: int = 0
    total_chunks: int = 0


class VoiceStateHolder:
    """Thread-safe holder — the recording/STT/TTS pipeline runs in a
    worker thread (see app.voice.pipeline), while the dashboard reads
    this from the FastAPI event loop thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._status = _VoiceStatus()

    def reset(self) -> None:
        with self._lock:
            self._status = _VoiceStatus()

    def set_state(self, state: VoiceState) -> None:
        with self._lock:
            self._status.state = state

    def set_result(self, transcript: str = "", response: str = "") -> None:
        with self._lock:
            if transcript:
                self._status.last_transcript = transcript
            if response:
                self._status.last_response = response

    def set_error(self, message: str) -> None:
        with self._lock:
            self._status.state = VoiceState.ERROR
            self._status.last_error = message

    def set_listen_progress(self, elapsed: float, total: float) -> None:
        with self._lock:
            self._status.listen_elapsed = elapsed
            self._status.listen_total = total

    def set_speaking_start(self, first_audio_latency: float = 0.0) -> None:
        import time
        with self._lock:
            self._status.state = VoiceState.SPEAKING
            self._status.first_audio_latency = round(first_audio_latency, 3)
            self._status.speaking_started_at = time.time()
            self._status.interrupted = False

    def set_speaking_end(self) -> None:
        import time
        with self._lock:
            self._status.speaking_ended_at = time.time()

    def set_interrupted(self) -> None:
        with self._lock:
            self._status.interrupted = True
            self._status.interruption_count += 1

    def set_chunk_progress(self, current: int, total: int) -> None:
        with self._lock:
            self._status.current_chunk = current
            self._status.total_chunks = total

    def snapshot(self) -> dict:
        with self._lock:
            remaining = max(0.0, self._status.listen_total - self._status.listen_elapsed)
            return {
                "state": self._status.state.value,
                "last_transcript": self._status.last_transcript,
                "last_response": self._status.last_response,
                "last_error": self._status.last_error,
                "listen_elapsed": round(self._status.listen_elapsed, 1),
                "listen_remaining": round(remaining, 1),
                "listen_total": self._status.listen_total,
                "first_audio_latency": self._status.first_audio_latency,
                "speaking_started_at": self._status.speaking_started_at,
                "speaking_ended_at": self._status.speaking_ended_at,
                "interrupted": self._status.interrupted,
                "interruption_count": self._status.interruption_count,
                "current_chunk": self._status.current_chunk,
                "total_chunks": self._status.total_chunks,
            }


# Process-wide singleton.
voice_state = VoiceStateHolder()
