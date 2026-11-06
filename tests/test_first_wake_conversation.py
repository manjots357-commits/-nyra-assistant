"""
First-wake conversational turn -- focused tests.

Root cause found and fixed (see app/voice/tts.py): LocalPyttsx3TTS.speak()
called pyttsx3.init() fresh on every invocation. pyttsx3's SAPI5 driver
on Windows has a well-documented limitation where a SECOND engine
created in the same process shortly after a first one (without it
being fully torn down) makes that second engine's runAndWait() return
immediately with NO audio -- no exception, nothing logged. Because the
first-wake greeting and the actual command response are two speak()
calls in the same wake cycle, this is exactly what silently ate the
reply after "Hey Manjot Singh, kive ho?" while the command itself
(e.g. "Open Chrome") still executed correctly. Fixed by caching a
single pyttsx3 engine (app.voice.tts._get_pyttsx3_engine()) instead of
re-initializing it every call -- see tests/test_pyttsx3_engine_cache.py
for that fix's own focused tests.

This file covers the SEPARATE, additive conversational-turn feature
built on top of that fix: app.voice.wake_service.run_first_wake_turn()
-- reuses record_audio/get_stt_provider()/get_tts_provider()/
app.voice.pipeline._build_response() (-> the existing, unmodified
app.ai.orchestrator.execute_command()) exactly as run_voice_test()
does; only the response-selection step is new (classify_post_greeting_
transcript()).

No real audio/STT/TTS/command execution happens in this file -- every
reaching path is faked.

Run with:
    pytest tests/test_first_wake_conversation.py -v
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.voice.state import VoiceState, voice_state  # noqa: E402
from app.voice.wake_service import (  # noqa: E402
    CONVERSATIONAL_REPLY,
    FIRST_WAKE_GREETING,
    LOW_SIGNAL_REPLY,
    FirstWakeGreeter,
    classify_post_greeting_transcript,
    run_first_wake_turn,
    run_wake_loop_iteration,
)


@pytest.fixture(autouse=True)
def _reset_voice_state():
    voice_state.set_state(VoiceState.STANDBY)
    FirstWakeGreeter.reset_process_state()
    yield
    voice_state.set_state(VoiceState.STANDBY)
    FirstWakeGreeter.reset_process_state()


class FakeRecordFn:
    """Matches record_audio's signature: (duration, device_index, on_progress)."""

    def __init__(self, audio=b"fake-audio"):
        self.audio = audio
        self.calls = 0

    def __call__(self, duration, device_index=None, on_progress=None):
        self.calls += 1
        if on_progress:
            on_progress(duration, duration)
        return self.audio


class FakeSTT:
    def __init__(self, transcript):
        self.transcript = transcript

    def transcribe(self, audio):
        return self.transcript


class FakeTTS:
    def __init__(self):
        self.spoken = []

    def speak(self, text):
        self.spoken.append(text)


class FakeCommandContext:
    """A minimal, duck-typed CommandContext with only open_chrome wired
    -- enough to prove whether Chrome actually gets "opened" (called)
    by a given transcript, without touching the real Windows launcher."""

    def __init__(self):
        self.opened_apps = []

    def open_application(self, name):
        self.opened_apps.append(name)


class FakeProvider:
    def __init__(self, detected=True):
        self.detected = detected

    def listen_once(self):
        return self.detected


# =====================================================================
# a) wake -> greeting (cross-check against run_wake_loop_iteration's
# dispatch, complementing test_first_wake_greeting.py)
# =====================================================================

def test_wake_triggers_greeting_and_first_wake_turn_not_normal_cycle():
    greeter = FirstWakeGreeter()
    turn_calls = []
    normal_calls = []

    result = run_wake_loop_iteration(
        FakeProvider(detected=True),
        run_test_fn=lambda device_index=None: normal_calls.append(1),
        greeter=greeter,
        first_wake_turn_fn=lambda device_index=None: turn_calls.append(1),
    )

    assert result is True
    assert turn_calls == [1]
    assert normal_calls == []  # the normal cycle is NOT used on the first, greeted wake


# =====================================================================
# b) greeting -> "I'm good" -> natural reply
# =====================================================================

@pytest.mark.parametrize("transcript", [
    "I am good", "I'm good", "I'm fine", "I am doing great", "I'm okay", "okay",
])
def test_conversational_response_after_greeting(transcript):
    tts = FakeTTS()
    run_first_wake_turn(
        record_fn=FakeRecordFn(),
        stt_provider=FakeSTT(transcript),
        tts_provider=tts,
        command_context=FakeCommandContext(),
    )
    assert tts.spoken == [CONVERSATIONAL_REPLY]
    assert CONVERSATIONAL_REPLY == "Changa laggya sun ke. Dass, ki karna?"


def test_conversational_reply_is_short_and_not_robotic():
    """No "Command received"/"How may I assist you?" boilerplate."""
    for forbidden in ("command received", "how may i assist", "processing"):
        assert forbidden not in CONVERSATIONAL_REPLY.lower()


# =====================================================================
# c) greeting -> real command -> command executes
# =====================================================================

def test_real_command_after_greeting_still_executes(monkeypatch):
    tts = FakeTTS()
    ctx = FakeCommandContext()
    monkeypatch.setattr("app.ai.orchestrator.default_context", lambda: ctx)

    run_first_wake_turn(
        record_fn=FakeRecordFn(),
        stt_provider=FakeSTT("Open Chrome"),
        tts_provider=tts,
        command_context=ctx,
    )

    assert ctx.opened_apps == ["chrome"]
    assert tts.spoken == ["Opening Chrome."]


def test_real_command_response_is_not_the_conversational_or_low_signal_reply():
    tts = FakeTTS()
    run_first_wake_turn(
        record_fn=FakeRecordFn(),
        stt_provider=FakeSTT("Open Chrome"),
        tts_provider=tts,
        command_context=FakeCommandContext(),
    )
    assert tts.spoken != [CONVERSATIONAL_REPLY]
    assert tts.spoken != [LOW_SIGNAL_REPLY]


# =====================================================================
# d/e) empty/garbled/low-confidence speech -> no unrelated action,
# Chrome specifically must NOT open
# =====================================================================

@pytest.mark.parametrize("transcript", [
    "", "Thank you.", "Thank you very much.", "yeah", "um", "Naira!", "Myra?",
])
def test_low_signal_speech_gets_repeat_reply_not_a_command(transcript):
    tts = FakeTTS()
    ctx = FakeCommandContext()
    run_first_wake_turn(
        record_fn=FakeRecordFn(),
        stt_provider=FakeSTT(transcript),
        tts_provider=tts,
        command_context=ctx,
    )
    assert tts.spoken == [LOW_SIGNAL_REPLY]
    assert LOW_SIGNAL_REPLY == "Maaf karin, samajh nai aayi. Fer to kehna?"
    assert ctx.opened_apps == []  # nothing was executed


@pytest.mark.parametrize("transcript", [
    "", "Thank you.", "yeah", "um", "just some background noise", "Naira!", "Myra?",
])
def test_chrome_never_opens_from_garbled_post_greeting_transcript(transcript):
    """The literal scenario from the live bug report: Chrome must never
    open just because the post-greeting transcript was noise."""
    ctx = FakeCommandContext()
    run_first_wake_turn(
        record_fn=FakeRecordFn(),
        stt_provider=FakeSTT(transcript),
        tts_provider=FakeTTS(),
        command_context=ctx,
    )
    assert "chrome" not in ctx.opened_apps


def test_classify_low_signal_never_reaches_command_matching():
    for t in ("", "Thank you.", "Naira!", "Myra?"):
        assert classify_post_greeting_transcript(t) == "low_signal"


def test_yes_no_are_never_classified_as_low_signal():
    """confirm_yes/confirm_no must still be reachable -- these are real,
    existing SAFE commands, not hallucination noise."""
    assert classify_post_greeting_transcript("yes") == "command"
    assert classify_post_greeting_transcript("no") == "command"


# =====================================================================
# f) second wake does not repeat the first-wake greeting (cross-check)
# =====================================================================

def test_second_wake_uses_normal_cycle_not_the_first_wake_turn():
    greeter = FirstWakeGreeter()
    turn_calls = []
    normal_calls = []

    run_wake_loop_iteration(
        FakeProvider(detected=True),
        run_test_fn=lambda device_index=None: normal_calls.append("normal"),
        greeter=greeter,
        first_wake_turn_fn=lambda device_index=None: turn_calls.append("turn"),
    )
    run_wake_loop_iteration(
        FakeProvider(detected=True),
        run_test_fn=lambda device_index=None: normal_calls.append("normal"),
        greeter=greeter,
        first_wake_turn_fn=lambda device_index=None: turn_calls.append("turn"),
    )

    assert turn_calls == ["turn"]  # only the first wake used the special turn
    assert normal_calls == ["normal"]  # the second wake used the normal cycle


def test_greeting_text_unchanged_by_this_feature():
    assert FIRST_WAKE_GREETING == "Hey Manjot Singh, kive ho?"


# =====================================================================
# g) all six wake words remain supported (cross-check against
# app.voice.wakeword -- this feature never touches wake-word matching)
# =====================================================================

@pytest.mark.parametrize("phrase", [
    "Nyra wake up", "nyra wake up", "naira wake up", "laira wake up", "ryder wake up", "myra wake up",
])
def test_all_six_wake_words_still_detected(phrase):
    from app.voice.wakeword import VARIANT_PHRASES, phrase_detected

    configured = ["nyra wake up"]
    assert phrase_detected(phrase, configured, VARIANT_PHRASES) is True


@pytest.mark.parametrize("phrase", [
    "Nyra", "Hey Nyra", "Cyber", "Hey Cyber", "verify my voice", "verify my",
])
def test_standalone_non_wake_words_rejected(phrase):
    from app.voice.wakeword import VARIANT_PHRASES, phrase_detected

    configured = ["nyra wake up"]
    assert phrase_detected(phrase, configured, VARIANT_PHRASES) is False


def test_wake_service_module_never_modifies_wakeword_matching():
    import inspect

    import app.voice.wake_service as wake_service_mod

    source = inspect.getsource(wake_service_mod)
    # Only ever READS from app.voice.wakeword (imports); never redefines
    # phrase_detected/_normalize/VARIANT_PHRASES.
    assert "def phrase_detected" not in source
    assert "def _normalize" not in source
    assert "VARIANT_PHRASES =" not in source


# =====================================================================
# State machine / voice_state transitions match run_voice_test()
# =====================================================================

def test_first_wake_turn_returns_to_standby_after_a_command():
    run_first_wake_turn(
        record_fn=FakeRecordFn(),
        stt_provider=FakeSTT("Open Chrome"),
        tts_provider=FakeTTS(),
        command_context=FakeCommandContext(),
    )
    assert voice_state.snapshot()["state"] == VoiceState.STANDBY.value


def test_first_wake_turn_returns_to_standby_after_low_signal():
    run_first_wake_turn(
        record_fn=FakeRecordFn(),
        stt_provider=FakeSTT(""),
        tts_provider=FakeTTS(),
        command_context=FakeCommandContext(),
    )
    assert voice_state.snapshot()["state"] == VoiceState.STANDBY.value


def test_first_wake_turn_never_raises_on_recording_error():
    from app.voice.errors import MicrophoneUnavailableError

    def _raise(duration, device_index=None, on_progress=None):
        raise MicrophoneUnavailableError("mic gone")

    # Must not raise -- matches run_voice_test()'s own "never crashes" contract.
    run_first_wake_turn(
        record_fn=_raise,
        stt_provider=FakeSTT("irrelevant"),
        tts_provider=FakeTTS(),
        command_context=FakeCommandContext(),
    )


# =====================================================================
# No new voice system / no unrelated security weakening
# =====================================================================

def test_first_wake_turn_reuses_the_existing_build_response():
    import inspect

    source = inspect.getsource(run_first_wake_turn)
    assert "_build_response(" in source
    assert "execute_command(" not in source  # goes through _build_response, not a duplicate call


def test_first_wake_turn_never_bypasses_confirmation_via_command_context():
    """A real command that requires confirmation (e.g. publish) must
    still require it -- this module never calls a handler directly."""
    import inspect

    source = inspect.getsource(run_first_wake_turn)
    for forbidden in ("resolve_pending_confirmation", ".handle(", "command.handle"):
        assert forbidden not in source


def test_no_shell_or_unsafe_execution_introduced():
    import inspect

    import app.voice.wake_service as wake_service_mod

    source = inspect.getsource(wake_service_mod)
    for forbidden in ("subprocess", "os.system(", "eval(", "exec(", "shell=True"):
        assert forbidden not in source
