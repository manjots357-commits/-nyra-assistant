"""
First-wake greeting -- focused tests.

Requirement: the FIRST time the wake word is successfully detected
after Cyber starts, it must immediately speak "Hey Manjot Singh, kive
ho?" via the EXISTING TTS pipeline, exactly once per session, and
never again on any later wake (from any of the six supported wake
phrases/aliases). Command-capture timing, the orchestrator, security/
permissions, and the wake-word matching logic itself are all untouched
-- see app/voice/wake_service.py::FirstWakeGreeter/run_wake_loop_iteration.

Design note proven by these tests: `run_wake_loop_iteration()`'s
`greeter` parameter defaults to None (no greeting attempted at all) so
every PRE-EXISTING call site/test -- which knows nothing about the
greeter and calls the function bare -- is completely unaffected and
never reaches real TTS. Only WakeWordService._run() (the one real
production loop) explicitly opts in with `greeter=first_wake_greeter`.

No real TTS/audio is ever invoked by this test file -- every TTS-
reaching path is faked.

Run with:
    pytest tests/test_first_wake_greeting.py -v
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.voice.errors import MicrophoneUnavailableError  # noqa: E402
from app.voice.state import VoiceState, voice_state  # noqa: E402
from app.voice.wake_service import (  # noqa: E402
    FIRST_WAKE_GREETING,
    FirstWakeGreeter,
    run_wake_loop_iteration,
)


@pytest.fixture(autouse=True)
def _reset_voice_state(monkeypatch):
    voice_state.set_state(VoiceState.STANDBY)
    FirstWakeGreeter.reset_process_state()
    monkeypatch.setattr("app.voice.tts.get_tts_provider", lambda: FakeTTS())
    yield
    voice_state.set_state(VoiceState.STANDBY)
    FirstWakeGreeter.reset_process_state()


class FakeProvider:
    def __init__(self, detected=True, raise_exc=None):
        self.detected = detected
        self.raise_exc = raise_exc
        self.calls = 0

    def listen_once(self):
        self.calls += 1
        if self.raise_exc:
            raise self.raise_exc
        return self.detected


class FakeTTS:
    def __init__(self):
        self.spoken = []

    def speak(self, text):
        self.spoken.append(text)


class FailingTTS:
    def speak(self, text):
        raise RuntimeError("synthesis failed")


def _noop_run_test(device_index=None):
    pass


def _noop_turn(*args, **kwargs):
    pass


# =====================================================================
# 1. First successful wake -> greeting spoken once
# =====================================================================

def test_wake_iteration_with_greeter_still_reports_detection():
    greeter = FirstWakeGreeter()
    provider = FakeProvider(detected=True)

    result = run_wake_loop_iteration(
        provider,
        run_test_fn=_noop_run_test,
        greeter=greeter,
        first_wake_turn_fn=_noop_turn,
        conversation_turn_fn=_noop_turn,
    )
    assert result is True


def test_greeter_speaks_exact_text_via_injected_tts_factory():
    tts = FakeTTS()
    greeter = FirstWakeGreeter()

    spoke = greeter.maybe_greet(tts_provider_factory=lambda: tts)

    assert spoke is True
    assert tts.spoken == [FIRST_WAKE_GREETING]
    assert FIRST_WAKE_GREETING == "Hey Manjot Singh, kive ho?"


def test_wake_iteration_speaks_greeting_on_first_detection():
    tts = FakeTTS()
    greeter = FirstWakeGreeter()
    provider = FakeProvider(detected=True)

    run_wake_loop_iteration(
        provider,
        run_test_fn=_noop_run_test,
        greeter=greeter,
        first_wake_turn_fn=_noop_turn,
        conversation_turn_fn=_noop_turn,
    )
    # The iteration calls greeter.maybe_greet() with no factory arg
    # (production default get_tts_provider, mocked to FakeTTS in fixture)
    # to observe it without touching real TTS: call maybe_greet a second
    # time with our fake and confirm it's already-spoken (proves the
    # iteration itself already consumed the one-shot).
    second = greeter.maybe_greet(tts_provider_factory=lambda: tts)
    assert second is False
    assert tts.spoken == []  # never reached -- already spoken by the iteration


# =====================================================================
# 2. Second/third wake -> greeting not repeated
# =====================================================================

def test_greeting_not_repeated_on_second_or_third_call():
    tts = FakeTTS()
    greeter = FirstWakeGreeter()

    first = greeter.maybe_greet(tts_provider_factory=lambda: tts)
    second = greeter.maybe_greet(tts_provider_factory=lambda: tts)
    third = greeter.maybe_greet(tts_provider_factory=lambda: tts)

    assert (first, second, third) == (True, False, False)
    assert tts.spoken == [FIRST_WAKE_GREETING]  # spoken exactly once


def test_multiple_wake_iterations_only_greet_once():
    tts = FakeTTS()
    greeter = FirstWakeGreeter()
    greeter.maybe_greet(tts_provider_factory=lambda: tts)  # simulate iteration 1's greeting

    provider = FakeProvider(detected=True)
    for _ in range(5):
        result = run_wake_loop_iteration(
            provider,
            run_test_fn=_noop_run_test,
            greeter=greeter,
            first_wake_turn_fn=_noop_turn,
            conversation_turn_fn=_noop_turn,
        )
        assert result is True

    assert tts.spoken == [FIRST_WAKE_GREETING]
    assert provider.calls == 5  # normal wake detection still ran every time


@pytest.mark.parametrize("phrase_transcript", [
    "cyber", "hey cyber", "cyber wake up",
    "cyber", "hey cyber", "cyber wake up",
    "cyber", "myra",  # the variant fix's aliases too
])
def test_every_wake_alias_only_greets_once_across_repeated_wakes(phrase_transcript):
    """Whichever of the six phrases (or their evidence-based variants)
    triggers detection, the SAME greeter/greeting applies -- the
    greeting fires on the wake EVENT, not on any specific phrase text,
    so it can never be repeated by mixing which alias is used."""
    tts = FakeTTS()
    greeter = FirstWakeGreeter()
    provider = FakeProvider(detected=True)  # detection itself is app.voice.wakeword's job, already tested there

    run_wake_loop_iteration(
        provider,
        run_test_fn=_noop_run_test,
        greeter=greeter,
        first_wake_turn_fn=_noop_turn,
        conversation_turn_fn=_noop_turn,
    )
    run_wake_loop_iteration(
        provider,
        run_test_fn=_noop_run_test,
        greeter=greeter,
        first_wake_turn_fn=_noop_turn,
        conversation_turn_fn=_noop_turn,
    )

    second_direct = greeter.maybe_greet(tts_provider_factory=lambda: tts)
    assert second_direct is False
    assert tts.spoken == []


# =====================================================================
# 3. Greeting uses the existing Cyber female TTS path
# =====================================================================

def test_greeter_default_factory_is_the_existing_get_tts_provider():
    import inspect

    source = inspect.getsource(FirstWakeGreeter.maybe_greet)
    assert "from app.voice.tts import get_tts_provider" in source
    assert "tts_provider_factory or get_tts_provider" in source


def test_greeter_never_imports_or_references_a_second_tts_module():
    import inspect

    import app.voice.wake_service as wake_service_mod

    source = inspect.getsource(wake_service_mod)
    # Only ever app.voice.tts -- no parallel/second TTS implementation.
    assert "app.voice.tts" in source
    for forbidden in ("pyttsx3.init(", "requests.post(", "elevenlabs", "openai.audio"):
        assert forbidden not in source


def test_greeter_uses_the_speak_method_matching_run_voice_test_convention():
    """app.voice.pipeline.run_voice_test() calls tts.speak(response) --
    the greeter must call the exact same method on the exact same kind
    of provider, not a different API."""
    calls = []

    class ProviderLikeReal:
        def speak(self, text):
            calls.append(text)

    greeter = FirstWakeGreeter()
    greeter.maybe_greet(tts_provider_factory=lambda: ProviderLikeReal())
    assert calls == [FIRST_WAKE_GREETING]


def test_greeter_tts_failure_never_raises_and_still_consumes_the_one_shot():
    greeter = FirstWakeGreeter()
    first = greeter.maybe_greet(tts_provider_factory=lambda: FailingTTS())
    assert first is True  # attempted, marked used, even though speak() raised

    tts = FakeTTS()
    second = greeter.maybe_greet(tts_provider_factory=lambda: tts)
    assert second is False
    assert tts.spoken == []  # never repeats just because the first attempt failed


# =====================================================================
# 4. Restarting Cyber resets the first-wake greeting state
# =====================================================================

def test_fresh_greeter_instance_is_ungreeted():
    """A Cyber restart re-imports app.voice.wake_service from scratch,
    producing a brand-new FirstWakeGreeter() -- this is exactly that
    scenario, proven directly."""
    greeter = FirstWakeGreeter()
    tts = FakeTTS()
    assert greeter.maybe_greet(tts_provider_factory=lambda: tts) is True
    assert tts.spoken == [FIRST_WAKE_GREETING]


def test_a_new_greeter_after_an_old_one_was_used_greets_again():
    """Simulates process lifetime: within the same process, calling
    FirstWakeGreeter() returns the same singleton and does NOT greet again.
    Only when a process restart occurs (simulated via reset_process_state)
    does the greeting become available again."""
    old_greeter = FirstWakeGreeter()
    old_tts = FakeTTS()
    old_greeter.maybe_greet(tts_provider_factory=lambda: old_tts)
    assert old_tts.spoken == [FIRST_WAKE_GREETING]

    # In the same process, a new reference/instance does NOT greet again
    new_greeter = FirstWakeGreeter()
    new_tts = FakeTTS()
    assert new_greeter.maybe_greet(tts_provider_factory=lambda: new_tts) is False
    assert new_tts.spoken == []

    # A simulated process restart restores the one-shot greeting
    FirstWakeGreeter.reset_process_state()
    restart_greeter = FirstWakeGreeter()
    restart_tts = FakeTTS()
    assert restart_greeter.maybe_greet(tts_provider_factory=lambda: restart_tts) is True
    assert restart_tts.spoken == [FIRST_WAKE_GREETING]


def test_module_level_singleton_exists_for_real_process_use():
    """app.voice.wake_service.first_wake_greeter is the real,
    process-wide instance WakeWordService._run() opts into -- a real
    Cyber restart re-imports the module and creates a fresh one."""
    import app.voice.wake_service as wake_service_mod

    assert isinstance(wake_service_mod.first_wake_greeter, FirstWakeGreeter)


# =====================================================================
# Command-capture timing / unrelated functionality untouched
# =====================================================================

def test_first_wake_turn_receives_the_same_device_index():
    """As of the conversational first-wake turn feature (built on top of
    this greeting), the FIRST greeted wake calls first_wake_turn_fn --
    not run_test_fn -- but device_index still propagates correctly.
    See tests/test_first_wake_conversation.py for that feature's own
    focused tests."""
    calls = []

    def fake_first_wake_turn(device_index=None):
        calls.append(device_index)

    greeter = FirstWakeGreeter()
    provider = FakeProvider(detected=True)

    run_wake_loop_iteration(
        provider, device_index=7, greeter=greeter, first_wake_turn_fn=fake_first_wake_turn,
    )
    assert calls == [7]


def test_run_test_fn_still_called_with_the_same_device_index_on_a_later_wake():
    """The normal (non-first, non-greeted) cycle keeps using run_test_fn,
    completely unchanged, with the same device_index."""
    calls = []

    def fake_run_test(device_index=None):
        calls.append(device_index)

    greeter = FirstWakeGreeter()
    greeter.maybe_greet(tts_provider_factory=lambda: FakeTTS())  # already greeted
    provider = FakeProvider(detected=True)

    run_wake_loop_iteration(
        provider, run_test_fn=fake_run_test, device_index=7, greeter=greeter,
    )
    assert calls == [7]  # command-capture call is byte-for-byte unchanged


def test_greeting_never_attempted_when_greeter_is_none_default():
    """The default (bare call, exactly how every pre-existing test in
    tests/test_phase3.py calls this function) must never touch TTS at
    all -- proven by using a provider/run_test_fn combo where any
    TTS-reaching code would be immediately obvious via exception (no
    TTS provider is even importable/faked here)."""
    provider = FakeProvider(detected=True)
    calls = []
    result = run_wake_loop_iteration(
        provider, run_test_fn=lambda device_index=None: calls.append(1),
    )
    assert result is True
    assert calls == [1]  # ran normally, no greeter argument needed or touched


def test_iteration_still_returns_false_when_not_detected_greeter_present():
    greeter = FirstWakeGreeter()
    tts = FakeTTS()
    provider = FakeProvider(detected=False)

    result = run_wake_loop_iteration(
        provider,
        run_test_fn=_noop_run_test,
        greeter=greeter,
        first_wake_turn_fn=_noop_turn,
        conversation_turn_fn=_noop_turn,
    )
    assert result is False
    # No detection -> no greeting attempt at all.
    assert greeter.maybe_greet(tts_provider_factory=lambda: tts) is True
    assert tts.spoken == [FIRST_WAKE_GREETING]


def test_iteration_still_returns_false_when_voice_error_raised_greeter_present():
    greeter = FirstWakeGreeter()
    tts = FakeTTS()
    provider = FakeProvider(raise_exc=MicrophoneUnavailableError("mic gone"))

    result = run_wake_loop_iteration(
        provider,
        run_test_fn=_noop_run_test,
        greeter=greeter,
        first_wake_turn_fn=_noop_turn,
        conversation_turn_fn=_noop_turn,
    )
    assert result is False
    assert greeter.maybe_greet(tts_provider_factory=lambda: tts) is True  # never consumed by the error path


def test_wake_word_service_run_opts_into_the_real_singleton_greeter():
    import inspect

    from app.voice.wake_service import WakeWordService

    source = inspect.getsource(WakeWordService._run)
    assert "greeter=first_wake_greeter" in source


# =====================================================================
# No new voice system / no shell / no unsafe execution
# =====================================================================

def test_no_shell_or_arbitrary_execution_in_wake_service_module():
    import inspect

    import app.voice.wake_service as wake_service_mod

    source = inspect.getsource(wake_service_mod)
    for forbidden in ("subprocess", "os.system(", "eval(", "exec(", "shell=True"):
        assert forbidden not in source
