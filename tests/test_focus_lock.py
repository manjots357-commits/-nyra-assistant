"""
Tests for Phase 1: Focus Lock (app/focus/monitor.py).

Everything here runs without pywin32, without a desktop, without threads
and without TTS -- the foreground-window reader and the speak function
are both injected, exactly as app/voice/wake_service.py's tests inject
record_fn/stt_provider/tts_provider.
"""
from __future__ import annotations

import pytest

from app.ai.orchestrator import find_command
from app.focus.monitor import (
    ALREADY_LOCKED_REPLY,
    DRIFT_GRACE_SECONDS,
    NOT_LOCKED_REPLY,
    FocusMonitor,
    FocusSession,
    _app_label,
    _normalize_title,
    run_focus_tick,
)


class FakeSpeak:
    def __init__(self) -> None:
        self.spoken: list[str] = []

    def __call__(self, text: str) -> None:
        self.spoken.append(text)


def _session(target="Spec - Google Docs - Google Chrome", minutes=30) -> FocusSession:
    return FocusSession(target_title=target, target_label=_app_label(target), minutes=minutes)


# ------------------------------------------------------------------ labels

def test_app_label_uses_last_title_segment():
    assert _app_label("Inbox (392) - Gmail - Google Chrome") == "Google Chrome"
    assert _app_label("monitor.py - cyber-laptop-agent - Visual Studio Code") == "Visual Studio Code"


def test_app_label_handles_empty_and_long_titles():
    assert _app_label("") == "kise hor window"
    assert _app_label("   ") == "kise hor window"
    assert len(_app_label("x" * 200)) <= 43


def test_normalize_title_is_case_and_space_insensitive():
    assert _normalize_title("  Google   Chrome ") == _normalize_title("google chrome")


# ------------------------------------------------------- drift accounting

def test_staying_on_target_never_drifts_or_speaks():
    s, speak = _session(), FakeSpeak()
    for _ in range(5):
        assert run_focus_tick(s, s.target_title, speak=speak) is True
    assert s.drifts == 0
    assert speak.spoken == []


def test_brief_switch_inside_grace_period_is_not_counted():
    """An alt-tab or a save dialog must not be scored as lost focus."""
    s, speak = _session(), FakeSpeak()
    run_focus_tick(s, "Notepad", speak=speak)      # drift starts
    run_focus_tick(s, "Notepad", speak=speak)      # still inside grace
    assert s.drifts == 0
    assert speak.spoken == []


def test_drift_past_grace_is_counted_once_and_called_out(monkeypatch):
    s, speak = _session(), FakeSpeak()
    run_focus_tick(s, "Instagram - Google Chrome", speak=speak)
    # Pretend the grace period has elapsed.
    s.drift_started_at -= DRIFT_GRACE_SECONDS + 1
    run_focus_tick(s, "Instagram - Google Chrome", speak=speak)
    run_focus_tick(s, "Instagram - Google Chrome", speak=speak)

    assert s.drifts == 1, "one continuous drift counts once, not once per tick"
    assert len(speak.spoken) == 1
    assert "Google Chrome" in speak.spoken[0]


def test_callout_is_punjabi_not_english():
    s, speak = _session(), FakeSpeak()
    run_focus_tick(s, "Instagram - Google Chrome", speak=speak)
    s.drift_started_at -= DRIFT_GRACE_SECONDS + 1
    run_focus_tick(s, "Instagram - Google Chrome", speak=speak)

    said = speak.spoken[0].lower()
    for english in ("you", "please", "back to work", "focus on"):
        assert english not in said


def test_returning_then_drifting_again_counts_two_drifts():
    s, speak = _session(), FakeSpeak()
    run_focus_tick(s, "Instagram - Google Chrome", speak=speak)
    s.drift_started_at -= DRIFT_GRACE_SECONDS + 1
    run_focus_tick(s, "Instagram - Google Chrome", speak=speak)

    run_focus_tick(s, s.target_title, speak=speak)  # back on task

    run_focus_tick(s, "YouTube - Google Chrome", speak=speak)
    s.drift_started_at -= DRIFT_GRACE_SECONDS + 1
    s.last_callout_at = 0.0
    run_focus_tick(s, "YouTube - Google Chrome", speak=speak)

    assert s.drifts == 2


def test_expired_timer_ends_the_session():
    s, speak = _session(minutes=1), FakeSpeak()
    s.started_at -= 61
    assert run_focus_tick(s, s.target_title, speak=speak) is False


def test_zero_minutes_means_no_time_limit():
    s, speak = _session(minutes=0), FakeSpeak()
    s.started_at -= 10_000
    assert run_focus_tick(s, s.target_title, speak=speak) is True


# --------------------------------------------------------- monitor API

def test_start_stop_status_round_trip():
    speak = FakeSpeak()
    m = FocusMonitor(title_fn=lambda: "Spec - Google Docs - Google Chrome", speak_fn=speak)

    assert m.status() == NOT_LOCKED_REPLY
    assert m.is_active() is False

    reply = m.start(minutes=25)
    assert "Google Chrome" in reply and "25" in reply
    assert m.is_active() is True

    assert "Google Chrome" in m.status()
    assert ALREADY_LOCKED_REPLY.format(app="Google Chrome") == m.start(minutes=5)

    stopped = m.stop()
    assert "0" in stopped  # zero drifts so far
    assert m.is_active() is False
    assert m.stop() == NOT_LOCKED_REPLY


def test_snapshot_shape_for_dashboard():
    m = FocusMonitor(title_fn=lambda: "Notes - Notepad", speak_fn=FakeSpeak())
    assert m.snapshot() == {"active": False, "target": "", "drifts": 0, "minutes": 0}
    m.start(minutes=30)
    snap = m.snapshot()
    assert snap["active"] is True
    assert snap["target"] == "Notepad"
    assert snap["limit_minutes"] == 30
    m.stop()


def test_missing_pywin32_does_not_raise(monkeypatch):
    """On a machine without pywin32 the title reads as empty, never an exception."""
    import builtins
    from app.focus import monitor as mod

    real_import = builtins.__import__

    def blocked(name, *a, **kw):
        if name == "win32gui":
            raise ImportError("no pywin32 here")
        return real_import(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", blocked)
    assert mod.get_foreground_title() == ""


# ------------------------------------------------------- voice commands

@pytest.mark.parametrize("phrase", [
    "focus mode on", "focus lock", "focus mode 30 minutes",
    "lock this tab", "lock on this screen", "dhyan lock", "focus kar",
])
def test_focus_start_phrases_route_to_focus_start(phrase):
    cmd, _ = find_command(phrase)
    assert cmd is not None and cmd.name == "focus_start", phrase


@pytest.mark.parametrize("phrase", [
    "focus off", "focus mode off", "stand down", "focus band kar", "focus stop",
])
def test_focus_stop_phrases_route_to_focus_stop(phrase):
    cmd, _ = find_command(phrase)
    assert cmd is not None and cmd.name == "focus_stop", phrase


@pytest.mark.parametrize("phrase", ["focus status", "kinne drift", "drift count"])
def test_focus_status_phrases_route_to_focus_status(phrase):
    cmd, _ = find_command(phrase)
    assert cmd is not None and cmd.name == "focus_status", phrase


def test_focus_commands_speak_their_full_reply_not_a_short_ack():
    """Focus replies carry real information, so they must not be reduced to 'Hanji Sir.'"""
    from app.ai.conversation import INFORMATIONAL_COMMANDS

    for name in ("focus_start", "focus_stop", "focus_status"):
        assert name in INFORMATIONAL_COMMANDS
