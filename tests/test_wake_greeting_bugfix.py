"""
Regression tests for NYRA first-wake repeated greeting bug fix.

Verifies:
1. First-wake greeting persistence across instances/simulated process restarts.
2. reset_process_state() properly clears both memory and persistent disk state.
3. WakeWordService prevents duplicate concurrent threads on repeated start() calls.
4. Acoustic cooldown suppresses wake-word listening immediately after TTS speech.
5. run_first_wake_turn recovers to STANDBY on VoiceError to prevent loop deadlock.
"""
from __future__ import annotations

import time
import pytest

from app.voice.errors import MicrophoneUnavailableError, VoiceError
from app.voice.state import VoiceState, voice_state
from app.voice.wake_service import (
    FIRST_WAKE_GREETING,
    FirstWakeGreeter,
    WakeWordService,
    run_first_wake_turn,
    run_wake_loop_iteration,
)


class FakeTTS:
    def __init__(self):
        self.spoken = []

    def speak(self, text):
        self.spoken.append(text)


class FakeProvider:
    def __init__(self, detected=True):
        self.detected = detected
        self.calls = 0

    def listen_once(self):
        self.calls += 1
        return self.detected


@pytest.fixture(autouse=True)
def _clean_state():
    voice_state.reset()
    voice_state.set_state(VoiceState.STANDBY)
    FirstWakeGreeter.reset_process_state()
    yield
    voice_state.reset()
    voice_state.set_state(VoiceState.STANDBY)
    FirstWakeGreeter.reset_process_state()


def test_first_wake_greeting_persists_across_new_instances():
    """Simulates a fresh instance/session reading from persistent disk state."""
    tts1 = FakeTTS()
    greeter1 = FirstWakeGreeter()
    assert greeter1.maybe_greet(tts_provider_factory=lambda: tts1) is True
    assert tts1.spoken == [FIRST_WAKE_GREETING]

    # Verify disk persistence file was created
    state_file = FirstWakeGreeter._get_state_file()
    assert state_file.exists()

    # Simulate fresh Python process start: reset in-memory singleton but DO NOT clear disk
    orig_instance = FirstWakeGreeter._instance
    try:
        FirstWakeGreeter._instance = None
        FirstWakeGreeter._process_spoken = False

        greeter2 = FirstWakeGreeter()
        tts2 = FakeTTS()
        # Should detect disk persistence and REFUSE to speak again
        assert greeter2.maybe_greet(tts_provider_factory=lambda: tts2) is False
        assert tts2.spoken == []
    finally:
        FirstWakeGreeter._instance = orig_instance


def test_reset_process_state_clears_persistence():
    """Verifies reset_process_state wipes both memory and disk marker."""
    tts1 = FakeTTS()
    greeter1 = FirstWakeGreeter()
    assert greeter1.maybe_greet(tts_provider_factory=lambda: tts1) is True

    # Call reset
    FirstWakeGreeter.reset_process_state()
    state_file = FirstWakeGreeter._get_state_file()
    assert not state_file.exists()

    # Now a new greeter can greet once
    tts2 = FakeTTS()
    greeter2 = FirstWakeGreeter()
    assert greeter2.maybe_greet(tts_provider_factory=lambda: tts2) is True
    assert tts2.spoken == [FIRST_WAKE_GREETING]


def test_wake_service_no_duplicate_threads():
    """Verifies that calling start() multiple times never creates duplicate worker threads."""
    provider = FakeProvider(detected=False)
    service = WakeWordService(provider_factory=lambda: provider)

    assert not service.is_running()
    service.start()
    assert service.is_running()

    original_thread = service._thread
    assert original_thread is not None and original_thread.is_alive()

    # Calling start again must be a strict no-op
    service.start()
    assert service._thread is original_thread

    service.stop()
    assert not service.is_running()


def test_wake_service_respects_acoustic_cooldown():
    """Verifies that WakeWordService suppresses wake-word listening within 1.0s of speech ending."""
    provider = FakeProvider(detected=False)
    service = WakeWordService(provider_factory=lambda: provider)

    # Simulate NYRA just finished speaking 0.1 seconds ago
    voice_state.set_speaking_end()

    service.start()
    try:
        time.sleep(0.1)
        # While in cooldown, provider should not be called
        assert provider.calls == 0

        # Fast-forward speaking_ended_at past 1.0s cooldown
        voice_state._status.speaking_ended_at = time.time() - 2.0
        deadline = time.monotonic() + 1.0
        while provider.calls == 0 and time.monotonic() < deadline:
            time.sleep(0.02)
        # Now provider should have been called
        assert provider.calls > 0
    finally:
        service.stop()


def test_run_first_wake_turn_recovers_to_standby_on_voice_error():
    """Verifies that a silence/microphone error resets voice_state to STANDBY rather than wedging in ERROR."""
    def _raise_error(duration, device_index=None, on_progress=None):
        raise MicrophoneUnavailableError("Microphone silence or unavailable")

    run_first_wake_turn(
        record_fn=_raise_error,
        stt_provider=None,
        tts_provider=None,
    )

    # State must be cleanly returned to STANDBY, not stuck in ERROR
    assert voice_state.snapshot()["state"] == VoiceState.STANDBY.value
    # But last_error is still recorded for diagnostic visibility
    assert "silence or unavailable" in voice_state.snapshot()["last_error"].lower()


# =====================================================================
# Wake-Word Configuration & Greeting Separation Tests
# =====================================================================

def test_nyra_and_cyber_primary_wake_words_activate():
    """Proves 'nyra wake up' activates wake-word detection, while standalone names reject."""
    from app.voice.wakeword import PRIMARY_WAKE_WORDS, WhisperWakeWordProvider, phrase_detected

    assert "nyra wake up" in PRIMARY_WAKE_WORDS

    # Case-insensitive activation of strict phrase
    for word in ["NYRA wake up", "nyra wake up", "Nyra Wake Up", "nyra wakeup"]:
        assert phrase_detected(word, PRIMARY_WAKE_WORDS) is True, f"{word} should activate"

    # Standalone names must NOT activate
    for word in ["NYRA", "nyra", "Nyra", "CYBER", "cyber", "Cyber"]:
        assert phrase_detected(word, PRIMARY_WAKE_WORDS) is False, f"{word} should not activate alone"

    # WhisperWakeWordProvider activation with primary wake words
    class FakeSTT:
        def __init__(self, text):
            self.text = text

        def transcribe(self, audio, initial_prompt=None):
            return self.text

    provider_nyra = WhisperWakeWordProvider(
        record_fn=lambda *a, **kw: b"audio",
        stt_provider=FakeSTT("NYRA wake up"),
        phrases=PRIMARY_WAKE_WORDS,
    )
    assert provider_nyra.listen_once() is True

    provider_standalone = WhisperWakeWordProvider(
        record_fn=lambda *a, **kw: b"audio",
        stt_provider=FakeSTT("NYRA"),
        phrases=PRIMARY_WAKE_WORDS,
    )
    assert provider_standalone.listen_once() is False


def test_greeting_text_does_not_activate_nyra():
    """Proves 'Hey Manjot Singh, kive ho?' does NOT activate NYRA."""
    from app.voice.wakeword import PRIMARY_WAKE_WORDS, WhisperWakeWordProvider, phrase_detected

    greeting = "Hey Manjot Singh, kive ho?"
    # Tested against primary wake words
    assert phrase_detected(greeting, PRIMARY_WAKE_WORDS) is False

    # Tested even if greeting text was mistakenly included in candidates
    assert phrase_detected(greeting, [greeting, "nyra", "cyber"]) is False

    # WhisperWakeWordProvider rejection
    class FakeSTT:
        def transcribe(self, audio):
            return greeting

    provider = WhisperWakeWordProvider(
        record_fn=lambda *a, **kw: b"audio",
        stt_provider=FakeSTT(),
        phrases=PRIMARY_WAKE_WORDS,
    )
    assert provider.listen_once() is False


@pytest.mark.parametrize(
    "phrase",
    [
        "Hey Manjot Singh",
        "Hey Manjot",
        "Manjot Singh",
        "hey manjot singh",
        "hey manjot",
        "manjot singh",
    ],
)
def test_user_name_phrases_not_treated_as_wake_words(phrase):
    """Proves user name and greeting phrases are NOT treated as wake words."""
    from app.voice.wakeword import PRIMARY_WAKE_WORDS, WhisperWakeWordProvider, phrase_detected

    # Must not match primary wake words
    assert phrase_detected(phrase, PRIMARY_WAKE_WORDS) is False

    # Must not be accepted even if passed directly as candidate phrases
    assert phrase_detected(phrase, [phrase]) is False

    class FakeSTT:
        def transcribe(self, audio):
            return phrase

    provider = WhisperWakeWordProvider(
        record_fn=lambda *a, **kw: b"audio",
        stt_provider=FakeSTT(),
        phrases=PRIMARY_WAKE_WORDS,
    )
    assert provider.listen_once() is False


def test_parse_phrases_removes_disabled_wake_words():
    """Proves _parse_phrases strips user names, greetings, and invalid wake phrases."""
    from app.voice.wakeword import PRIMARY_WAKE_WORDS, _parse_phrases

    raw = "Hey Manjot Singh, Hey Manjot, Manjot Singh, hey manjot singh kive ho, kive ho, verify my voice, nyra, cyber"
    cleaned = _parse_phrases(raw)
    assert "hey manjot singh" not in cleaned
    assert "hey manjot" not in cleaned
    assert "manjot singh" not in cleaned
    assert "hey manjot singh kive ho" not in cleaned
    assert "verify my voice" not in cleaned
    assert "nyra" not in cleaned
    assert "cyber" not in cleaned
    # Defaults to PRIMARY_WAKE_WORDS if all candidates were disallowed
    assert cleaned == PRIMARY_WAKE_WORDS

    # Config with mixed valid and disallowed
    mixed = "nyra wake up, cyber, hey manjot"
    assert _parse_phrases(mixed) == ["nyra wake up"]


def test_wake_flow_and_greeting_remains_once_per_session(monkeypatch):
    """
    Proves full wake flow:
    User says 'NYRA' -> NYRA activates -> First-wake greeting plays once -> Conversation mode.
    Subsequent wake with 'CYBER' -> Activates -> Greeting DOES NOT replay -> Conversation mode.
    """
    from app.ai.conversation import ConversationSession
    from app.voice.wake_service import (
        FIRST_WAKE_GREETING,
        FirstWakeGreeter,
        run_wake_loop_iteration,
    )

    tts = FakeTTS()
    monkeypatch.setattr("app.voice.tts.get_tts_provider", lambda: tts)

    greeter = FirstWakeGreeter()
    session = ConversationSession()

    class DynamicFakeProvider:
        def __init__(self, phrase):
            self.phrase = phrase

        def listen_once(self):
            return True

    provider_nyra = DynamicFakeProvider("NYRA wake up")
    first_turns = []
    conv_turns = []

    def fake_first_wake_turn(*args, **kwargs):
        first_turns.append(True)

    def fake_conv_turn(*args, **kwargs):
        conv_turns.append(True)

    # 1. First wake turn with "NYRA"
    result1 = run_wake_loop_iteration(
        provider=provider_nyra,
        greeter=greeter,
        session=session,
        first_wake_turn_fn=fake_first_wake_turn,
        conversation_turn_fn=fake_conv_turn,
    )
    assert result1 is True
    assert tts.spoken == [FIRST_WAKE_GREETING]
    assert len(first_turns) == 1

    # End the session turn to return to idle STANDBY
    session.end()
    voice_state.set_state(VoiceState.STANDBY)

    # 2. Second wake turn with "CYBER"
    provider_cyber = DynamicFakeProvider("CYBER wake up")
    result2 = run_wake_loop_iteration(
        provider=provider_cyber,
        greeter=greeter,
        session=session,
        first_wake_turn_fn=fake_first_wake_turn,
        conversation_turn_fn=fake_conv_turn,
    )
    assert result2 is True
    # Greeting was NOT repeated
    assert tts.spoken == [FIRST_WAKE_GREETING]
    assert len(conv_turns) == 1


def test_phonetic_variants_maira_and_unaira_activate_in_short_utterance():
    """Proves Whisper mishearings 'Maira' and 'Unaira' activate NYRA when paired with 'wake up'."""
    from app.voice.wakeword import PRIMARY_WAKE_WORDS, VARIANT_PHRASES, phrase_detected

    assert "maira wake up" in VARIANT_PHRASES
    assert "unaira wake up" in VARIANT_PHRASES

    # Variants paired with 'wake up' should trigger detection
    assert phrase_detected("Maira wake up", PRIMARY_WAKE_WORDS, VARIANT_PHRASES) is True
    assert phrase_detected("maira wake up", PRIMARY_WAKE_WORDS, VARIANT_PHRASES) is True
    assert phrase_detected("Unaira wake up", PRIMARY_WAKE_WORDS, VARIANT_PHRASES) is True

    # Standalone names without 'wake up' must NOT trigger
    assert phrase_detected("Maira?", PRIMARY_WAKE_WORDS, VARIANT_PHRASES) is False
    assert phrase_detected("maira", PRIMARY_WAKE_WORDS, VARIANT_PHRASES) is False
    assert phrase_detected("Unaira", PRIMARY_WAKE_WORDS, VARIANT_PHRASES) is False


def test_stt_transcribe_passes_initial_prompt_and_no_condition_on_previous(monkeypatch):
    """Proves LocalWhisperSTT passes initial_prompt and condition_on_previous_text=False."""
    import numpy as np
    from app.voice.stt import LocalWhisperSTT

    called_kwargs = {}

    class FakeSegment:
        def __init__(self, text):
            self.text = text

    class FakeModel:
        def transcribe(self, audio, **kwargs):
            called_kwargs.update(kwargs)
            return [FakeSegment("NYRA open chrome")], None

    stt = LocalWhisperSTT()
    monkeypatch.setattr(stt, "_get_model", lambda: FakeModel())

    result = stt.transcribe(np.zeros(16000, dtype=np.float32))
    assert result == "NYRA open chrome"
    assert "NYRA wake up" in called_kwargs.get("initial_prompt", "")
    assert "Verify my voice" in called_kwargs.get("initial_prompt", "")
    assert called_kwargs.get("condition_on_previous_text") is False


def test_run_first_wake_turn_ends_session_on_voice_error():
    """Proves that a silence/NoSpeechDetectedError during first-wake turn cleanly ends the session."""
    from app.ai.conversation import ConversationSession
    from app.voice.errors import NoSpeechDetectedError

    session = ConversationSession()
    session.start()
    assert session.is_active() is True

    def _silent_record(duration, device_index=None, on_progress=None):
        raise NoSpeechDetectedError("Silence detected")

    run_first_wake_turn(
        record_fn=_silent_record,
        session=session,
    )

    # Session must be closed so NYRA returns to normal wake listening rather than looping in conversation
    assert session.is_active() is False
    assert voice_state.snapshot()["state"] == VoiceState.STANDBY.value


def test_first_wake_greeter_sets_speaking_state_and_ends():
    """Verifies FirstWakeGreeter sets VoiceState.SPEAKING before TTS and calls set_speaking_end in finally."""
    speaking_state_observed = []

    class StateCheckingTTS:
        def speak(self, text):
            speaking_state_observed.append(voice_state.snapshot()["state"])

    greeter = FirstWakeGreeter()
    assert greeter.maybe_greet(tts_provider_factory=lambda: StateCheckingTTS()) is True
    assert speaking_state_observed == [VoiceState.SPEAKING.value]
    assert voice_state.snapshot()["speaking_ended_at"] > 0


def test_first_wake_greeter_calls_set_speaking_end_on_failure():
    """Verifies FirstWakeGreeter calls set_speaking_end even if TTS throws an exception."""
    class FailingTTS:
        def speak(self, text):
            raise RuntimeError("TTS crash")

    greeter = FirstWakeGreeter()
    assert greeter.maybe_greet(tts_provider_factory=lambda: FailingTTS()) is True
    assert voice_state.snapshot()["speaking_ended_at"] > 0


def test_run_wake_loop_iteration_acoustic_clearance_sleep(monkeypatch):
    """Verifies a 1.0s acoustic clearance sleep is executed between greeting and first_wake_turn."""
    sleep_calls = []
    monkeypatch.setattr(time, "sleep", lambda s: sleep_calls.append(s))

    greeter = FirstWakeGreeter()
    provider = FakeProvider(detected=True)
    turn_called = []

    def mock_first_wake_turn(**kwargs):
        turn_called.append(True)

    result = run_wake_loop_iteration(
        provider,
        greeter=greeter,
        first_wake_turn_fn=mock_first_wake_turn,
    )
    assert result is True
    assert turn_called == [True]
    assert 1.0 in sleep_calls


def test_playback_controller_sets_speaking_state_at_start_and_ends_on_interrupt():
    """Verifies PlaybackController sets VoiceState.SPEAKING at start and runs set_speaking_end in finally."""
    from app.core.playback_controller import PlaybackController
    from app.voice.tts import TTSProvider

    observed_states = []

    class MockProvider(TTSProvider):
        def speak(self, text: str) -> None:
            pass

        def synthesize_to_file(self, text: str, out_path: str) -> float:
            observed_states.append(voice_state.snapshot()["state"])
            with open(out_path, "wb") as f:
                f.write(b"AUDIO")
            return 0.01

    controller = PlaybackController(tts_provider=MockProvider())

    def interrupt_play(path):
        controller.interrupt()
        return False

    controller._play_single_file = interrupt_play
    completed = controller.speak_text("Hello testing acoustic race condition prevention.")

    assert completed is False
    assert len(observed_states) >= 1
    assert observed_states[0] == VoiceState.SPEAKING.value
    assert voice_state.snapshot()["speaking_ended_at"] > 0
    assert controller.is_speaking() is False


def test_wake_service_pauses_when_playback_controller_speaking(monkeypatch):
    """Verifies WakeWordService._run loops and backs off if PlaybackController is speaking."""
    from app.core.playback_controller import get_playback_controller, reset_playback_controller

    service = WakeWordService()
    controller = get_playback_controller()
    with controller._lock:
        controller._is_speaking = True

    sleeps = []
    monkeypatch.setattr(time, "sleep", lambda s: (sleeps.append(s), service._stop_event.set()))

    loop_ran = []
    monkeypatch.setattr(
        "app.voice.wake_service.run_wake_loop_iteration",
        lambda *args, **kwargs: loop_ran.append(True),
    )

    try:
        service._run(provider=FakeProvider(detected=True))
        assert len(loop_ran) == 0
        assert len(sleeps) >= 1
    finally:
        with controller._lock:
            controller._is_speaking = False
        reset_playback_controller()


def test_record_audio_waits_for_playback_controller(monkeypatch):
    """Verifies record_audio waits up to timeout if PlaybackController is speaking."""
    import numpy as np
    import sys
    from unittest.mock import MagicMock
    from app.core.playback_controller import get_playback_controller, reset_playback_controller
    from app.voice.microphone import record_audio

    controller = get_playback_controller()
    with controller._lock:
        controller._is_speaking = True

    wait_cycles = []

    def mock_sleep(s):
        wait_cycles.append(s)
        if len(wait_cycles) >= 2:
            with controller._lock:
                controller._is_speaking = False

    monkeypatch.setattr(time, "sleep", mock_sleep)
    monkeypatch.setattr(
        "app.voice.microphone.find_compatible_config",
        lambda idx: (16000, 1, "mock_mic"),
    )

    mock_sd = MagicMock()
    mock_sd.rec.return_value = np.ones((1600, 1), dtype=np.float32) * 0.1
    monkeypatch.setitem(sys.modules, "sounddevice", mock_sd)

    try:
        audio = record_audio(0.1)
        assert len(wait_cycles) >= 2
        assert audio is not None
    finally:
        with controller._lock:
            controller._is_speaking = False
        reset_playback_controller()



