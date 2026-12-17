"""
Cyber Phase 3 Test Suite: Human Voice System
Comprehensive tests covering:
1. Natural sentence/clause chunking, prosodic pauses, and short first-chunk optimization.
2. VoiceEngine & TTS provider contracts, Edge TTS en-US-JennyNeural default, and FallbackTTS.
3. Pipelined playback controller with concurrent background synthesis and first-audio latency tracking.
4. Instant mid-speech interruption, hardware audio halt, chunk cancellation, and state reset.
5. Accurate voice-state telemetry (first_audio_latency, timestamps, chunk counts, interrupted flag).
6. HUD voice diagnostics synchronization (/api/status, POST /api/voice/interrupt).
7. Preservation of deterministic commands, confirmation gates, and conversation memory.
"""
from __future__ import annotations

import dataclasses
import os
import tempfile
import time
from unittest.mock import MagicMock, patch

import pytest
from starlette.testclient import TestClient

from app.core.config import Settings, settings
from app.voice import tts
from app.core.playback_controller import PlaybackController, get_playback_controller
from app.core.text_chunker import (
    TextChunk,
    TextChunker,
    chunk_text_for_speech,
)
from app.dashboard.server import app
from app.voice.conversation_state import conversation_state
from app.voice.errors import TextToSpeechError
from app.voice.state import VoiceState, voice_state
from app.voice.tts import (
    EdgeTTS,
    FallbackTTS,
    LocalPyttsx3TTS,
    TTSProvider,
    VoiceEngine,
    get_tts_provider,
    get_voice_engine,
)


# ===========================================================================
# 1. Text Chunker & Natural Boundary Tests
# ===========================================================================

def test_chunker_splits_sentences_and_clauses():
    text = "Hello there! How are you doing today? I have prepared your report, and it is ready."
    chunks = chunk_text_for_speech(text)
    assert len(chunks) >= 3
    # Check that sentences have larger pauses than internal clauses
    assert any(c.pause_duration >= 0.25 for c in chunks)


def test_chunker_handles_punjabi_danda():
    text = "ਸਤਿ ਸ੍ਰੀ ਅਕਾਲ ਜੀ। ਤੁਹਾਡਾ ਸਵਾਗਤ ਹੈ।"
    chunks = chunk_text_for_speech(text)
    assert len(chunks) == 2
    assert "ਸਤਿ ਸ੍ਰੀ ਅਕਾਲ ਜੀ" in chunks[0].text
    assert "ਤੁਹਾਡਾ ਸਵਾਗਤ ਹੈ" in chunks[1].text


def test_chunker_first_chunk_max_chars_optimization():
    # Long opening sentence with an early comma
    text = "Sure thing, I can certainly assist you with opening Chrome, navigating to the dashboard, and checking system status."
    chunks = chunk_text_for_speech(text, first_chunk_max_chars=40)
    assert len(chunks) >= 2
    # The first chunk should be split early for rapid initial speech
    assert chunks[0].is_first is True
    assert len(chunks[0].text) <= 45


def test_chunker_masks_decimals_times_and_abbreviations():
    text = "The score was 3.14 at 4:30 PM. Dr. Smith arrived at https://example.com/test."
    chunker = TextChunker()
    chunks = chunker.chunk_text(text)
    combined = " ".join(c.text for c in chunks)
    assert "3.14" in combined
    assert "4:30" in combined
    assert "Dr. Smith" in combined
    assert "https://example.com/test" in combined


def test_chunker_empty_and_whitespace_handling():
    assert chunk_text_for_speech("") == []
    assert chunk_text_for_speech("   ") == []
    single = chunk_text_for_speech("Hello.")
    assert len(single) == 1
    assert single[0].is_first is True
    assert single[0].is_final is True


# ===========================================================================
# 2. TTS Providers & Edge TTS Preservation
# ===========================================================================

def test_edge_tts_defaults_to_en_us_jenny_neural(monkeypatch):
    dummy_settings = dataclasses.replace(tts.settings, tts_voice="", voice_language="en-US")
    monkeypatch.setattr(tts, "settings", dummy_settings)
    provider = EdgeTTS()
    # The existing neural voice en-US-JennyNeural MUST remain default
    assert "en-US-JennyNeural" in provider.voice


def test_tts_settings_include_cyber_phase3_fields():
    assert hasattr(settings, "cyber_voice_name")
    assert hasattr(settings, "cyber_first_chunk_max_chars")
    assert hasattr(settings, "cyber_tts_rate")
    assert hasattr(settings, "cyber_stream_chunks")
    assert hasattr(settings, "cyber_interruption_enabled")
    assert settings.cyber_voice_name == "en-US-JennyNeural"


def test_mock_tts_provider_synthesize_to_file():
    class DummyTTS(TTSProvider):
        def __init__(self):
            self.files = []
        def synthesize_to_file(self, text: str, out_path: str) -> float:
            self.files.append((text, out_path))
            with open(out_path, "wb") as f:
                f.write(b"dummy mp3 data")
            return 0.05
        def speak(self, text: str) -> None:
            pass

    dummy = DummyTTS()
    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
        tmp_path = tmp.name

    try:
        latency = dummy.synthesize_to_file("Testing chunk", tmp_path)
        assert latency == 0.05
        assert len(dummy.files) == 1
        assert os.path.exists(tmp_path)
        assert os.path.getsize(tmp_path) > 0
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


def test_fallback_tts_synthesize_to_file_uses_primary_then_fallback():
    class FailingPrimary(TTSProvider):
        def synthesize_to_file(self, text: str, out_path: str) -> float:
            raise TextToSpeechError("Primary offline")
        def speak(self, text: str) -> None:
            raise TextToSpeechError("Primary offline")

    class WorkingFallback(TTSProvider):
        def __init__(self):
            self.called = False
        def synthesize_to_file(self, text: str, out_path: str) -> float:
            self.called = True
            with open(out_path, "wb") as f:
                f.write(b"fallback mp3")
            return 0.02
        def speak(self, text: str) -> None:
            self.called = True

    primary = FailingPrimary()
    fallback = WorkingFallback()
    fallback_tts = FallbackTTS(primary=primary, fallback=fallback)

    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
        tmp_path = tmp.name

    try:
        latency = fallback_tts.synthesize_to_file("Hello fallback", tmp_path)
        assert fallback.called is True
        assert latency >= 0.0
        assert fallback_tts.cooldown.active() is True
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


def test_voice_engine_synthesize_returns_result():
    class DummyTTS(TTSProvider):
        def synthesize_to_file(self, text: str, out_path: str) -> float:
            with open(out_path, "wb") as f:
                f.write(b"audio")
            return 0.04
        def speak(self, text: str) -> None:
            pass

    engine = VoiceEngine(provider=DummyTTS())
    res = engine.synthesize("Hello world")
    try:
        assert res.ok is True
        assert res.audio_path is not None
        assert res.latency == 0.04
    finally:
        if res.audio_path and os.path.exists(res.audio_path):
            os.unlink(res.audio_path)


# ===========================================================================
# 3. Playback Controller & Pipelined Streaming Tests
# ===========================================================================

class StreamingMockTTS(TTSProvider):
    def __init__(self):
        self.synthesized_chunks: list[str] = []
        self.synth_delay: float = 0.02

    def synthesize_to_file(self, text: str, out_path: str) -> float:
        self.synthesized_chunks.append(text)
        time.sleep(self.synth_delay)
        with open(out_path, "wb") as f:
            f.write(b"dummy streaming audio")
        return self.synth_delay

    def speak(self, text: str) -> None:
        self.synthesized_chunks.append(text)


def test_playback_controller_pipelined_synthesis_and_latency():
    mock_tts = StreamingMockTTS()
    controller = PlaybackController(tts_provider=mock_tts)

    played_files: list[str] = []
    with patch.object(controller, "_play_single_file", side_effect=lambda p: (played_files.append(p), time.sleep(0.01), True)[2]):
        latency_recorded = []
        text = "First chunk is fast. Second chunk is synthesized concurrently. Third chunk finishes playback."
        ok = controller.speak_text(
            text,
            first_chunk_max_chars=30,
            on_first_audio=lambda lat: latency_recorded.append(lat),
        )

        assert ok is True
        assert len(mock_tts.synthesized_chunks) >= 3
        assert len(played_files) == len(mock_tts.synthesized_chunks)
        assert len(latency_recorded) == 1
        assert latency_recorded[0] > 0.0
        snap = voice_state.snapshot()
        assert snap["first_audio_latency"] > 0.0
        assert snap["speaking_started_at"] is not None
        assert snap["speaking_ended_at"] is not None


# ===========================================================================
# 4. Instant Mid-Speech Interruption Tests
# ===========================================================================

def test_playback_controller_mid_speech_interruption():
    mock_tts = StreamingMockTTS()
    controller = PlaybackController(tts_provider=mock_tts)

    def mock_play(path: str):
        controller.interrupt()
        return False

    with patch.object(controller, "_play_single_file", side_effect=mock_play):
        text = "Chunk number one. Chunk number two should never play. Chunk number three cancelled."
        ok = controller.speak_text(text)

        assert ok is False
        assert controller.is_interrupted() is True
        snap = voice_state.snapshot()
        assert snap["interrupted"] is True
        assert snap["interruption_count"] >= 1
        assert snap["state"] == VoiceState.LISTENING.value


# ===========================================================================
# 5. Voice State & Telemetry Synchronization
# ===========================================================================

def test_voice_state_telemetry_fields():
    voice_state.reset()
    snap = voice_state.snapshot()
    assert "first_audio_latency" in snap
    assert "speaking_started_at" in snap
    assert "speaking_ended_at" in snap
    assert "interrupted" in snap
    assert "interruption_count" in snap
    assert "current_chunk" in snap
    assert "total_chunks" in snap

    voice_state.set_speaking_start(0.185)
    voice_state.set_chunk_progress(1, 4)
    snap = voice_state.snapshot()
    assert snap["first_audio_latency"] == 0.185
    assert snap["current_chunk"] == 1
    assert snap["total_chunks"] == 4
    assert snap["state"] == VoiceState.SPEAKING.value

    voice_state.set_speaking_end()
    snap = voice_state.snapshot()
    assert snap["speaking_ended_at"] is not None

    voice_state.set_interrupted()
    snap = voice_state.snapshot()
    assert snap["interrupted"] is True
    assert snap["interruption_count"] >= 1


# ===========================================================================
# 6. Dashboard HUD Voice Diagnostics & Interruption Endpoint
# ===========================================================================

def test_hud_status_endpoint_contains_phase3_voice_metrics():
    client = TestClient(app)
    with patch("app.dashboard.server._check_token", return_value=None):
        resp = client.get("/api/status")
        assert resp.status_code == 200
        data = resp.json()
        assert "voice" in data
        v = data["voice"]
        assert "first_audio_latency" in v
        assert "interrupted" in v
        assert "interruption_count" in v
        assert "current_chunk" in v
        assert "total_chunks" in v


def test_hud_voice_interrupt_endpoint_halts_speech():
    client = TestClient(app)
    from app.core.playback_controller import get_playback_controller
    # The endpoint only interrupts while Cyber is actually speaking.
    with patch("app.dashboard.server._check_token", return_value=None), \
         patch.object(get_playback_controller(), "is_speaking", return_value=True):
        resp = client.post("/api/voice/interrupt")
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        assert body["interrupted"] is True
        assert body["voice"]["interrupted"] is True
        assert body["voice"]["state"] == VoiceState.LISTENING.value


# ===========================================================================
# 7. Voice Pipeline & Command Preservation
# ===========================================================================

def test_run_voice_test_uses_streaming_with_synthesize_to_file():
    from app.voice.pipeline import run_voice_test

    mock_tts = StreamingMockTTS()
    played = []

    with patch("app.core.playback_controller.PlaybackController._play_single_file", side_effect=lambda p: (played.append(p), True)[1]):
        result = run_voice_test(
            duration_seconds=1.0,
            record_fn=lambda *args, **kwargs: b"dummy_pcm_audio",
            stt_provider=MagicMock(transcribe=lambda audio: "open Chrome"),
            tts_provider=mock_tts,
        )

        assert result.ok is True
        assert result.transcript == "open Chrome"
        assert len(mock_tts.synthesized_chunks) >= 1
        assert len(played) >= 1


def test_command_priority_and_security_intact_with_phase3():
    from app.ai.conversation import ConversationIntent, classify_intent
    from app.ai.orchestrator import find_command

    # High-priority deterministic command
    intent = classify_intent("open Chrome")
    assert intent == ConversationIntent.COMMAND
    cmd, _ = find_command("open Chrome")
    assert cmd is not None
    assert cmd.name == "open_chrome"

    # Conversational turn
    intent = classify_intent("how are you doing today?")
    assert intent == ConversationIntent.CONVERSATION
