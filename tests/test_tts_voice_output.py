"""
Tests for the TTS voice-output patch: en-US (never en-IN) as the default
locale, a natural-sounding en-US female neural voice as the default
"edge" voice, TTS_RATE/TTS_VOLUME controlling speaking pace/loudness,
automatic fallback from "edge" to the local pyttsx3 provider when edge
fails, and the dashboard reporting the actually-selected voice/provider.

IMPORTANT: this patch touches ONLY text-to-speech output. It must not
change wake-word detection, microphone recording, command recognition,
launcher security, permissions, or the 10-second command window --
those are covered by tests/test_phase3.py, test_phase4.py, and
test_phase5.py and are intentionally left untouched here.

Run with:

    pytest -q
"""
from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import DEFAULT_TTS_RATE, Settings, settings  # noqa: E402
from app.dashboard.server import app  # noqa: E402
from app.voice.errors import TextToSpeechError  # noqa: E402
import app.voice.tts as tts_mod  # noqa: E402
from app.voice.tts import (  # noqa: E402
    DEFAULT_EDGE_FEMALE_VOICE,
    EdgeTTS,
    FallbackTTS,
    LocalPyttsx3TTS,
    _default_edge_voice,
    edge_rate_percent,
    edge_volume_percent,
    get_tts_provider,
    resolve_selected_voice_summary,
)


def _auth_headers():
    return {"Authorization": f"Bearer {settings.dashboard_token}"}


# ---------------------------------------------------------------------
# Locale defaults: en-US only, en-IN must never be the default anywhere
# ---------------------------------------------------------------------

def test_settings_default_voice_language_is_en_us(monkeypatch):
    monkeypatch.delenv("VOICE_LANGUAGE", raising=False)
    s = Settings()
    assert s.voice_language == "en-US"
    assert s.voice_language.lower() != "en-in"


def test_settings_default_tts_provider_is_edge(monkeypatch):
    monkeypatch.delenv("TTS_PROVIDER", raising=False)
    s = Settings()
    assert s.tts_provider == "edge"


def test_settings_default_voice_gender_is_still_female(monkeypatch):
    monkeypatch.delenv("VOICE_GENDER", raising=False)
    assert Settings().voice_gender == "female"


def test_default_edge_voice_is_en_us_jenny_neural_not_indian():
    # With the new default locale (en-US) and default gender (female),
    # the resolved edge voice must be the en-US neural voice.
    voice = _default_edge_voice("en-US", "female")
    assert voice == "en-US-JennyNeural"
    assert DEFAULT_EDGE_FEMALE_VOICE == "en-US-JennyNeural"
    assert "en-IN" not in voice
    assert "Neerja" not in voice


def test_edge_tts_with_default_settings_never_selects_en_in(monkeypatch):
    fake_settings = dataclasses.replace(
        settings, voice_language="en-US", voice_gender="female", tts_voice=""
    )
    monkeypatch.setattr(tts_mod, "settings", fake_settings)
    provider = EdgeTTS()
    assert provider.voice == "en-US-JennyNeural"
    assert "en-IN" not in provider.voice


def test_edge_tts_still_supports_en_in_when_explicitly_requested():
    # Explicitly asking for en-IN (not the default) must still work --
    # this patch narrows the DEFAULT, not what's selectable.
    provider = EdgeTTS(voice=None, gender="female", language="en-IN")
    assert provider.voice == "en-IN-NeerjaNeural"


# ---------------------------------------------------------------------
# TTS_RATE="normal" / numeric / blank parsing
# ---------------------------------------------------------------------

def test_tts_rate_normal_resolves_to_default_rate(monkeypatch):
    monkeypatch.setenv("TTS_RATE", "normal")
    assert Settings().tts_rate == DEFAULT_TTS_RATE
    monkeypatch.delenv("TTS_RATE", raising=False)


def test_tts_rate_default_keyword_also_resolves_to_default_rate(monkeypatch):
    monkeypatch.setenv("TTS_RATE", "Default")
    assert Settings().tts_rate == DEFAULT_TTS_RATE
    monkeypatch.delenv("TTS_RATE", raising=False)


def test_tts_rate_numeric_still_works(monkeypatch):
    monkeypatch.setenv("TTS_RATE", "200")
    assert Settings().tts_rate == 200
    monkeypatch.delenv("TTS_RATE", raising=False)


def test_tts_rate_blank_resolves_to_default(monkeypatch):
    monkeypatch.delenv("TTS_RATE", raising=False)
    monkeypatch.delenv("VOICE_RATE", raising=False)
    assert Settings().tts_rate == DEFAULT_TTS_RATE


def test_tts_rate_garbage_falls_back_to_default_instead_of_crashing(monkeypatch):
    monkeypatch.setenv("TTS_RATE", "not-a-number")
    assert Settings().tts_rate == DEFAULT_TTS_RATE
    monkeypatch.delenv("TTS_RATE", raising=False)


def test_tts_volume_accepts_new_name(monkeypatch):
    monkeypatch.delenv("VOICE_VOLUME", raising=False)
    monkeypatch.setenv("TTS_VOLUME", "0.7")
    assert Settings().voice_volume == 0.7
    monkeypatch.delenv("TTS_VOLUME", raising=False)


def test_tts_volume_falls_back_to_legacy_voice_volume_name(monkeypatch):
    monkeypatch.delenv("TTS_VOLUME", raising=False)
    monkeypatch.setenv("VOICE_VOLUME", "0.4")
    assert Settings().voice_volume == 0.4
    monkeypatch.delenv("VOICE_VOLUME", raising=False)


# ---------------------------------------------------------------------
# Edge-tts prosody percentage translation
# ---------------------------------------------------------------------

@pytest.mark.parametrize(
    "rate,expected",
    [
        (None, "+0%"),
        (0, "+0%"),
        # TTS_RATE unset or "normal" resolves to DEFAULT_TTS_RATE, which is
        # deliberately synthesized a few percent slower than the neural
        # voice's own baseline -- that is what makes it sound conversational
        # out of the box. See tts.DEFAULT_EDGE_RATE_PERCENT.
        (DEFAULT_TTS_RATE, "-4%"),
        (DEFAULT_TTS_RATE * 2, "+50%"),  # clamped
        (0.001, "-50%"),  # near-zero rate clamps to -50%
    ],
)
def test_edge_rate_percent(rate, expected):
    assert edge_rate_percent(rate) == expected


def test_edge_rate_percent_honours_an_explicitly_configured_rate():
    """The conversational nudge applies ONLY at the default rate -- an
    explicit words-per-minute value is translated exactly as written."""
    assert edge_rate_percent(200) == "+14%"  # round((200-175)/175*100)
    assert edge_rate_percent(DEFAULT_TTS_RATE - 1) != "-4%"


@pytest.mark.parametrize(
    "volume,expected",
    [
        (None, "+0%"),
        (1.0, "+0%"),
        (0.5, "-50%"),
        (0.0, "-100%"),
        (1.5, "+0%"),  # clamped to 1.0 first
    ],
)
def test_edge_volume_percent(volume, expected):
    assert edge_volume_percent(volume) == expected


def test_edge_tts_speak_passes_rate_and_volume_to_communicate(monkeypatch):
    calls = {}

    class FakeCommunicate:
        def __init__(self, text, voice, rate=None, volume=None):
            calls["text"] = text
            calls["voice"] = voice
            calls["rate"] = rate
            calls["volume"] = volume

        async def save(self, out_path):
            Path(out_path).write_bytes(b"fake-mp3")

    fake_edge_tts = type("FakeEdgeTTSModule", (), {"Communicate": FakeCommunicate})
    monkeypatch.setitem(sys.modules, "edge_tts", fake_edge_tts)

    played = {}
    monkeypatch.setattr(
        tts_mod, "_play_audio_file", lambda path: played.__setitem__("path", path)
    )

    provider = EdgeTTS(voice="en-US-JennyNeural", rate=200, volume=0.5)
    provider.speak("hello")

    # "hello" is humanized to "hello." before synthesis -- speak() always
    # rewrites for the ear; see test_tts_natural_voice.py.
    assert calls["text"] == "hello."
    assert calls["voice"] == "en-US-JennyNeural"
    assert calls["rate"] == "+14%"  # round((200-175)/175*100) == 14
    assert calls["volume"] == "-50%"
    assert played["path"]


# ---------------------------------------------------------------------
# Automatic edge -> local fallback
# ---------------------------------------------------------------------

class _FakeProvider:
    def __init__(self, raise_error: TextToSpeechError | None = None):
        self.raise_error = raise_error
        self.spoken = []

    def speak(self, text: str) -> None:
        if self.raise_error is not None:
            raise self.raise_error
        self.spoken.append(text)


def test_fallback_tts_uses_primary_when_it_succeeds():
    primary = _FakeProvider()
    fallback = _FakeProvider()
    FallbackTTS(primary, fallback).speak("hi")
    assert primary.spoken == ["hi"]
    assert fallback.spoken == []


def test_fallback_tts_falls_back_to_local_when_primary_fails():
    primary = _FakeProvider(raise_error=TextToSpeechError("no internet"))
    fallback = _FakeProvider()
    FallbackTTS(primary, fallback).speak("hi")
    assert fallback.spoken == ["hi"]


def test_fallback_tts_raises_fallback_error_when_both_fail():
    primary = _FakeProvider(raise_error=TextToSpeechError("no internet"))
    fallback = _FakeProvider(raise_error=TextToSpeechError("no voices installed"))
    with pytest.raises(TextToSpeechError, match="no voices installed"):
        FallbackTTS(primary, fallback).speak("hi")


def test_get_tts_provider_edge_wraps_in_fallback_to_local(monkeypatch):
    fake_settings = dataclasses.replace(settings, tts_provider="edge")
    monkeypatch.setattr(tts_mod, "settings", fake_settings)
    provider = get_tts_provider()
    assert isinstance(provider, FallbackTTS)
    assert isinstance(provider.primary, EdgeTTS)
    assert isinstance(provider.fallback, LocalPyttsx3TTS)


def test_get_tts_provider_local_stays_plain_local_no_fallback_wrapper(monkeypatch):
    fake_settings = dataclasses.replace(settings, tts_provider="local")
    monkeypatch.setattr(tts_mod, "settings", fake_settings)
    provider = get_tts_provider()
    assert isinstance(provider, LocalPyttsx3TTS)
    assert not isinstance(provider, FallbackTTS)


def test_get_tts_provider_unknown_still_raises_clear_error(monkeypatch):
    fake_settings = dataclasses.replace(settings, tts_provider="nonsense")
    monkeypatch.setattr(tts_mod, "settings", fake_settings)
    with pytest.raises(TextToSpeechError, match="Unknown TTS_PROVIDER"):
        get_tts_provider()


# ---------------------------------------------------------------------
# Dashboard-facing "actual selected voice" summary
# ---------------------------------------------------------------------

def test_resolve_selected_voice_summary_for_edge_defaults(monkeypatch):
    fake_settings = dataclasses.replace(
        settings, tts_provider="edge", voice_language="en-US", voice_gender="female", tts_voice=""
    )
    monkeypatch.setattr(tts_mod, "settings", fake_settings)
    summary = resolve_selected_voice_summary()
    assert summary["provider"] == "edge"
    assert summary["voice"] == "en-US-JennyNeural"
    assert summary["language"] == "en-US"
    assert summary["gender"] == "female"
    assert summary["fallback_provider"] == "local (pyttsx3)"


def test_resolve_selected_voice_summary_never_defaults_to_indian_voice(monkeypatch):
    fake_settings = dataclasses.replace(
        settings, tts_provider="edge", voice_language="en-US", voice_gender="female", tts_voice=""
    )
    monkeypatch.setattr(tts_mod, "settings", fake_settings)
    summary = resolve_selected_voice_summary()
    assert "en-IN" not in summary["voice"]
    assert "Neerja" not in summary["voice"]


def test_dashboard_status_endpoint_reports_tts_summary():
    client = TestClient(app)
    res = client.get("/api/status", headers=_auth_headers())
    assert res.status_code == 200
    body = res.json()
    assert "tts" in body
    for key in ("provider", "voice", "language", "gender"):
        assert key in body["tts"]
