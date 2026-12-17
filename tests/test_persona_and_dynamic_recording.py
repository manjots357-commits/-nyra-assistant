"""
Tests for CYBER_PERSONA and dynamic silence-based audio capture.

Requirements:
1. app/ai/brain.py: DEFAULT_SYSTEM_INSTRUCTION is CYBER_PERSONA (JARVIS-like,
   multilingual Punjabi/Hinglish/English mirroring, voice-first, 1-3 sentences).
2. app/ai/conversation.py: BrainConversationAIProvider.reply() explicitly passes
   system_instruction=CYBER_PERSONA to router.generate().
3. Canned replies (small talk, greetings, capabilities, black hole/Einstein)
   remain fast-path and never reach the generative provider.
4. app/voice/microphone.py: record_audio_stream() implements pre-roll (300ms),
   speech-onset gate (initial_timeout_s=3.5), rolling silence cutoff (900ms),
   and hard ceiling (10s), while respecting playback_controller.is_speaking().
"""
from __future__ import annotations

import sys
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ai.brain import DEFAULT_SYSTEM_INSTRUCTION, CYBER_PERSONA, BrainRouter
from app.ai.conversation import (
    BLACK_HOLE_REPLY,
    CAPABILITIES_REPLY,
    EINSTEIN_REPLY,
    HOW_ARE_YOU_REPLY,
    SMALL_TALK_REPLY,
    BrainConversationAIProvider,
    build_conversational_reply,
)
from app.voice.errors import NoSpeechDetectedError
from app.voice.microphone import (
    SAMPLE_RATE,
    SILENCE_RMS_THRESHOLD,
    SPEECH_RMS_THRESHOLD,
    record_audio,
    record_audio_stream,
)
from app.voice.state import VoiceState, voice_state


@pytest.fixture(autouse=True)
def _clean_state():
    voice_state.reset()
    yield
    voice_state.reset()


# =====================================================================
# PART A: CYBER_PERSONA Tests
# =====================================================================

def test_cyber_persona_defined_and_is_default_instruction():
    assert isinstance(CYBER_PERSONA, str)
    assert "sharp, warm, loyal" in CYBER_PERSONA
    assert "Punjabi" in CYBER_PERSONA
    assert "Hinglish" in CYBER_PERSONA
    assert "English" in CYBER_PERSONA
    assert "1-2" in CYBER_PERSONA
    assert "markdown" in CYBER_PERSONA.lower()
    assert DEFAULT_SYSTEM_INSTRUCTION == CYBER_PERSONA


def test_brain_conversation_provider_passes_cyber_persona_to_router():
    mock_router = MagicMock()
    provider = BrainConversationAIProvider(router=mock_router)
    provider.is_configured = lambda: True

    provider.reply("What is the nature of consciousness?", history=[])

    mock_router.generate.assert_called_once()
    _, kwargs = mock_router.generate.call_args
    assert kwargs.get("system_instruction") == CYBER_PERSONA
    assert kwargs.get("prompt") == "What is the nature of consciousness?"


def test_brain_router_uses_cyber_persona_when_system_instruction_omitted():
    mock_mgr = MagicMock()
    mock_mgr._providers = {}
    router = BrainRouter(provider_manager=mock_mgr)

    router.generate(prompt="Explain dark matter", memory_context="")

    mock_mgr.generate_with_fallback.assert_called_once()
    _, kwargs = mock_mgr.generate_with_fallback.call_args
    # The persona comes first; the dashboard profile (persona/tone) is appended.
    assert kwargs.get("system_instruction").startswith(CYBER_PERSONA)
    assert "USER PREFERENCES" in kwargs.get("system_instruction")


def test_canned_fast_paths_remain_intact_as_offline_fallback(monkeypatch):
    """Confirms common greetings, small talk, and key topics return canned replies when offline."""
    from app.ai.conversation import BrainConversationAIProvider
    monkeypatch.setattr(BrainConversationAIProvider, "is_configured", lambda self: False)
    assert build_conversational_reply("how are you") == HOW_ARE_YOU_REPLY
    assert build_conversational_reply("tussi kive ho") == HOW_ARE_YOU_REPLY
    assert build_conversational_reply("I am good") == SMALL_TALK_REPLY
    assert build_conversational_reply("main theek aa") == SMALL_TALK_REPLY
    assert build_conversational_reply("who are you") == CAPABILITIES_REPLY
    assert build_conversational_reply("what is a black hole") == BLACK_HOLE_REPLY
    assert build_conversational_reply("who was einstein") == EINSTEIN_REPLY


def test_live_ai_conversation_takes_precedence_when_configured(monkeypatch):
    """Confirms casual queries route to BrainConversationAIProvider when AI is configured."""
    from app.ai.conversation import BrainConversationAIProvider
    from app.core.providers import ProviderResult
    fake_reply = "Bas vadhiya yaar. Tu dass, ki scene aa?"
    monkeypatch.setattr(BrainConversationAIProvider, "is_configured", lambda self: True)
    monkeypatch.setattr(
        BrainConversationAIProvider,
        "reply",
        lambda self, msg, hist: ProviderResult(status="SUCCESS", message=fake_reply),
    )
    assert build_conversational_reply("how are you") == fake_reply
    assert build_conversational_reply("ki haal aa") == fake_reply


# =====================================================================
# PART B: Dynamic Silence-Based Audio Capture Tests
# =====================================================================

class MockInputStream:
    """Mock sounddevice.InputStream that yields predetermined blocks."""

    def __init__(self, blocks, blocksize=800, **kwargs):
        self.blocks = list(blocks)
        self.idx = 0
        self.read_calls = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def read(self, frames):
        self.read_calls += 1
        if self.idx < len(self.blocks):
            block = self.blocks[self.idx]
            self.idx += 1
            return block, False
        return np.zeros((frames, 1), dtype=np.float32), False


def _make_block(frames: int = 800, amplitude: float = 0.0) -> np.ndarray:
    return np.full((frames, 1), amplitude, dtype=np.float32)


def test_dynamic_recording_cuts_on_900ms_silence(monkeypatch):
    """Verifies that recording stops early as soon as 900ms of silence
    is observed after speech, without reading remaining queued audio."""
    block_frames = 800  # 50ms at 16000Hz
    # Sequence:
    # 2 blocks silence (100ms)
    # 4 blocks speech (200ms, amplitude 0.05 > SPEECH_RMS_THRESHOLD)
    # 18 blocks silence (18 * 50ms = 900ms silence)
    # 10 extra blocks that should NEVER be read because cutoff triggered
    silence = _make_block(block_frames, amplitude=0.0)
    speech = _make_block(block_frames, amplitude=0.05)

    blocks = (
        [silence] * 2
        + [speech] * 4
        + [silence] * 18
        + [speech] * 10
    )
    mock_stream = MockInputStream(blocks)

    monkeypatch.setattr("sounddevice.InputStream", lambda **kw: mock_stream)
    monkeypatch.setattr("sounddevice.query_devices", lambda: [{"name": "Mic", "max_input_channels": 1}])
    monkeypatch.setattr("sounddevice.check_input_settings", lambda **kw: None)

    audio = record_audio_stream(
        duration_seconds=10.0,
        device_index=None,
        silence_timeout_ms=900,
        initial_timeout_s=3.5,
    )

    # Total blocks read must be exactly 2 (initial silence) + 4 (speech) + 18 (cutoff silence) = 24
    assert mock_stream.read_calls == 24
    assert isinstance(audio, np.ndarray)
    assert audio.size > 0


def test_dynamic_recording_respects_hard_ceiling(monkeypatch):
    """Verifies that recording stops when the maximum duration ceiling is reached."""
    block_frames = 800  # 50ms
    speech = _make_block(block_frames, amplitude=0.05)
    # Infinite speech stream
    blocks = [speech] * 500
    mock_stream = MockInputStream(blocks)

    monkeypatch.setattr("sounddevice.InputStream", lambda **kw: mock_stream)
    monkeypatch.setattr("sounddevice.query_devices", lambda: [{"name": "Mic", "max_input_channels": 1}])
    monkeypatch.setattr("sounddevice.check_input_settings", lambda **kw: None)

    # Set hard ceiling to 0.2s (4 blocks)
    audio = record_audio_stream(
        duration_seconds=0.2,
        device_index=None,
        silence_timeout_ms=900,
        initial_timeout_s=3.5,
    )

    assert mock_stream.read_calls <= 6
    assert isinstance(audio, np.ndarray)


def test_dynamic_recording_onset_timeout_raises_no_speech(monkeypatch):
    """Verifies that if user does not speak within initial_timeout_s,
    NoSpeechDetectedError is raised early."""
    block_frames = 800
    silence = _make_block(block_frames, amplitude=0.0)
    blocks = [silence] * 100
    mock_stream = MockInputStream(blocks)

    monkeypatch.setattr("sounddevice.InputStream", lambda **kw: mock_stream)
    monkeypatch.setattr("sounddevice.query_devices", lambda: [{"name": "Mic", "max_input_channels": 1}])
    monkeypatch.setattr("sounddevice.check_input_settings", lambda **kw: None)

    # Set initial timeout to 0.15s (3 blocks)
    with pytest.raises(NoSpeechDetectedError):
        record_audio_stream(
            duration_seconds=5.0,
            device_index=None,
            initial_timeout_s=0.15,
        )


def test_dynamic_recording_checks_playback_controller_mutex(monkeypatch):
    """Verifies that record_audio_stream waits if playback controller is speaking."""
    mock_controller = MagicMock()
    # speaking on first 2 checks, then finishes
    mock_controller.is_speaking.side_effect = [True, True, False]

    monkeypatch.setattr("app.core.playback_controller.get_playback_controller", lambda: mock_controller)
    monkeypatch.setattr("sounddevice.query_devices", lambda: [{"name": "Mic", "max_input_channels": 1}])
    monkeypatch.setattr("sounddevice.check_input_settings", lambda **kw: None)

    speech = _make_block(800, amplitude=0.05)
    silence = _make_block(800, amplitude=0.0)
    mock_stream = MockInputStream([speech] * 2 + [silence] * 18)
    monkeypatch.setattr("sounddevice.InputStream", lambda **kw: mock_stream)

    audio = record_audio_stream(duration_seconds=5.0, silence_timeout_ms=900)
    assert mock_controller.is_speaking.call_count >= 3
    assert audio.size > 0


def test_record_audio_dynamic_flag_calls_record_audio_stream(monkeypatch):
    """Verifies that record_audio(..., dynamic=True) delegates to record_audio_stream."""
    called = []

    def fake_stream(duration_seconds=10.0, **kwargs):
        called.append(duration_seconds)
        return np.zeros(16000, dtype=np.float32)

    monkeypatch.setattr("app.voice.microphone.record_audio_stream", fake_stream)

    result = record_audio(5.0, dynamic=True)
    assert called == [5.0]
    assert result.size == 16000
