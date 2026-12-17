"""
Hands-free continuous conversation mode:
- after a reply the session stays open (no click / wake phrase needed),
- silence inside the timeout window just listens again (no nagging),
- silence past CONTINUOUS_LISTEN_TIMEOUT_SECONDS -> STANDBY,
- "Cyber standby" / "Cyber so jao" / "listening band karo" -> STANDBY,
- the runtime toggle OFF restores the old behaviour.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app.voice.wake_service as ws
import app.voice.wakeword as ww
from app.ai.conversation import ConversationSession, reset_conversation_session
from app.voice.state import VoiceState, voice_state
from app.voice.wakeword import is_continuous_mode, is_standby_command, set_continuous_mode


@pytest.fixture(autouse=True)
def _reset_state():
    reset_conversation_session()
    ws.FirstWakeGreeter.reset_process_state()
    voice_state.reset()
    ww._continuous_mode = None
    quiet = ww._quiet_mode
    yield
    ww._continuous_mode = None
    ww._quiet_mode = quiet  # "cyber sleep" turns enter quiet mode globally
    reset_conversation_session()
    ws.FirstWakeGreeter.reset_process_state()
    voice_state.reset()


class FakeSTT:
    def __init__(self, transcript=""):
        self.transcript = transcript

    def transcribe(self, audio, initial_prompt=None):
        return self.transcript


class FakeTTS:
    def __init__(self):
        self.spoken = []

    def speak(self, text):
        self.spoken.append(text)


class FakeCtx:
    def __init__(self):
        self.opened_apps = []
        self.opened_urls = []

    def open_application(self, name):
        self.opened_apps.append(name)

    def open_url(self, url):
        self.opened_urls.append(url)


def _record(duration, device_index=None, on_progress=None):
    return b"fake-audio"


def _record_silence(duration, device_index=None, on_progress=None):
    raise ws.NoSpeechDetectedError("silence")


def _turn(transcript, session, tts=None, ctx=None, record_fn=_record):
    tts = tts or FakeTTS()
    ctx = ctx or FakeCtx()
    still = ws.run_conversation_turn(
        record_fn=record_fn,
        stt_provider=FakeSTT(transcript),
        tts_provider=tts,
        command_context=ctx,
        session=session,
    )
    return still, tts, ctx


def _continuous_session():
    session = ConversationSession()
    session.start(continuous=True)
    return session


# ---------------------------------------------------------------- config

def test_continuous_mode_defaults_on():
    assert is_continuous_mode() is True
    assert ws.settings.continuous_listen_timeout_seconds >= 5.0


def test_runtime_toggle():
    set_continuous_mode(False)
    assert is_continuous_mode() is False
    set_continuous_mode(True)
    assert is_continuous_mode() is True


# ---------------------------------------------------------------- sleep phrases

@pytest.mark.parametrize("phrase", [
    "Cyber standby",
    "cyber sleep",
    "Cyber so jao",
    "cyber go to sleep",
    "listening band karo",
    "standby",
    "go to sleep",
])
def test_sleep_phrases_are_standby_commands(phrase):
    assert is_standby_command(phrase) is True


@pytest.mark.parametrize("phrase", ["open chrome", "so what is the time", "time kinna hoya"])
def test_normal_commands_are_not_standby(phrase):
    assert is_standby_command(phrase) is False


# ---------------------------------------------------------------- session flow

def test_session_stays_active_after_command_reply():
    session = _continuous_session()
    still, _, ctx = _turn("open chrome", session)
    assert still is True
    assert session.is_active()
    assert ctx.opened_apps == ["chrome"]
    # second back-to-back command, still no wake phrase
    still2, _, ctx2 = _turn("open notepad", session)
    assert still2 is True
    assert session.is_active()


def test_silence_within_window_listens_again_quietly():
    session = _continuous_session()
    still, tts, _ = _turn("", session, record_fn=_record_silence)
    assert still is True
    assert session.is_active()
    assert tts.spoken == []
    assert voice_state.snapshot()["state"] == VoiceState.CONVERSATION.value


def test_silence_past_timeout_returns_to_standby():
    session = _continuous_session()
    session.last_heard_at = time.monotonic() - (ws.settings.continuous_listen_timeout_seconds + 5)
    still, tts, _ = _turn("", session, record_fn=_record_silence)
    assert still is False
    assert not session.is_active()
    assert voice_state.snapshot()["state"] == VoiceState.STANDBY.value


def test_command_resets_silence_timer():
    session = _continuous_session()
    session.last_heard_at = time.monotonic() - 30
    _turn("open chrome", session)
    assert session.silence_seconds() < 5


@pytest.mark.parametrize("phrase", ["Cyber standby", "cyber so jao", "listening band karo"])
def test_sleep_phrase_ends_continuous_session(phrase):
    session = _continuous_session()
    still, _, _ = _turn(phrase, session)
    assert still is False
    assert not session.is_active()
    assert voice_state.snapshot()["state"] == VoiceState.STANDBY.value


def test_toggle_off_restores_old_behaviour():
    set_continuous_mode(False)
    session = _continuous_session()  # flag set, but mode OFF -> not hands-free
    assert ws._continuous_active(session) is False
    still, tts, _ = _turn("", session, record_fn=_record_silence)
    # old behaviour: silence is handled by the ambiguity path, not the quiet re-listen
    assert ws._continuous_active(session) is False


# ---------------------------------------------------------------- UI Talk path

def test_begin_continuous_session_starts_hands_free():
    session = ConversationSession()
    voice_state.set_state(VoiceState.STANDBY)
    assert ws.begin_continuous_session(session) is True
    assert session.is_active()
    assert session.continuous is True
    assert voice_state.snapshot()["state"] == VoiceState.CONVERSATION.value


def test_begin_continuous_session_noop_when_off():
    set_continuous_mode(False)
    session = ConversationSession()
    assert ws.begin_continuous_session(session) is False
    assert not session.is_active()


def test_wake_loop_runs_conversation_turn_for_continuous_session(monkeypatch):
    import app.voice.speaker_verify as sv

    monkeypatch.setattr(sv, "is_boot_unlocked", lambda: True)
    session = _continuous_session()
    voice_state.set_state(VoiceState.CONVERSATION)
    calls = []

    def fake_turn(**kwargs):
        calls.append(kwargs)
        return True

    monkeypatch.setattr(ws, "run_conversation_turn", fake_turn)

    class Provider:
        def listen_once(self, *a, **k):
            raise AssertionError("wake word listening should not run in a continuous session")

    ws.run_wake_loop_iteration(Provider(), session=session)
    assert calls, "continuous session should go straight to a conversation turn"


# --- Back in STANDBY the wake mic must hear the user *now* ---------------

def _fake_wake_buffer(n_blocks: int):
    import numpy as np
    from app.voice.microphone import WakeAudioBuffer

    buf = WakeAudioBuffer(device_index=None)
    buf._stream = object()          # pretend the stream is open
    buf._rate = 16000
    buf._block_size = 1600          # 100 ms blocks
    for i in range(n_blocks):       # block i is filled with value i
        buf._blocks.append(np.full((1600, 1), 0.01 * (i + 1), dtype=np.float32))
    return buf


def test_wake_buffer_reads_in_order_when_caught_up():
    buf = _fake_wake_buffer(25)
    audio = buf.read(2.0)
    assert len(audio) == 32000
    assert buf.dropped_backlog is False
    assert abs(float(audio[0]) - 0.01) < 1e-6          # oldest block first
    assert len(buf._blocks) == 5


def test_wake_buffer_skips_stale_backlog_to_freshest_audio():
    buf = _fake_wake_buffer(80)                         # 8 s queued (slow STT)
    audio = buf.read(2.0)
    assert buf.dropped_backlog is True
    assert len(audio) == 36 * 1600                      # 2 s window + 1.6 s overlap
    assert abs(float(audio[-1]) - 0.80) < 1e-6          # ends at the newest block
    assert len(buf._blocks) == 0


def test_wake_provider_drops_overlap_after_backlog_skip(monkeypatch):
    import numpy as np
    import app.voice.speaker_verify as sv

    class Capture:
        dropped_backlog = True

        def read(self, duration):
            return np.full(int(16000 * duration), 0.05, dtype=np.float32)

        def close(self):
            pass

    seen = []

    class STT:
        def transcribe(self, audio):
            seen.append(len(audio))
            return "some video talk"

    monkeypatch.setattr(sv, "is_boot_unlocked", lambda: False)
    p = ww.WhisperWakeWordProvider(stt_provider=STT(), phrases=["cyber wake up"],
                                   variant_phrases=[], chunk_seconds=2.0)
    p._capture = Capture()
    p._previous_chunk = np.zeros(32000, dtype=np.float32)
    assert p.listen_once() is False
    assert seen == [32000], "stale previous chunk must not be stitched onto fresh audio"


# --- Zero-click hands-free: keep listening, and wake again after STANDBY ----

def test_five_second_no_speech_keeps_listening_well_inside_idle_window(monkeypatch):
    # 60 s of silence was past the old 45 s default; with the 120 s default
    # a 5 s "no speech" timeout must still keep the session awake.
    import dataclasses

    monkeypatch.setattr(ws, "settings", dataclasses.replace(ws.settings, continuous_listen_timeout_seconds=120.0))
    session = _continuous_session()
    session.last_heard_at = time.monotonic() - 60
    for _ in range(3):  # several back-to-back 5 s timeouts
        still, tts, _ = _turn("", session, record_fn=_record_silence)
        assert still is True
        assert tts.spoken == []
    assert session.is_active()
    assert voice_state.snapshot()["state"] == VoiceState.CONVERSATION.value


def test_default_idle_timeout_is_fifteen_minutes(monkeypatch):
    from app.core.config import Settings

    monkeypatch.delenv("CONTINUOUS_LISTEN_TIMEOUT_SECONDS", raising=False)
    assert Settings().continuous_listen_timeout_seconds == 900.0


@pytest.mark.parametrize("raw,expected", [("0", 0.0), ("-1", 0.0), ("2", 5.0), ("1800", 1800.0), ("junk", 900.0)])
def test_idle_timeout_env_parsing(monkeypatch, raw, expected):
    from app.core.config import Settings

    monkeypatch.setenv("CONTINUOUS_LISTEN_TIMEOUT_SECONDS", raw)
    assert Settings().continuous_listen_timeout_seconds == expected


def _many_silences(session, n=6):
    for _ in range(n):  # back-to-back 5 s mic timeouts, some with noise-only STT
        still, tts, _ = _turn("", session, record_fn=_record_silence)
        assert still is True and tts.spoken == []
        still, tts, _ = _turn("hmm", session)
        assert still is True and tts.spoken == []


@pytest.mark.parametrize("minutes", [5, 10, 14])
def test_default_timeout_survives_long_silence_without_rewake(monkeypatch, minutes):
    import dataclasses

    monkeypatch.setattr(ws, "settings", dataclasses.replace(ws.settings, continuous_listen_timeout_seconds=900.0))
    session = _continuous_session()
    session.last_heard_at = time.monotonic() - minutes * 60
    _many_silences(session)
    assert session.is_active() and session.consecutive_ambiguous == 0
    assert voice_state.snapshot()["state"] == VoiceState.CONVERSATION.value
    # Next real command is handled straight away -- no "Cyber wake up" needed.
    still, _, ctx = _turn("open chrome", session)
    assert still is True and session.is_active()
    assert session.silence_seconds() < 5


def test_zero_timeout_never_drops_to_standby(monkeypatch):
    import dataclasses

    monkeypatch.setattr(ws, "settings", dataclasses.replace(ws.settings, continuous_listen_timeout_seconds=0.0))
    session = _continuous_session()
    session.last_heard_at = time.monotonic() - 3 * 60 * 60  # 3 hours of silence
    _many_silences(session)
    assert session.is_active()
    assert voice_state.snapshot()["state"] == VoiceState.CONVERSATION.value
    still, _, _ = _turn("cyber sleep", session)  # only an explicit sleep ends it
    assert still is False and not session.is_active()
    assert voice_state.snapshot()["state"] == VoiceState.STANDBY.value


def test_wake_up_session_stays_awake_after_long_silence(monkeypatch):
    import dataclasses

    monkeypatch.setattr(ws, "settings", dataclasses.replace(ws.settings, continuous_listen_timeout_seconds=900.0))
    session = ConversationSession()
    still, _, _ = _turn("cyber wake up", session)
    assert still is True and session.stay_awake and session.continuous
    session.last_heard_at = time.monotonic() - 10 * 60
    _many_silences(session, n=3)
    assert session.is_active() and session.stay_awake


@pytest.mark.parametrize("phrase", ["cyber stop", "Cyber sleep", "cyber standby"])
def test_cyber_stop_and_sleep_end_hands_free_session(phrase):
    session = _continuous_session()
    still, _, _ = _turn(phrase, session)
    assert still is False
    assert not session.is_active()
    assert voice_state.snapshot()["state"] == VoiceState.STANDBY.value


def test_bare_stop_does_not_end_hands_free_session():
    session = _continuous_session()
    still, _, _ = _turn("stop", session)
    assert still is True
    assert session.is_active()


def _standby_after_sleep():
    session = _continuous_session()
    _turn("cyber sleep", session)
    assert voice_state.snapshot()["state"] == VoiceState.STANDBY.value
    assert not session.is_active()
    return session


class _WakeProvider:
    def __init__(self, transcript="cyber wake up"):
        self.transcript = transcript
        self.calls = 0
        self.last_audio = b"wake-audio"

    def listen_once(self, *a, **k):
        self.calls += 1
        return True, self.transcript


def test_wake_phrase_after_standby_hands_off_without_ui_click():
    session = _standby_after_sleep()
    turns = []
    provider = _WakeProvider()
    ws.run_wake_loop_iteration(
        provider,
        session=session,
        device_index=1,
        conversation_turn_fn=lambda **kw: turns.append(kw) or True,
    )
    assert provider.calls == 1, "wake mic must listen straight away in STANDBY"
    assert turns and turns[0]["device_index"] == 1, "turn must use the configured mic"


def test_stuck_busy_state_is_recovered_so_wake_loop_resumes(monkeypatch):
    session = _standby_after_sleep()
    voice_state.set_state(VoiceState.THINKING)  # left behind by a dead turn
    provider = _WakeProvider()
    turns = []

    def iterate():
        return ws.run_wake_loop_iteration(
            provider, session=session, conversation_turn_fn=lambda **kw: turns.append(kw) or True,
        )

    # Fresh THINKING is a real turn in progress: leave it alone.
    assert ws.recover_stale_voice_state(session) is False
    iterate()
    assert provider.calls == 0

    monkeypatch.setattr(ws, "STALE_BUSY_STATE_SECONDS", 0.0)
    assert ws.recover_stale_voice_state(session) is True
    assert voice_state.snapshot()["state"] == VoiceState.STANDBY.value
    iterate()
    assert provider.calls == 1 and turns


def test_wake_provider_uses_configured_mic(monkeypatch):
    import dataclasses

    monkeypatch.setattr(ww, "settings", dataclasses.replace(ww.settings, wake_word_engine="whisper"))
    monkeypatch.setattr(ww, "resolve_device_index", lambda interactive: 1)
    provider = ww.get_wake_word_provider()
    assert provider._capture.device_index == 1
