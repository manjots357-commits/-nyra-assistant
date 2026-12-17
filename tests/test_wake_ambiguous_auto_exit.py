"""
Tests for wake-word ambiguity handling, consecutive-ambiguity auto-exit,
and STT initial_prompt separation between wake-detection and conversation turns.

Requirements:
1. Bare wake-word transcripts ("cyber", "cyber", "saiber", "siber", "syber", "cyber",
   "hey cyber", "hey cyber") alone during a conversation turn route to AMBIGUOUS,
   never CONVERSATION.
2. 2 consecutive AMBIGUOUS / low-signal turns end the session, speak SILENCE_AUTO_EXIT_REPLY,
   and return cleanly to VoiceState.STANDBY.
3. Wake-word chunk transcription (WhisperWakeWordProvider.listen_once) retains the
   biased initial_prompt="Cyber, Cyber.", while conversation turns (run_conversation_turn,
   run_first_wake_turn) use initial_prompt="" (no bias).
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app.voice.wake_service as ws
from app.ai.conversation import (
    AMBIGUOUS_REPLY,
    AMBIGUOUS_TRANSCRIPTS,
    SILENCE_AUTO_EXIT_REPLY,
    ConversationIntent,
    ConversationSession,
    classify_intent,
    reset_conversation_session,
)
from app.voice.state import VoiceState, voice_state
from app.voice.stt import LocalWhisperSTT
from app.voice.wakeword import WhisperWakeWordProvider


@pytest.fixture(autouse=True)
def _reset_state():
    reset_conversation_session()
    ws.FirstWakeGreeter.reset_process_state()
    voice_state.reset()
    yield
    reset_conversation_session()
    ws.FirstWakeGreeter.reset_process_state()
    voice_state.reset()


class FakeSTTWithPromptRecording:
    """Fake STT that records the initial_prompt argument passed to transcribe."""

    def __init__(self, transcript=""):
        self.transcript = transcript
        self.recorded_prompts = []

    def transcribe(self, audio, initial_prompt=None):
        self.recorded_prompts.append(initial_prompt)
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


def _turn(transcript, session=None, ctx=None, tts=None, stt=None):
    session = session or ConversationSession()
    if not session.is_active():
        session.start()
    tts = tts or FakeTTS()
    ctx = ctx or FakeCtx()
    stt = stt or FakeSTTWithPromptRecording(transcript)
    still = ws.run_conversation_turn(
        record_fn=_record,
        stt_provider=stt,
        tts_provider=tts,
        command_context=ctx,
        session=session,
    )
    return still, tts, ctx, session, stt


# =====================================================================
# 1. Bare wake words alone in conversation mode -> AMBIGUOUS
# =====================================================================

@pytest.mark.parametrize("bare_word", [
    "cyber",
    "cyber",
    "saiber",
    "siber",
    "syber",
    "cyber",
    "hey cyber",
    "hey cyber",
    "Cyber",
    "CYBER",
    "Saiber.",
    "Siber!",
    "Syber?",
    "  cyber  ",
    "Hey Cyber.",
    "Hey Cyber!",
])
def test_bare_wake_words_classified_as_ambiguous(bare_word):
    """A bare wake word or known variant alone during conversation turn
    must be classified as AMBIGUOUS, not CONVERSATION."""
    assert classify_intent(bare_word) is ConversationIntent.AMBIGUOUS


def test_bare_wake_words_are_in_ambiguous_transcripts_set():
    required_words = {"cyber", "cyber", "saiber", "siber", "syber", "cyber", "hey cyber", "hey cyber"}
    assert required_words.issubset(AMBIGUOUS_TRANSCRIPTS)


@pytest.mark.parametrize("cmd", [
    "cyber open chrome",
    "cyber open chrome",
    "cyber chrome kholo",
    "cyber youtube kholo",
])
def test_commands_with_wake_words_still_classified_as_command(cmd):
    """Prepending a wake word to an actual command must still route to COMMAND."""
    assert classify_intent(cmd) is ConversationIntent.COMMAND


@pytest.mark.parametrize("phrase", [
    "tell me about cyber",
    "who is cyber",
    "what does cyber mean",
])
def test_sentences_containing_wake_words_route_to_conversation(phrase):
    """Full natural questions that mention Cyber or Cyber in context route to CONVERSATION."""
    assert classify_intent(phrase) is ConversationIntent.CONVERSATION


# =====================================================================
# 2. Consecutive ambiguous turns auto-exit to STANDBY
# =====================================================================

def test_single_ambiguous_turn_keeps_session_active():
    """Turn 1 on ambiguous transcript asks user to repeat and keeps session active."""
    session = ConversationSession()
    session.start()
    tts = FakeTTS()

    still, tts, ctx, session, _ = _turn("cyber", session=session, tts=tts)

    assert still is True
    assert session.is_active() is True
    assert session.consecutive_ambiguous == 1
    assert voice_state.snapshot()["state"] == VoiceState.CONVERSATION.value
    assert tts.spoken == [AMBIGUOUS_REPLY]
    assert ctx.opened_apps == []


def test_two_consecutive_ambiguous_turns_end_session_and_return_to_standby():
    """After 2 consecutive ambiguous/silent turns, Cyber auto-exits to STANDBY
    with SILENCE_AUTO_EXIT_REPLY."""
    session = ConversationSession()
    session.start()
    tts = FakeTTS()

    # Turn 1: ambiguous
    still_1, tts, _, session, _ = _turn("cyber", session=session, tts=tts)
    assert still_1 is True
    assert session.is_active() is True
    assert session.consecutive_ambiguous == 1
    assert tts.spoken[-1] == AMBIGUOUS_REPLY

    # Turn 2: ambiguous again (e.g. silence / echo / room noise)
    still_2, tts, _, session, _ = _turn("cyber", session=session, tts=tts)
    assert still_2 is False
    assert session.is_active() is False
    assert voice_state.snapshot()["state"] == VoiceState.STANDBY.value
    assert tts.spoken[-1] == SILENCE_AUTO_EXIT_REPLY


def test_valid_command_resets_consecutive_ambiguous_counter():
    """A real command resets consecutive_ambiguous to 0 so the auto-exit threshold
    is only triggered by back-to-back ambiguous turns."""
    session = ConversationSession()
    session.start()
    tts = FakeTTS()

    # Turn 1: ambiguous
    still_1, tts, _, session, _ = _turn("um", session=session, tts=tts)
    assert still_1 is True
    assert session.consecutive_ambiguous == 1

    # Turn 2: real command resets counter
    still_2, tts, ctx, session, _ = _turn("open chrome", session=session, tts=tts)
    assert still_2 is True
    assert session.consecutive_ambiguous == 0
    assert ctx.opened_apps == ["chrome"]

    # Turn 3: ambiguous again -> count becomes 1 (not 2, does NOT exit)
    still_3, tts, _, session, _ = _turn("cyber", session=session, tts=tts)
    assert still_3 is True
    assert session.is_active() is True
    assert session.consecutive_ambiguous == 1
    assert tts.spoken[-1] == AMBIGUOUS_REPLY

    # Turn 4: second consecutive ambiguous -> exits
    still_4, tts, _, session, _ = _turn("thank you", session=session, tts=tts)
    assert still_4 is False
    assert session.is_active() is False
    assert voice_state.snapshot()["state"] == VoiceState.STANDBY.value
    assert tts.spoken[-1] == SILENCE_AUTO_EXIT_REPLY


def test_valid_conversation_turn_resets_consecutive_ambiguous_counter():
    """A natural conversation turn resets consecutive_ambiguous to 0."""
    session = ConversationSession()
    session.start()
    tts = FakeTTS()

    # Turn 1: ambiguous
    _turn("saiber", session=session, tts=tts)
    assert session.consecutive_ambiguous == 1

    # Turn 2: conversation
    _turn("I am fine", session=session, tts=tts)
    assert session.consecutive_ambiguous == 0
    assert session.is_active() is True

    # Turn 3: ambiguous
    _turn("siber", session=session, tts=tts)
    assert session.consecutive_ambiguous == 1
    assert session.is_active() is True


# =====================================================================
# 3. STT initial_prompt: biased on wake chunks, unbiased on conversation
# =====================================================================

def test_conversation_turn_passes_empty_initial_prompt_to_stt():
    """run_conversation_turn must pass initial_prompt='' to STT to avoid
    Whisper biasing towards 'Cyber, Cyber.' during user conversation."""
    stt = FakeSTTWithPromptRecording(transcript="What is a black hole?")
    still, tts, ctx, session, _ = _turn("What is a black hole?", stt=stt)
    assert "" in stt.recorded_prompts


def test_first_wake_turn_passes_empty_initial_prompt_to_stt():
    """run_first_wake_turn must pass initial_prompt='' to STT."""
    stt = FakeSTTWithPromptRecording(transcript="I am good")
    tts = FakeTTS()
    ws.run_first_wake_turn(
        record_fn=_record,
        stt_provider=stt,
        tts_provider=tts,
    )
    assert "" in stt.recorded_prompts


def test_local_whisper_stt_uses_biased_prompt_by_default_and_none_when_empty():
    """LocalWhisperSTT.transcribe:
    - initial_prompt=None (default) -> whisper_prompt='Cyber, Cyber.'
    - initial_prompt='' -> COMMAND_STT_PROMPT (command vocabulary)
    """
    stt = LocalWhisperSTT(model_size="base")
    mock_model = MagicMock()
    mock_model.transcribe.return_value = ([], None)
    stt._get_model = MagicMock(return_value=mock_model)

    import numpy as np
    audio = np.zeros(16000, dtype=np.float32)

    # 1. Default (called by wake-word detection)
    stt.transcribe(audio)
    _, kwargs1 = mock_model.transcribe.call_args
    assert kwargs1.get("initial_prompt") == "Cyber."

    # 2. Explicit None (also wake detection)
    stt.transcribe(audio, initial_prompt=None)
    _, kwargs2 = mock_model.transcribe.call_args
    assert kwargs2.get("initial_prompt") == "Cyber."

    # 3. Empty string (called by conversation turn)
    stt.transcribe(audio, initial_prompt="")
    _, kwargs3 = mock_model.transcribe.call_args
    # empty string -> command vocabulary (COMMAND_STT_PROMPT), not the wake bias
    from app.voice.stt import COMMAND_STT_PROMPT
    assert kwargs3.get("initial_prompt") == COMMAND_STT_PROMPT


def test_wakeword_provider_calls_stt_transcribe_with_default_biased_prompt():
    """WhisperWakeWordProvider.listen_once calls stt.transcribe(window) without
    overriding initial_prompt, ensuring the wake-word bias is preserved."""
    fake_stt = FakeSTTWithPromptRecording(transcript="cyber wake up")

    import numpy as np
    fake_chunk = np.zeros(48000, dtype=np.float32)

    provider = WhisperWakeWordProvider(
        stt_provider=fake_stt,
        record_fn=lambda duration, device_index=None, on_progress=None: fake_chunk,
    )

    detected = provider.listen_once()

    assert detected is True
    # The recorded prompt should be None (defaulting to "Cyber, Cyber." inside transcribe)
    assert fake_stt.recorded_prompts == [None]
