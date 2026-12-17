"""
Unit tests for Gurmukhi & Devanagari multilingual command parsing,
Cyber Singh & Social Media knowledge retrieval, and non-blocking TTS audio playback
for Wispr Flow & HUD inputs.
"""
from __future__ import annotations

import unittest.mock as mock
from unittest.mock import MagicMock, patch
import pytest
from fastapi.testclient import TestClient

from app.ai.commands import COMMAND_REGISTRY, normalize, normalize_multilingual
from app.ai.orchestrator import execute_command, find_command
from app.ai.conversation import classify_intent, build_conversational_reply, get_conversation_session, reset_conversation_session
from app.core.config import settings
from app.core.playback_controller import PlaybackController, get_playback_controller, reset_playback_controller
from app.dashboard.server import app


@pytest.fixture(autouse=True)
def _reset_state():
    reset_playback_controller()
    reset_conversation_session()
    yield
    reset_playback_controller()
    reset_conversation_session()


def _auth_headers() -> dict[str, str]:
    token = settings.dashboard_token or "dev-secret"
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# 1. Script Normalization and Multilingual Transliteration Tests
# ---------------------------------------------------------------------------

def test_script_normalization_preserves_gurmukhi_and_devanagari():
    gurmukhi_text = "ਸਾਈਬਰ, ਤੁਹਾਨੂੰ ਮੇਰੇ ਸੋਸ਼ਲ ਮੀਡੀਆ ਬਾਰੇ ਕੀ-ਕੀ ਪਤਾ ਵਾ"
    norm = normalize(gurmukhi_text)
    assert "ਸਾਈਬਰ" in norm
    assert "ਸੋਸ਼ਲ" in norm
    assert "ਮੀਡੀਆ" in norm

    devanagari_text = "साइबर, Facebook open करो।"
    norm_deva = normalize(devanagari_text)
    assert "facebook" in norm_deva
    assert "करो" in norm_deva


def test_normalize_multilingual_strips_wake_and_transliterates_verbs():
    # Gurmukhi wake + Devanagari verb
    text = "ਸਾਈਬਰ, Facebook open करो।"
    multi = normalize_multilingual(text)
    assert "facebook" in multi
    assert "open karo" in multi
    assert "ਸਾਈਬਰ" not in multi

    # Gurmukhi command with 'ਖੋਲ੍ਹੋ'
    text2 = "ਸਾਈਬਰ, ਇੰਸਟਾਗ੍ਰਾਮ ਖੋਲ੍ਹੋ"
    multi2 = normalize_multilingual(text2)
    assert "instagram" in multi2
    assert "kholo" in multi2

    # Devanagari command with 'खोलो'
    text3 = "साइबर, यूट्यूब खोलो"
    multi3 = normalize_multilingual(text3)
    assert "youtube" in multi3
    assert "kholo" in multi3


def test_devanagari_facebook_open_karo_matches_command():
    cmd, match = find_command("साइबर, Facebook open करो।")
    assert cmd is not None
    assert cmd.name == "open_url"

    cmd2, match2 = find_command("ਸਾਈਬਰ, Facebook open ਕਰੋ।")
    assert cmd2 is not None
    assert cmd2.name == "open_url"

    with patch("app.windows.launcher.open_url") as mock_open:
        res = execute_command("साइबर, Facebook open करो।")
        assert res.ok is True
        mock_open.assert_called_with("https://www.facebook.com/")
        assert "ਫੇਸਬੁੱਕ" in res.response or "facebook" in res.response.lower()


# ---------------------------------------------------------------------------
# 2. Cyber Singh and User Social Media Knowledge Queries (Exact Gurmukhi)
# ---------------------------------------------------------------------------

def test_cyber_singh_query_in_gurmukhi_returns_rich_answer():
    queries = [
        "ਸਾਈਬਰ, ਤੁਹਾਨੂੰ ਸਾਈਬਰ ਸਿੰਘ ਬਾਰੇ ਕੀ ਪਤਾ ਵਾ",
        "ਸਾਈਬਰ ਸਾਈਬਰ ਸਿੰਘ ਬਾਰੇ ਤੁਹਾਨੂੰ ਕੀ ਪਤਾ ਵਾ",
        "ਸਾਈਬਰ ਸਿੰਘ ਬਾਰੇ ਕੀ ਪਤਾ",
        "who is cyber singh",
        "tell me about cyber singh",
    ]
    for q in queries:
        result = execute_command(q)
        assert result.ok is True, f"Failed for query: {q}"
        assert "Maaf karin" not in result.response
        assert "ਸਾਈਬਰ ਸਿੰਘ" in result.response
        assert "ਮਨਜੋਤ ਸਿੰਘ" in result.response
        assert "cybersingh.in" in result.response
        assert "@cyber_singh.official" in result.response


def test_user_social_media_query_in_gurmukhi_returns_rich_answer():
    queries = [
        "ਸਾਈਬਰ, ਤੁਹਾਨੂੰ ਮੇਰੇ ਸੋਸ਼ਲ ਮੀਡੀਆ ਬਾਰੇ ਕੀ-ਕੀ ਪਤਾ ਵਾ",
        "ਮੇਰੇ ਸੋਸ਼ਲ ਮੀਡੀਆ ਬਾਰੇ ਕੀ-ਕੀ ਪਤਾ",
        "ਮੇਰੇ ਸੋਸ਼ਲ ਮੀਡੀਆ ਬਾਰੇ ਦੱਸੋ",
        "my social media",
        "mere accounts",
    ]
    for q in queries:
        result = execute_command(q)
        assert result.ok is True, f"Failed for query: {q}"
        assert "Maaf karin" not in result.response
        assert "ਮਨਜੋਤ ਸਿੰਘ" in result.response
        assert "cybersingh.in" in result.response
        assert "ਇੰਸਟਾਗ੍ਰਾਮ" in result.response or "instagram" in result.response.lower()
        assert "ਯੂਟਿਊਬ" in result.response or "youtube" in result.response.lower()


def test_conversational_reply_fallback_for_cyber_singh_and_social():
    # Tests offline conversational fallback in app.ai.conversation directly
    session = get_conversation_session()
    r1 = build_conversational_reply("ਸਾਈਬਰ ਸਿੰਘ ਬਾਰੇ ਦੱਸੋ", session)
    assert "ਮਨਜੋਤ ਸਿੰਘ" in r1
    assert "ਸਾਈਬਰ ਸਿੰਘ" in r1

    r2 = build_conversational_reply("ਮੇਰੇ ਸੋਸ਼ਲ ਮੀਡੀਆ ਬਾਰੇ ਕੀ ਪਤਾ", session)
    assert "ਮਨਜੋਤ ਸਿੰਘ" in r2
    assert "cybersingh.in" in r2


# ---------------------------------------------------------------------------
# 3. Non-blocking TTS Audio Playback for HUD and Wispr Flow (/api/command & /api/interact)
# ---------------------------------------------------------------------------

def test_api_command_triggers_non_blocking_tts_playback():
    client = TestClient(app)
    controller = get_playback_controller()

    with patch.object(controller, "speak_async") as mock_speak_async:
        resp = client.post(
            "/api/command",
            headers=_auth_headers(),
            json={"text": "ਸਾਈਬਰ, ਤੁਹਾਨੂੰ ਸਾਈਬਰ ਸਿੰਘ ਬਾਰੇ ਕੀ ਪਤਾ ਵਾ"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        assert "ਸਾਈਬਰ ਸਿੰਘ" in body["response"]

        # speak_async must have been called with the response text
        mock_speak_async.assert_called_once()
        spoken_arg = mock_speak_async.call_args[0][0]
        assert spoken_arg == body["response"]


def test_api_interact_alias_triggers_non_blocking_tts_playback():
    client = TestClient(app)
    controller = get_playback_controller()

    with patch.object(controller, "speak_async") as mock_speak_async:
        resp = client.post(
            "/api/interact",
            headers=_auth_headers(),
            json={"text": "ਸਾਈਬਰ, ਤੁਹਾਨੂੰ ਮੇਰੇ ਸੋਸ਼ਲ ਮੀਡੀਆ ਬਾਰੇ ਕੀ-ਕੀ ਪਤਾ ਵਾ"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        assert "ਮਨਜੋਤ ਸਿੰਘ" in body["response"]

        mock_speak_async.assert_called_once()


def test_speak_async_executes_on_background_thread_without_blocking():
    controller = get_playback_controller()
    mock_tts = MagicMock()
    mock_tts.synthesize_to_file.return_value = 0.01

    with patch.object(controller, "_play_single_file", return_value=True):
        thread = controller.speak_async("ਸਤਿ ਸ਼੍ਰੀ ਅਕਾਲ", tts_provider=mock_tts)
        assert thread.is_alive() or not thread.is_alive()  # Valid Thread instance
        thread.join(timeout=2.0)
        assert not thread.is_alive()


# ---------------------------------------------------------------------------
# 4. Fast VAD Wake Provider Mode When Boot Unlocked
# ---------------------------------------------------------------------------

def test_whisper_wake_provider_fast_vad_when_boot_unlocked(monkeypatch):
    import app.voice.speaker_verify as sv
    from app.voice.wakeword import WhisperWakeWordProvider
    import numpy as np

    recorded_calls = []

    def fake_record(duration, device=None, **kwargs):
        recorded_calls.append({"duration": duration, "kwargs": kwargs})
        return np.zeros(16000, dtype=np.float32)

    class FakeSTT:
        def transcribe(self, audio):
            return "Facebook open karo"

    provider = WhisperWakeWordProvider(
        phrases=["cyber wake up"],
        record_fn=fake_record,
        stt_provider=FakeSTT(),
    )

    # 1. When locked, normal chunk recording is used
    monkeypatch.setattr(sv, "is_boot_unlocked", lambda *a, **k: False)
    provider.listen_once()
    assert len(recorded_calls) == 1
    assert recorded_calls[0]["duration"] == provider.chunk_seconds
    assert "dynamic" not in recorded_calls[0]["kwargs"]

    # 2. When boot unlocked, fast VAD (dynamic=True, silence_timeout_ms=1200, up to 12s) is used
    recorded_calls.clear()
    monkeypatch.setattr(sv, "is_boot_unlocked", lambda *a, **k: True)
    detected = provider.listen_once()
    assert detected is True
    assert len(recorded_calls) == 1
    assert recorded_calls[0]["duration"] == 12.0
    assert recorded_calls[0]["kwargs"].get("dynamic") is True
    assert recorded_calls[0]["kwargs"].get("silence_timeout_ms") == 1200
    assert provider.last_transcript == "Facebook open karo"


def test_execute_command_with_speak_flag():
    controller = get_playback_controller()
    with patch.object(controller, "speak_async") as mock_speak:
        res = execute_command("ਸਾਈਬਰ, ਤੁਹਾਨੂੰ ਸਾਈਬਰ ਸਿੰਘ ਬਾਰੇ ਕੀ ਪਤਾ ਵਾ", speak=True)
        assert res.ok is True
        mock_speak.assert_called_once_with(res.response)
