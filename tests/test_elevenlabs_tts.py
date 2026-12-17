"""
Unit tests for ElevenLabs TTS provider in Cyber.
Covers:
1. Default voice resolution (Anvi) and alternate selection (Kanika).
2. Voice switching via argument, ELEVENLABS_VOICE, and ELEVENLABS_VOICE_ID.
3. Multilingual text preservation (Punjabi, Hindi, Hinglish, English).
4. Audio synthesis to file with mocked ElevenLabs SDK client.
5. Error handling and translation to TextToSpeechError.
6. PlaybackController streaming chunk integration.
7. FallbackTTS chain: ElevenLabs -> Edge TTS -> Local pyttsx3.
8. Process-wide cooldown handling and dashboard voice summary.
"""
from __future__ import annotations

import dataclasses
import os
import tempfile
from unittest.mock import MagicMock, patch

import pytest

from app.core.config import Settings, settings
from app.core.playback_controller import PlaybackController
from app.core.text_chunker import TextChunk
from app.voice.errors import TextToSpeechError
from app.voice import tts as tts_mod
from app.voice.tts import (
    ELEVENLABS_VOICE_ANVI,
    ELEVENLABS_VOICE_KANIKA,
    ElevenLabsProvider,
    EdgeTTS,
    FallbackTTS,
    LocalPyttsx3TTS,
    get_tts_provider,
    is_elevenlabs_fallback_active,
    reset_elevenlabs_cooldown,
    resolve_elevenlabs_voice_id,
    resolve_selected_voice_summary,
)


class MockElevenLabsClient:
    """Mock of elevenlabs.client.ElevenLabs for unit tests."""
    def __init__(self, audio_chunks: list[bytes] | None = None, raise_exc: Exception | None = None):
        self.audio_chunks = audio_chunks if audio_chunks is not None else [b"ID3_fake_mp3_header", b"_audio_payload_data"]
        self.raise_exc = raise_exc
        self.converted_calls: list[dict] = []

        class TTSConvert:
            def __init__(self, outer):
                self.outer = outer

            def convert(self, **kwargs):
                self.outer.converted_calls.append(kwargs)
                if self.outer.raise_exc:
                    raise self.outer.raise_exc
                return iter(self.outer.audio_chunks)

        self.text_to_speech = TTSConvert(self)


# =====================================================================
# 1. Voice Resolution & Switching Tests
# =====================================================================

def test_resolve_voice_id_defaults_to_anvi():
    voice_id, display = resolve_elevenlabs_voice_id()
    assert voice_id == ELEVENLABS_VOICE_ANVI
    assert display == "Anvi"


def test_resolve_voice_id_explicit_kanika():
    voice_id, display = resolve_elevenlabs_voice_id("kanika")
    assert voice_id == ELEVENLABS_VOICE_KANIKA
    assert display == "Kanika"


def test_resolve_voice_id_explicit_kanika_id():
    voice_id, display = resolve_elevenlabs_voice_id(ELEVENLABS_VOICE_KANIKA)
    assert voice_id == ELEVENLABS_VOICE_KANIKA
    assert display == "Kanika"


def test_resolve_voice_id_explicit_anvi():
    voice_id, display = resolve_elevenlabs_voice_id("anvi")
    assert voice_id == ELEVENLABS_VOICE_ANVI
    assert display == "Anvi"


def test_resolve_voice_id_custom_id():
    voice_id, display = resolve_elevenlabs_voice_id("custom_voice_xyz")
    assert voice_id == "custom_voice_xyz"
    assert display == "custom_voice_xyz"


def test_provider_switching_via_constructor_arg():
    p_anvi = ElevenLabsProvider(voice_id="anvi", api_key="test_key", client=MockElevenLabsClient())
    assert p_anvi.voice_id == ELEVENLABS_VOICE_ANVI
    assert p_anvi.voice_name_display == "Anvi"

    p_kanika = ElevenLabsProvider(voice_id="kanika", api_key="test_key", client=MockElevenLabsClient())
    assert p_kanika.voice_id == ELEVENLABS_VOICE_KANIKA
    assert p_kanika.voice_name_display == "Kanika"


def test_provider_switching_via_env_var(monkeypatch):
    dummy_settings = dataclasses.replace(settings, elevenlabs_voice="kanika")
    monkeypatch.setattr(tts_mod, "settings", dummy_settings)

    provider = ElevenLabsProvider(api_key="test_key", client=MockElevenLabsClient())
    assert provider.voice_id == ELEVENLABS_VOICE_KANIKA
    assert provider.voice_name_display == "Kanika"


def test_provider_switching_via_voice_id_setting(monkeypatch):
    dummy_settings = dataclasses.replace(settings, elevenlabs_voice_id="p9aflnsbBe1o0aDeQa97")
    monkeypatch.setattr(tts_mod, "settings", dummy_settings)

    provider = ElevenLabsProvider(api_key="test_key", client=MockElevenLabsClient())
    assert provider.voice_id == ELEVENLABS_VOICE_KANIKA
    assert provider.voice_name_display == "Kanika"


# =====================================================================
# 2. Synthesis & Multilingual Preservation Tests
# =====================================================================

def test_synthesize_to_file_writes_audio_and_records_latency(tmp_path, set_setting):
    # Pin the model: the real .env may set ELEVENLABS_MODEL_ID (e.g. the
    # laptop uses eleven_flash_v2_5), which must not change this test.
    set_setting("elevenlabs_model_id", "eleven_multilingual_v2")
    mock_client = MockElevenLabsClient(audio_chunks=[b"chunk_one_", b"chunk_two"])
    provider = ElevenLabsProvider(api_key="test_key", client=mock_client)

    out_file = str(tmp_path / "test_out.mp3")
    latency = provider.synthesize_to_file("Sat Sri Akal, ki haal aa?", out_file)

    assert latency >= 0.0
    assert os.path.exists(out_file)
    with open(out_file, "rb") as f:
        content = f.read()
    assert content == b"chunk_one_chunk_two"

    assert len(mock_client.converted_calls) == 1
    call = mock_client.converted_calls[0]
    assert call["voice_id"] == ELEVENLABS_VOICE_ANVI
    assert call["model_id"] == "eleven_multilingual_v2"
    assert call["output_format"] == "mp3_44100_128"
    assert "Sat Sri Akal" in call["text"]


def test_synthesize_preserves_punjabi_hindi_hinglish_characters(tmp_path):
    mock_client = MockElevenLabsClient()
    provider = ElevenLabsProvider(api_key="test_key", client=mock_client)

    phrases = [
        "ਸਤਿ ਸ਼੍ਰੀ ਅਕਾਲ ਜੀ",
        "नमस्ते, सब ठीक है?",
        "Ajj fer koi naya project shuru karna hai?",
    ]
    for p in phrases:
        out_file = str(tmp_path / f"test_{abs(hash(p))}.mp3")
        provider.synthesize_to_file(p, out_file)

    assert len(mock_client.converted_calls) == len(phrases)
    assert "ਸਤਿ ਸ਼੍ਰੀ ਅਕਾਲ ਜੀ" in mock_client.converted_calls[0]["text"]
    assert "नमस्ते" in mock_client.converted_calls[1]["text"]
    assert "Ajj fer koi" in mock_client.converted_calls[2]["text"]


def test_synthesize_empty_string_creates_empty_file_without_calling_api(tmp_path):
    mock_client = MockElevenLabsClient()
    provider = ElevenLabsProvider(api_key="test_key", client=mock_client)

    out_file = str(tmp_path / "empty.mp3")
    latency = provider.synthesize_to_file("   ", out_file)

    assert latency == 0.0
    assert os.path.exists(out_file)
    assert os.path.getsize(out_file) == 0
    assert len(mock_client.converted_calls) == 0


def test_synthesize_raises_text_to_speech_error_on_api_failure(tmp_path):
    mock_client = MockElevenLabsClient(raise_exc=RuntimeError("Rate limit exceeded 429"))
    provider = ElevenLabsProvider(api_key="test_key", client=mock_client)

    out_file = str(tmp_path / "error.mp3")
    with pytest.raises(TextToSpeechError, match="ElevenLabs synthesis failed"):
        provider.synthesize_to_file("Testing error handling", out_file)


def test_synthesize_without_api_key_raises_text_to_speech_error(monkeypatch, tmp_path):
    dummy_settings = dataclasses.replace(settings, elevenlabs_api_key="")
    monkeypatch.setattr(tts_mod, "settings", dummy_settings)

    provider = ElevenLabsProvider(api_key="")
    out_file = str(tmp_path / "no_key.mp3")
    with pytest.raises(TextToSpeechError, match="ELEVENLABS_API_KEY is not configured"):
        provider.synthesize_to_file("Testing no key", out_file)


def test_speak_synthesizes_and_plays(monkeypatch, tmp_path):
    mock_client = MockElevenLabsClient()
    provider = ElevenLabsProvider(api_key="test_key", client=mock_client)

    played = []
    monkeypatch.setattr(tts_mod, "_play_audio_file", lambda p: played.append(p))

    provider.speak("Hello Cyber")
    assert len(mock_client.converted_calls) == 1
    assert len(played) == 1


# =====================================================================
# 3. PlaybackController Integration Tests
# =====================================================================

def test_playback_controller_streams_with_elevenlabs(monkeypatch, tmp_path):
    mock_client = MockElevenLabsClient()
    provider = ElevenLabsProvider(api_key="test_key", client=mock_client)

    controller = PlaybackController(tts_provider=provider)
    played = []
    monkeypatch.setattr(controller, "_play_single_file", lambda p: (played.append(p), True)[1])

    success = controller.speak_text("Sat Sri Akal ji. Ajj weather kiven hai?")
    assert success is True
    assert len(mock_client.converted_calls) >= 1
    assert len(played) >= 1


# =====================================================================
# 4. Fallback Architecture Tests
# =====================================================================

def test_get_tts_provider_returns_elevenlabs_with_edge_fallback(monkeypatch):
    dummy_settings = dataclasses.replace(settings, tts_provider="elevenlabs")
    monkeypatch.setattr(tts_mod, "settings", dummy_settings)

    provider = get_tts_provider()
    assert isinstance(provider, FallbackTTS)
    assert isinstance(provider.primary, ElevenLabsProvider)
    # The secondary fallback is itself a FallbackTTS wrapping EdgeTTS and LocalPyttsx3TTS
    assert isinstance(provider.fallback, FallbackTTS)
    assert isinstance(provider.fallback.primary, EdgeTTS)
    assert isinstance(provider.fallback.fallback, LocalPyttsx3TTS)


def test_elevenlabs_failure_falls_back_to_edge_tts(monkeypatch, tmp_path):
    reset_elevenlabs_cooldown()

    failing_client = MockElevenLabsClient(raise_exc=RuntimeError("Paid plan required 402"))
    failing_primary = ElevenLabsProvider(api_key="test_key", client=failing_client)

    class MockEdgeTTS(EdgeTTS):
        def __init__(self):
            super().__init__()
            self.calls = []

        def synthesize_to_file(self, text: str, out_path: str) -> float:
            self.calls.append((text, out_path))
            with open(out_path, "wb") as f:
                f.write(b"edge_tts_audio_data")
            return 0.05

    mock_edge = MockEdgeTTS()
    fallback_chain = FallbackTTS(
        primary=failing_primary,
        fallback=mock_edge,
        cooldown=tts_mod._elevenlabs_cooldown,
        cooldown_seconds=30.0,
    )

    out_file = str(tmp_path / "fallback_test.mp3")
    latency = fallback_chain.synthesize_to_file("Testing multi-tier fallback", out_file)

    assert latency == 0.05
    assert len(mock_edge.calls) == 1
    assert os.path.exists(out_file)
    with open(out_file, "rb") as f:
        assert f.read() == b"edge_tts_audio_data"

    # Cooldown should now be active
    assert is_elevenlabs_fallback_active() is True

    # Next call skips ElevenLabs entirely and goes straight to EdgeTTS
    mock_edge.calls.clear()
    failing_client.converted_calls.clear()

    fallback_chain.synthesize_to_file("Second utterance during cooldown", out_file)
    assert len(failing_client.converted_calls) == 0  # skipped
    assert len(mock_edge.calls) == 1  # used fallback directly

    # Reset cooldown
    reset_elevenlabs_cooldown()
    assert is_elevenlabs_fallback_active() is False


# =====================================================================
# 5. Dashboard Summary Tests
# =====================================================================

def test_resolve_selected_voice_summary_for_elevenlabs(monkeypatch):
    dummy_settings = dataclasses.replace(
        settings,
        tts_provider="elevenlabs",
        elevenlabs_voice="anvi",
        elevenlabs_voice_id=ELEVENLABS_VOICE_ANVI,
    )
    monkeypatch.setattr(tts_mod, "settings", dummy_settings)
    tts_mod.reset_voice_summary_cache()
    reset_elevenlabs_cooldown()

    summary = resolve_selected_voice_summary()
    assert summary["provider"] == "elevenlabs"
    assert summary["voice"] == "Anvi"
    assert summary["voice_id"] == ELEVENLABS_VOICE_ANVI
    assert summary["fallback_provider"] == "edge (EdgeTTS)"
    assert summary["fallback_active"] is False
