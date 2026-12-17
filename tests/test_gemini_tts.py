"""
Gemini TTS (TTS_PROVIDER=gemini): Cyber's natural Punjabi voice.

Edge TTS has no Punjabi voice. Gemini TTS samples (Kore / Aoede) were
generated on the real laptop on 2026-09-25 with gemini-3.8-flash-tts;
the same request shape is used here. Any Gemini failure must fall back
to the existing Edge chain so Cyber never goes silent.
"""
from __future__ import annotations

import base64
import struct
import wave

import pytest

from app.core.config import settings
from app.voice import tts
from app.voice.errors import TextToSpeechError

FAKE_KEY = "test-key-not-real"
PCM = struct.pack("<4h", 0, 1000, -1000, 0)


class FakeResp:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self._body = body or {}
        self.text = str(self._body)

    def json(self):
        return self._body


def audio_body(raw: bytes, mime="audio/L16;codec=pcm;rate=24000"):
    return {"candidates": [{"content": {"parts": [{"inlineData": {
        "mimeType": mime, "data": base64.b64encode(raw).decode()}}]}}]}


class FakeClient:
    def __init__(self, resp):
        self.resp = resp
        self.calls = []

    def post(self, url, headers=None, json=None):
        self.calls.append((url, headers, json))
        return self.resp


@pytest.fixture(autouse=True)
def _clean_cooldowns():
    tts.reset_gemini_tts_cooldown()
    tts.reset_edge_cooldown()
    tts.clear_gurmukhi_cache()
    yield
    tts.reset_gemini_tts_cooldown()
    tts.reset_edge_cooldown()


def test_pcm_reply_is_written_as_playable_wav(tmp_path):
    client = FakeClient(FakeResp(200, audio_body(PCM)))
    out = tmp_path / "chunk.mp3"  # PlaybackController's temp naming
    latency = tts.GeminiTTS(api_key=FAKE_KEY, client=client).synthesize_to_file("Sat Sri Akal ji", str(out))
    assert latency >= 0
    with wave.open(str(out), "rb") as wf:
        assert (wf.getnchannels(), wf.getsampwidth(), wf.getframerate()) == (1, 2, 24000)
        assert wf.readframes(4) == PCM


def test_request_uses_selected_voice_style_and_header_key(tmp_path):
    client = FakeClient(FakeResp(200, audio_body(PCM)))
    tts.GeminiTTS(voice="Aoede", api_key=FAKE_KEY, client=client, script="roman").synthesize_to_file(
        "Dasso ki haal aa?", str(tmp_path / "a.wav"))
    url, headers, payload = client.calls[0]
    assert url.endswith("/models/gemini-3.8-flash-tts:generateContent")
    assert FAKE_KEY not in url and headers["x-goog-api-key"] == FAKE_KEY
    cfg = payload["generationConfig"]
    assert cfg["responseModalities"] == ["AUDIO"]
    assert cfg["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"] == "Aoede"
    text = payload["contents"][0]["parts"][0]["text"]
    assert "Dasso ki haal aa" in text


def test_wav_reply_is_passed_through(tmp_path):
    riff = tts.pcm16_to_wav_bytes(PCM, 16000)
    out = tmp_path / "x.wav"
    tts.GeminiTTS(api_key=FAKE_KEY, client=FakeClient(FakeResp(200, audio_body(riff, "audio/wav")))
                  ).synthesize_to_file("hi", str(out))
    assert out.read_bytes() == riff


@pytest.mark.parametrize("resp", [
    FakeResp(429, {"error": {"code": 429, "message": "quota"}}),
    FakeResp(200, {"candidates": []}),
    FakeResp(200, audio_body(b"")),
])
def test_quota_or_empty_reply_raises_tts_error_without_key(tmp_path, resp):
    with pytest.raises(TextToSpeechError) as err:
        tts.GeminiTTS(api_key=FAKE_KEY, client=FakeClient(resp)).synthesize_to_file("hi", str(tmp_path / "a.wav"))
    assert FAKE_KEY not in str(err.value)


def test_missing_key_raises_before_any_request(tmp_path):
    client = FakeClient(FakeResp(200, audio_body(PCM)))
    with pytest.raises(TextToSpeechError):
        tts.GeminiTTS(api_key="", client=client).synthesize_to_file("hi", str(tmp_path / "a.wav"))
    assert client.calls == []


def test_settings_choose_voice_and_model():
    object.__setattr__(settings, "gemini_tts_voice", "Aoede")
    object.__setattr__(settings, "gemini_tts_model", "gemini-3.8-flash-lite-tts")
    try:
        g = tts.GeminiTTS(api_key=FAKE_KEY)
        assert (g.voice, g.model) == ("Aoede", "gemini-3.8-flash-lite-tts")
    finally:
        object.__setattr__(settings, "gemini_tts_voice", "")
        object.__setattr__(settings, "gemini_tts_model", "")
    g = tts.GeminiTTS(api_key=FAKE_KEY)
    assert (g.voice, g.model) == ("Kore", "gemini-3.8-flash-tts")


def test_provider_gemini_builds_chain_with_edge_fallback():
    old = settings.tts_provider
    object.__setattr__(settings, "tts_provider", "gemini")
    try:
        p = tts.get_tts_provider()
    finally:
        object.__setattr__(settings, "tts_provider", old)
    assert isinstance(p, tts.FallbackTTS) and isinstance(p.primary, tts.GeminiTTS)
    # Gemini -> offline Punjabi (MMS) -> Edge -> local
    assert isinstance(p.fallback, tts.FallbackTTS) and isinstance(p.fallback.primary, tts.MmsPunjabiTTS)
    assert isinstance(p.fallback.fallback.primary, tts.EdgeTTS)
    assert p.cooldown is tts._gemini_tts_cooldown
    assert p.cooldown_seconds == tts.GEMINI_TTS_RETRY_SECONDS


def test_gemini_failure_falls_back_to_edge_and_skips_gemini_for_a_while(tmp_path):
    class Rec(tts.TTSProvider):
        def __init__(self):
            self.texts = []

        def speak(self, text):
            self.texts.append(text)

        def synthesize_to_file(self, text, out_path):
            self.texts.append(text)
            return 0.0

    client = FakeClient(FakeResp(429, {"error": {"code": 429}}))
    edge = Rec()
    chain = tts.FallbackTTS(tts.GeminiTTS(api_key=FAKE_KEY, client=client), edge,
                            cooldown=tts._gemini_tts_cooldown,
                            cooldown_seconds=tts.GEMINI_TTS_RETRY_SECONDS)
    chain.synthesize_to_file("pehla", str(tmp_path / "1.mp3"))
    assert edge.texts == ["pehla"] and tts.is_gemini_tts_fallback_active()
    n_calls = len(client.calls)
    chain.synthesize_to_file("dooja", str(tmp_path / "2.mp3"))
    assert edge.texts == ["pehla", "dooja"]
    assert len(client.calls) == n_calls  # Gemini skipped during cooldown


def test_dashboard_voice_summary_for_gemini():
    old = settings.tts_provider
    object.__setattr__(settings, "tts_provider", "gemini")
    tts.reset_voice_summary_cache()
    try:
        s = tts.resolve_selected_voice_summary()
    finally:
        object.__setattr__(settings, "tts_provider", old)
        tts.reset_voice_summary_cache()
    assert s["provider"] == "gemini" and s["voice"] == "Kore"
    assert s["fallback_provider"] == "offline Punjabi (MMS) -> edge (EdgeTTS)"


def test_settings_snapshot_and_env_example_document_gemini_tts():
    from pathlib import Path

    snap = settings.redacted()
    assert "gemini_tts_voice" in snap and "gemini_tts_model" in snap
    env = (Path(__file__).resolve().parents[1] / ".env.example").read_text(encoding="utf-8")
    assert "GEMINI_TTS_VOICE=" in env and "GEMINI_TTS_MODEL=" in env
    assert '"gemini" = Google Gemini TTS' in env


# ------------------------------------------------ Gurmukhi (user's pick)

GURMUKHI = "ਸਤ ਸ੍ਰੀ ਅਕਾਲ ਜੀ! ਦੱਸੋ ਕੀ ਹਾਲ ਆ?"


def text_body(text):
    return {"candidates": [{"content": {"parts": [{"text": text}]}}]}


class RoutingClient:
    """TTS model URL -> audio; anything else (the text model) -> `text_resp`."""

    def __init__(self, text_resp):
        self.text_resp = text_resp
        self.calls = []

    def post(self, url, headers=None, json=None):
        self.calls.append((url, headers, json))
        if "-tts:" in url:
            return FakeResp(200, audio_body(PCM))
        return self.text_resp


def _spoken_text(client):
    tts_calls = [c for c in client.calls if "-tts:" in c[0]]
    assert len(tts_calls) == 1
    return tts_calls[0][2]["contents"][0]["parts"][0]["text"]


def test_default_script_is_gurmukhi():
    assert tts.GeminiTTS(api_key=FAKE_KEY).script == "gurmukhi"
    assert settings.gemini_tts_script == "gurmukhi"


def test_roman_reply_is_spoken_in_gurmukhi(tmp_path):
    client = RoutingClient(FakeResp(200, text_body(GURMUKHI)))
    tts.GeminiTTS(api_key=FAKE_KEY, client=client).synthesize_to_file(
        "Sat Sri Akal ji! Dasso ki haal aa?", str(tmp_path / "a.mp3"))
    assert _spoken_text(client) == GURMUKHI
    url, headers, payload = client.calls[0]
    assert "-tts:" not in url and FAKE_KEY not in url
    prompt = payload["contents"][0]["parts"][0]["text"]
    assert prompt.startswith(tts.GEMINI_TTS_TRANSLIT_PROMPT)
    assert prompt.endswith("Sat Sri Akal ji! Dasso ki haal aa?")


@pytest.mark.parametrize("text_resp", [
    FakeResp(429, {"error": {"code": 429}}),           # quota
    FakeResp(200, text_body("Sat Sri Akal ji")),        # not Gurmukhi
    FakeResp(200, text_body("ਕ" * 500)),                # rambling answer
    FakeResp(200, {"candidates": []}),                  # empty
])
def test_bad_rewrite_speaks_the_original_text(tmp_path, text_resp):
    client = RoutingClient(text_resp)
    tts.GeminiTTS(api_key=FAKE_KEY, client=client).synthesize_to_file(
        "Dasso ki haal aa?", str(tmp_path / "a.mp3"))
    assert _spoken_text(client) == "Dasso ki haal aa?"


def test_rewrite_is_skipped_for_gurmukhi_or_roman_mode(tmp_path):
    client = RoutingClient(FakeResp(200, text_body(GURMUKHI)))
    tts.GeminiTTS(api_key=FAKE_KEY, client=client).synthesize_to_file(GURMUKHI, str(tmp_path / "a.mp3"))
    tts.GeminiTTS(api_key=FAKE_KEY, client=client, script="roman").synthesize_to_file(
        "Dasso ki haal aa?", str(tmp_path / "b.mp3"))
    assert all("-tts:" in c[0] for c in client.calls)  # no text-model call at all


def test_repeated_reply_uses_cache(tmp_path):
    client = RoutingClient(FakeResp(200, text_body(GURMUKHI)))
    g = tts.GeminiTTS(api_key=FAKE_KEY, client=client)
    g.synthesize_to_file("Haan ji?", str(tmp_path / "a.mp3"))
    g.synthesize_to_file("Haan ji?", str(tmp_path / "b.mp3"))
    assert len([c for c in client.calls if "-tts:" not in c[0]]) == 1


def test_env_example_documents_script():
    from pathlib import Path

    env = (Path(__file__).resolve().parents[1] / ".env.example").read_text(encoding="utf-8")
    assert "GEMINI_TTS_SCRIPT=gurmukhi" in env
    assert "gemini_tts_script" in settings.redacted()
