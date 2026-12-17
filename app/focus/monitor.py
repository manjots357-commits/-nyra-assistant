"""
Focus Lock (Phase 1) -- Cyber watches which window/tab is in front and
calls the user out, in Punjabi, when he drifts off the locked task.

Deliberately needs NO AI provider and NO network: the only signal is the
Windows foreground-window title, read through pywin32 (already a
dependency of this project -- see main.py's startup checks). That makes
this the one "JARVIS-style" feature that keeps working even when every
API key is out of credits.

Design mirrors app/voice/wake_service.py's WakeWordService: a process-wide
singleton owning one daemon thread, with start()/stop() both idempotent,
and the per-tick logic factored out as run_focus_tick() so it is directly
unit-testable without threads, timing, or a real desktop.
"""
from __future__ import annotations

import random
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.core.logging_setup import get_logger

logger = get_logger("focus.monitor")

# How often the background thread samples the foreground window.
POLL_SECONDS = 2.0

# A drift only counts once the user has been away from the locked window
# for this long -- stops an accidental alt-tab, a save dialog, or a
# notification toast from being scored as lost focus.
DRIFT_GRACE_SECONDS = 6.0

# Cyber never nags more often than this, however long the drift lasts.
CALLOUT_COOLDOWN_SECONDS = 45.0

# Spoken when the user drifts. Pure Majha Punjabi, matching
# app/ai/brain.py's CYBER_PERSONA register. "{app}" is filled with the
# window he drifted TO (already shortened by _app_label()).
DRIFT_CALLOUTS = (
    "Oye, {app} te ki kar reha? Kamm te wapas aa.",
    "Dhyan bhatak gya Sir. {app} baad vich vekh leyi.",
    "{app}? Changa sun, wapas us kamm te aa ja.",
    "Haanji, main vekh rahi aan. {app} chhad te kamm mukka.",
)

LOCK_REPLY = "Changa Sir, lock kar ditta: {app}. {minutes} minuttan da time laga ditta."
ALREADY_LOCKED_REPLY = "Focus pehla hi chalu aa Sir -- {app} te lockyaa hoya."
NOT_LOCKED_REPLY = "Focus abhi chalu hi nai Sir."
STOP_REPLY = "Focus band kar ditta Sir. {minutes} mint kamm kita, {drifts} vaar dhyan bhatkya."
STATUS_REPLY = "{app} te lockyaa hoya aan. {minutes} mint ho gaye, {drifts} vaar dhyan bhatkya."


def _now() -> float:
    return time.monotonic()


def _normalize_title(title: str) -> str:
    return " ".join((title or "").split()).strip().lower()


def _app_label(title: str) -> str:
    """
    Shortens a raw window title into something worth speaking aloud.

    Windows titles are usually "<document> - <app>" ("Inbox (392) -
    Gmail - Google Chrome"), and the part a person actually names is the
    LAST segment. Falls back to the whole title when there is no
    separator, and to a generic word when there is no title at all
    (some windows genuinely report an empty title).
    """
    cleaned = " ".join((title or "").split()).strip()
    if not cleaned:
        return "kise hor window"
    for sep in (" - ", " — ", " – ", " | "):
        if sep in cleaned:
            tail = cleaned.rsplit(sep, 1)[-1].strip()
            if tail:
                cleaned = tail
                break
    # Long page titles are unpleasant to hear read out in full.
    if len(cleaned) > 40:
        cleaned = cleaned[:40].rstrip() + "..."
    return cleaned


def get_foreground_title() -> str:
    """
    Current foreground window title, or "" when it cannot be read.

    pywin32 is imported lazily and every failure is swallowed: this must
    never be the reason Cyber's dashboard or voice loop falls over, and
    the same code has to stay importable on the Linux CI/test path where
    win32gui does not exist at all.
    """
    try:
        import win32gui  # type: ignore
    except Exception:
        return ""
    try:
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return ""
        return win32gui.GetWindowText(hwnd) or ""
    except Exception as exc:  # pragma: no cover - defensive
        logger.debug("Could not read foreground window: %s", exc)
        return ""


def _speak(text: str) -> None:
    """
    Speaks one callout through the EXISTING TTS provider -- never a new
    voice path. Silently skips if Cyber is already speaking or listening,
    so a focus nag can never talk over a conversation turn or get
    recorded into one.
    """
    try:
        from app.voice.state import VoiceState, voice_state

        state = voice_state.snapshot().get("state")
        if state in (VoiceState.SPEAKING.value, VoiceState.LISTENING.value):
            logger.debug("Skipping focus callout -- Cyber is busy (state=%s).", state)
            return
    except Exception:
        pass

    try:
        from app.voice.tts import get_tts_provider

        get_tts_provider().speak(text)
    except Exception as exc:
        logger.warning("Focus callout failed to speak: %s", exc)


@dataclass
class FocusSession:
    target_title: str
    target_label: str
    minutes: int
    started_at: float = field(default_factory=_now)
    started_iso: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    drifts: int = 0
    drift_started_at: float | None = None
    last_callout_at: float = 0.0
    counted_current_drift: bool = False

    def elapsed_minutes(self) -> int:
        return int((_now() - self.started_at) // 60)

    def expired(self) -> bool:
        return self.minutes > 0 and (_now() - self.started_at) >= self.minutes * 60


def run_focus_tick(session: FocusSession, current_title: str, *, speak=_speak) -> bool:
    """
    One sample of the foreground window against the locked target.

    Returns True while the session should stay active, False once its
    timer has run out. Pure and side-effect-light apart from `speak`,
    which tests replace with a fake -- exactly how
    app/voice/wake_service.py::run_wake_loop_iteration is testable.
    """
    on_target = _normalize_title(current_title) == _normalize_title(session.target_title)

    if on_target:
        # Back on task: forget the current drift so the next one is
        # graced (and counted) fresh.
        session.drift_started_at = None
        session.counted_current_drift = False
        return not session.expired()

    now = _now()
    if session.drift_started_at is None:
        session.drift_started_at = now
        return not session.expired()

    if (now - session.drift_started_at) < DRIFT_GRACE_SECONDS:
        return not session.expired()

    if not session.counted_current_drift:
        session.drifts += 1
        session.counted_current_drift = True
        logger.info(
            "Focus drift #%d: %r (locked on %r)",
            session.drifts, current_title, session.target_title,
        )

    if (now - session.last_callout_at) >= CALLOUT_COOLDOWN_SECONDS:
        session.last_callout_at = now
        speak(random.choice(DRIFT_CALLOUTS).format(app=_app_label(current_title)))

    return not session.expired()


class FocusMonitor:
    """Process-wide singleton, mirroring app.voice.wake_service.wake_word_service."""

    def __init__(self, title_fn=get_foreground_title, speak_fn=_speak):
        self._title_fn = title_fn
        self._speak_fn = speak_fn
        self._session: FocusSession | None = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()

    # -------------------------------------------------- public API

    def is_active(self) -> bool:
        with self._lock:
            return self._session is not None

    def start(self, minutes: int = 30) -> str:
        with self._lock:
            if self._session is not None:
                return ALREADY_LOCKED_REPLY.format(app=self._session.target_label)

            title = self._title_fn()
            label = _app_label(title)
            self._session = FocusSession(
                target_title=title, target_label=label, minutes=max(0, int(minutes))
            )
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run, daemon=True, name="focus-monitor"
            )
            self._thread.start()
            logger.info("Focus lock started on %r for %s minutes.", title, minutes)
            return LOCK_REPLY.format(app=label, minutes=max(0, int(minutes)))

    def stop(self) -> str:
        with self._lock:
            session = self._session
            if session is None:
                return NOT_LOCKED_REPLY
            self._stop_event.set()
            thread = self._thread
            self._session = None
            self._thread = None

        if thread is not None:
            thread.join(timeout=3.0)
        logger.info(
            "Focus lock stopped: %d minutes, %d drifts.",
            session.elapsed_minutes(), session.drifts,
        )
        return STOP_REPLY.format(minutes=session.elapsed_minutes(), drifts=session.drifts)

    def status(self) -> str:
        with self._lock:
            session = self._session
        if session is None:
            return NOT_LOCKED_REPLY
        return STATUS_REPLY.format(
            app=session.target_label,
            minutes=session.elapsed_minutes(),
            drifts=session.drifts,
        )

    def snapshot(self) -> dict:
        """State for the dashboard, same shape discipline as app.voice.state."""
        with self._lock:
            session = self._session
        if session is None:
            return {"active": False, "target": "", "drifts": 0, "minutes": 0}
        return {
            "active": True,
            "target": session.target_label,
            "target_title": session.target_title,
            "drifts": session.drifts,
            "minutes": session.elapsed_minutes(),
            "limit_minutes": session.minutes,
            "started_at": session.started_iso,
        }

    # -------------------------------------------------- internals

    def _run(self) -> None:
        while not self._stop_event.is_set():
            with self._lock:
                session = self._session
            if session is None:
                return
            try:
                still_active = run_focus_tick(
                    session, self._title_fn(), speak=self._speak_fn
                )
            except Exception as exc:  # pragma: no cover - safety net
                logger.exception("Focus monitor tick failed: %s", exc)
                still_active = True

            if not still_active:
                logger.info("Focus timer finished.")
                self._speak_fn(
                    STOP_REPLY.format(
                        minutes=session.elapsed_minutes(), drifts=session.drifts
                    )
                )
                with self._lock:
                    self._session = None
                    self._thread = None
                return

            self._stop_event.wait(POLL_SECONDS)


focus_monitor = FocusMonitor()
