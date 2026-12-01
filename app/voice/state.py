"""
Shared, thread-safe voice state for CYBER AI.

The dashboard polls this to drive the AI-core orb animation (section 17
of the master spec: STANDBY / LISTENING / THINKING / SPEAKING / ERROR).
A single process-wide instance is used because Phase 2 has exactly one
voice pipeline running at a time (no concurrent listens).
"""
from __future__ import annotations

import threading
import time
from contextlib import contextmanager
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


# A failed voice turn shows ERROR briefly, then the orb settles back to
# STANDBY on its own (last_error is kept) so one failure never leaves
# the HUD stuck in a red error state until the next turn.
ERROR_HOLD_SECONDS = 6.0


@dataclass
class _VoiceStatus:
    state: VoiceState = VoiceState.STANDBY
    last_transcript: str = ""
    last_response: str = ""
    # Wall-clock time (epoch s) and counter of the last reply, so the HUD
    # bubble can tell a new reply from an old one even with the same text.
    last_response_at: float = 0.0
    response_seq: int = 0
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
    error_at: float = 0.0
    state_changed_at: float = 0.0


class VoiceStateHolder:
    """Thread-safe holder — the recording/STT/TTS pipeline runs in a
    worker thread (see app.voice.pipeline), while the dashboard reads
    this from the FastAPI event loop thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._status = _VoiceStatus()
        self._playback: tuple[object, float, float, tuple[float, ...]] | None = None

    @contextmanager
    def track_playback(self, samples, sample_rate: int):
        """Publish the audio volume envelope only while the player runs."""
        import numpy as np

        frame_size = max(1, round(sample_rate * 0.035))
        # SoundFile provides frames by channel. Average power across channels.
        power = np.square(samples).mean(axis=1)
        offsets = np.arange(0, len(power), frame_size)
        lengths = np.minimum(frame_size, len(power) - offsets)
        rms = np.sqrt(np.add.reduceat(power, offsets) / lengths)
        reference = max(0.025, float(rms.max(initial=0)) * 0.7)
        levels = tuple(np.round(np.clip((rms / reference - 0.055) / 0.945, 0, 1), 2))
        playback_id = object()
        with self._lock:
            self._playback = (playback_id, time.monotonic(), sample_rate / frame_size, levels)
        try:
            yield
        finally:
            with self._lock:
                if self._playback and self._playback[0] is playback_id:
                    self._playback = None

    def playback_level(self) -> float:
        with self._lock:
            if self._playback is None:
                return 0.0
            _, started, frames_per_second, levels = self._playback
            index = int((time.monotonic() - started) * frames_per_second)
            return float(levels[index]) if index < len(levels) else 0.0

    def reset(self) -> None:
        with self._lock:
            self._status = _VoiceStatus()
            self._playback = None

    def set_state(self, state: VoiceState) -> None:
        with self._lock:
            self._status.state = state
            self._status.state_changed_at = time.monotonic()

    def state_age(self) -> float:
        """Seconds since the last set_state() call (0 if never set)."""
        with self._lock:
            if not self._status.state_changed_at:
                return 0.0
            return time.monotonic() - self._status.state_changed_at

    def set_result(self, transcript: str = "", response: str = "") -> None:
        with self._lock:
            if transcript:
                self._status.last_transcript = transcript
            if response:
                self._status.last_response = response
                self._status.last_response_at = time.time()
                self._status.response_seq += 1

    def set_error(self, message: str) -> None:
        with self._lock:
            self._status.state = VoiceState.ERROR
            self._status.last_error = message
            self._status.error_at = time.monotonic()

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
            self._playback = None
            self._status.interrupted = True
            self._status.interruption_count += 1

    def set_chunk_progress(self, current: int, total: int) -> None:
        with self._lock:
            self._status.current_chunk = current
            self._status.total_chunks = total

    def snapshot(self) -> dict:
        with self._lock:
            if (
                self._status.state == VoiceState.ERROR
                and time.monotonic() - self._status.error_at > ERROR_HOLD_SECONDS
            ):
                self._status.state = VoiceState.STANDBY
            remaining = max(0.0, self._status.listen_total - self._status.listen_elapsed)
            return {
                "state": self._status.state.value,
                "last_transcript": self._status.last_transcript,
                "last_response": self._status.last_response,
                "last_response_at": self._status.last_response_at,
                "response_seq": self._status.response_seq,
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
