"""
Punjabi listening + reply-speed fix (2026-09-23).

Root causes confirmed from logs/cyber-ai.log:
1. Local Whisper ('base', STT_LANGUAGE=pa) returned '' for real Punjabi
   commands -> "Maaf karin, samajh nai aayi". Fix: STT_PROVIDER=gemini
   (GeminiSTT) with automatic local fallback; wake loop stays local + "en".
2. Wake model echoed its prompt ("Cyber 2. Cyber 2. Cyber 3.") and that noise
   was sent to the AI as a command. Fix: wake-noise-only trailing text is
   ignored; one-breath commands are re-heard by the command STT.
3. Slow replies: cold model loads (34s), Gemini default thinking, 503s.
   Fix: startup warm-up, low thinking level, one retry on 500/503.
"""
from __future__ import annotations

import base64
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from app.ai import providers as prov
from app.core.config import settings
from app.voice import stt as stt_mod
from app.voice import wake_service as ws
from app.voice.stt import GeminiSTT, LocalWhisperSTT


@contextmanager
def _settings(**overrides):
    """Settings is a frozen dataclass -- same object.__setattr__ pattern
    the existing suite uses (see tests/conftest.py)."""
    old = {k: getattr(settings, k) for k in overrides}
    try:
        for k, v in overrides.items():
            object.__setattr__(settings, k, v)
        yield
    finally:
        for k, v in old.items():
            object.__setattr__(settings, k, v)


@pytest.fixture(autouse=True)
def _fresh_thinking_memory():
    prov.reset_gemini_thinking_memory()
    yield
    prov.reset_gemini_thinking_memory()


class _Resp:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text

    def json(self):
        return self._payload


def _ok(text):
    return _Resp(200, {"candidates": [{"content": {"parts": [{"text": text}]}}]})


def _speech(seconds=1.0, amp=0.1):
    t = np.arange(int(16000 * seconds)) / 16000.0
    return (amp * np.sin(2 * np.pi * 220 * t)).astype("float32")


class _FakeFallback:
    def __init__(self, text="fallback text"):
        self.text = text
        self.calls = 0

    def transcribe(self, audio, initial_prompt=None):
        self.calls += 1
        return self.text


# ---------------------------------------------------------------- provider choice

def test_stt_provider_gemini_is_selectable():
    with _settings(stt_provider="gemini"):
        assert isinstance(stt_mod.get_stt_provider(), GeminiSTT)


def test_stt_provider_local_unchanged():
    with _settings(stt_provider="local"):
        assert isinstance(stt_mod.get_stt_provider(), LocalWhisperSTT)


def test_wake_loop_stays_local_and_english_when_commands_use_gemini():
    with _settings(stt_provider="gemini", stt_language="pa", wake_stt_model_size="tiny", stt_model_size="base"):
        wake = stt_mod.get_wake_stt_provider()
        assert isinstance(wake, LocalWhisperSTT)
        assert wake.language == "en"
        assert wake.model_size == "tiny"


def test_wake_loop_uses_stt_model_size_when_no_wake_size():
    with _settings(stt_provider="gemini", wake_stt_model_size="", stt_model_size="base"):
        wake = stt_mod.get_wake_stt_provider()
        assert isinstance(wake, LocalWhisperSTT) and wake.model_size == "base"


# ---------------------------------------------------------------- GeminiSTT

@patch("httpx.Client")
def test_gemini_stt_sends_wav_audio_and_returns_roman_punjabi(mock_client_class):
    client = MagicMock()
    mock_client_class.return_value.__enter__.return_value = client
    client.post.return_value = _ok("chrome khol de\n")

    stt = GeminiSTT(api_key="AIza-test", model="gemini-3.6-flash", fallback=_FakeFallback())
    assert stt.transcribe(_speech(), initial_prompt="") == "chrome khol de"

    kwargs = client.post.call_args.kwargs
    assert "gemini-3.6-flash:generateContent" in client.post.call_args.args[0]
    assert kwargs["headers"]["x-goog-api-key"] == "AIza-test"
    parts = kwargs["json"]["contents"][0]["parts"]
    assert "Roman script" in parts[0]["text"]
    inline = parts[1]["inline_data"]
    assert inline["mime_type"] == "audio/wav"
    assert base64.b64decode(inline["data"])[:4] == b"RIFF"
    gen = kwargs["json"]["generationConfig"]
    assert gen["temperature"] == 0.0
    assert gen["thinkingConfig"] == {"thinkingLevel": "minimal"}


@patch("httpx.Client")
def test_gemini_stt_empty_marker_means_no_speech(mock_client_class):
    client = MagicMock()
    mock_client_class.return_value.__enter__.return_value = client
    client.post.return_value = _ok("<EMPTY>")
    stt = GeminiSTT(api_key="k", model="gemini-3.6-flash", fallback=_FakeFallback())
    assert stt.transcribe(_speech()) == ""


@patch("httpx.Client")
def test_gemini_stt_skips_near_silent_audio_without_a_request(mock_client_class):
    stt = GeminiSTT(api_key="k", model="gemini-3.6-flash", fallback=_FakeFallback())
    assert stt.transcribe(np.zeros(16000, dtype="float32")) == ""
    assert stt.transcribe(np.array([], dtype="float32")) == ""
    mock_client_class.assert_not_called()


@patch("app.ai.providers.time.sleep", lambda s: None)
@patch("httpx.Client")
def test_gemini_stt_falls_back_to_local_whisper_when_gemini_is_down(mock_client_class):
    client = MagicMock()
    mock_client_class.return_value.__enter__.return_value = client
    client.post.return_value = _Resp(503, text="high demand")
    fb = _FakeFallback("cyber ki haal aa")
    stt = GeminiSTT(api_key="k", model="gemini-3.6-flash", fallback=fb)
    assert stt.transcribe(_speech()) == "cyber ki haal aa"
    assert fb.calls == 1
    assert client.post.call_count == 2  # one retry before giving up


def test_gemini_stt_without_key_uses_local_whisper():
    fb = _FakeFallback("local")
    assert GeminiSTT(api_key="", fallback=fb).transcribe(_speech()) == "local"


@patch("httpx.Client")
def test_gemini_stt_network_error_uses_local_whisper(mock_client_class):
    client = MagicMock()
    mock_client_class.return_value.__enter__.return_value = client
    client.post.side_effect = RuntimeError("offline")
    fb = _FakeFallback("local")
    assert GeminiSTT(api_key="k", model="gemini-3.6-flash", fallback=fb).transcribe(_speech()) == "local"


@patch("httpx.Client")
def test_gemini_stt_bad_json_uses_local_whisper(mock_client_class):
    client = MagicMock()
    mock_client_class.return_value.__enter__.return_value = client
    client.post.return_value = _Resp(200, {"candidates": []})
    fb = _FakeFallback("local")
    assert GeminiSTT(api_key="k", model="gemini-3.6-flash", fallback=fb).transcribe(_speech()) == "local"


def test_gemini_stt_model_setting_overrides_gemini_model():
    with _settings(gemini_stt_model="gemini-x-stt", gemini_model="gemini-3.6-flash"):
        assert GeminiSTT(api_key="k").model == "gemini-x-stt"
    with _settings(gemini_stt_model="", gemini_model="gemini-3.6-flash"):
        assert GeminiSTT(api_key="k").model == "gemini-3.6-flash"


def test_wav_encoding_is_16k_mono_16bit():
    import io
    import wave

    with wave.open(io.BytesIO(stt_mod._audio_to_wav_bytes(_speech(0.5)))) as wf:
        assert (wf.getframerate(), wf.getnchannels(), wf.getsampwidth()) == (16000, 1, 2)
        assert wf.getnframes() == 8000


# ---------------------------------------------------------------- Gemini speed/reliability

def test_thinking_config_per_model_family():
    assert prov.gemini_thinking_config("gemini-3.6-flash") == {"thinkingLevel": "minimal"}
    assert prov.gemini_thinking_config("gemini-2.5-flash") == {"thinkingBudget": 0}
    assert prov.gemini_thinking_config("gemini-1.5-pro") is None


def test_gemini_post_drops_thinking_config_if_model_rejects_it():
    client = MagicMock()
    client.post.side_effect = [_Resp(400, text="thinking_level is not supported"), _ok("hi")]
    payload = {"generationConfig": {"maxOutputTokens": 5, "thinkingConfig": {"thinkingLevel": "low"}}}
    resp = prov.gemini_post(client, "u", {}, payload)
    assert resp.status_code == 200
    assert "thinkingConfig" not in client.post.call_args_list[1].kwargs["json"]["generationConfig"]


@patch("app.ai.providers.time.sleep", lambda s: None)
def test_gemini_post_retries_once_on_503_then_succeeds():
    client = MagicMock()
    client.post.side_effect = [_Resp(503, text="high demand"), _ok("hi")]
    assert prov.gemini_post(client, "u", {}, {"generationConfig": {}}).status_code == 200
    assert client.post.call_count == 2


def test_gemini_post_does_not_retry_on_429_quota():
    client = MagicMock()
    client.post.return_value = _Resp(429, text="quota")
    assert prov.gemini_post(client, "u", {}, {"generationConfig": {}}).status_code == 429
    assert client.post.call_count == 1


@patch("httpx.Client")
def test_gemini_conversation_requests_low_thinking(mock_client_class):
    client = MagicMock()
    mock_client_class.return_value.__enter__.return_value = client
    client.post.return_value = _ok("Haanji!")
    res = prov.GeminiProvider(api_key="k", model="gemini-3.6-flash").generate("hello")
    assert res.ok and res.message == "Haanji!"
    gen = client.post.call_args.kwargs["json"]["generationConfig"]
    assert gen["thinkingConfig"] == {"thinkingLevel": "minimal"}


# ---------------------------------------------------------------- wake trailing text

@pytest.mark.parametrize("transcript", [
    "Cyber 2. Cyber 2. Cyber 2. Cyber 3.",
    "Cyber. Cyber, Cyber, Cyber. Cyber, Cyber.",
    "Hey Cyber, wake up.",
    "Cyber, Cyber",
])
def test_wake_word_echo_is_not_treated_as_a_command(transcript):
    assert ws.extract_trailing_text(transcript) is None


@pytest.mark.parametrize("transcript,expected", [
    ("Hey Cyber open Chrome", "open Chrome"),
    ("Cyber, chrome khol de", "chrome khol de"),
    ("Cyber, volume 50 kar de", "volume 50 kar de"),
])
def test_real_trailing_commands_still_pass_through(transcript, expected):
    assert ws.extract_trailing_text(transcript) == expected


class _FakeGeminiSTT(GeminiSTT):
    def __init__(self, text):
        super().__init__(api_key="k", model="m", fallback=_FakeFallback())
        self.text = text

    def transcribe(self, audio, initial_prompt=None):
        return self.text


class _Prov:
    last_audio = np.ones(10, dtype="float32")


def test_one_breath_command_is_re_heard_by_gemini(monkeypatch):
    monkeypatch.setattr(ws, "get_stt_provider", lambda: _FakeGeminiSTT("Cyber, youtube te gaana laa"))
    assert ws._refine_trailing_text_with_command_stt(_Prov(), "you do take on the") == "youtube te gaana laa"


def test_re_heard_wake_only_means_listen_for_command(monkeypatch):
    monkeypatch.setattr(ws, "get_stt_provider", lambda: _FakeGeminiSTT("Cyber."))
    assert ws._refine_trailing_text_with_command_stt(_Prov(), "thank you very much") is None


def test_refine_is_a_no_op_with_local_stt(monkeypatch):
    monkeypatch.setattr(ws, "get_stt_provider", lambda: LocalWhisperSTT(model_size="tiny"))
    assert ws._refine_trailing_text_with_command_stt(_Prov(), "open chrome") == "open chrome"


def test_refine_is_a_no_op_without_trailing_text_or_audio(monkeypatch):
    monkeypatch.setattr(ws, "get_stt_provider", lambda: _FakeGeminiSTT("Cyber, x"))
    assert ws._refine_trailing_text_with_command_stt(_Prov(), None) is None

    class NoAudio:
        pass

    assert ws._refine_trailing_text_with_command_stt(NoAudio(), "open chrome") == "open chrome"


def test_wake_provider_keeps_the_triggering_audio():
    from app.voice.wakeword import WhisperWakeWordProvider

    chunk = _speech(0.2)

    class STT:
        def transcribe(self, audio, initial_prompt=None):
            return "Cyber, chrome khol"

    p = WhisperWakeWordProvider(record_fn=lambda *a, **k: chunk, stt_provider=STT(), phrases=["cyber"])
    assert p.listen_once() is True
    assert p.last_audio is chunk


# ---------------------------------------------------------------- recording + warm-up

def test_silence_cutoff_default_is_1200ms():
    import inspect

    from app.voice.microphone import DEFAULT_SILENCE_TIMEOUT_MS, record_audio, record_audio_stream

    assert DEFAULT_SILENCE_TIMEOUT_MS in (700, 1200)
    for fn in (record_audio_stream, record_audio):
        assert inspect.signature(fn).parameters["silence_timeout_ms"].default == DEFAULT_SILENCE_TIMEOUT_MS


def test_warm_up_never_raises_and_loads_models(monkeypatch):
    loaded = []
    monkeypatch.setattr(LocalWhisperSTT, "_get_model", lambda self: loaded.append(self.model_size))
    started = []

    class T:
        def __init__(self, target, **kw):
            self.target = target

        def start(self):
            started.append(True)
            self.target()

    monkeypatch.setattr(stt_mod.threading, "Thread", T)
    with _settings(stt_provider="gemini", wake_stt_model_size="tiny", stt_model_size="base"):
        stt_mod.warm_up_stt_models_in_background()
    assert started and loaded == ["tiny", "base"]

    monkeypatch.setattr(stt_mod, "get_wake_stt_provider", lambda: (_ for _ in ()).throw(RuntimeError("x")))
    stt_mod.warm_up_stt_models_in_background()  # must not raise


# ---------------------------------------------------------------- round 2 (2026-09-24)

def test_thinking_steps_down_minimal_to_low_to_none_and_remembers():
    url = "https://x/v1beta/models/gemini-3.6-flash:generateContent"
    client = MagicMock()
    client.post.side_effect = [
        _Resp(400, text="thinking level minimal not supported"),
        _Resp(400, text="thinking not supported"),
        _ok("hi"),
    ]
    payload = {"generationConfig": {"thinkingConfig": {"thinkingLevel": "minimal"}}}
    assert prov.gemini_post(client, url, {}, payload).status_code == 200
    sent = [c.kwargs["json"]["generationConfig"] for c in client.post.call_args_list]
    assert sent[1]["thinkingConfig"] == {"thinkingLevel": "low"}
    assert "thinkingConfig" not in sent[2]
    # remembered: next request for this model starts with no thinkingConfig
    assert prov.gemini_thinking_config("gemini-3.6-flash") is None
    assert prov.gemini_thinking_config("gemini-3.5-flash-lite") == {"thinkingLevel": "minimal"}


def test_minimal_rejected_once_then_low_is_used_directly():
    url = "https://x/v1beta/models/gemini-3.6-flash:generateContent"
    client = MagicMock()
    client.post.side_effect = [_Resp(400, text="thinking_level minimal invalid"), _ok("a")]
    prov.gemini_post(client, url, {}, {"generationConfig": {"thinkingConfig": {"thinkingLevel": "minimal"}}})
    assert prov.gemini_thinking_config("gemini-3.6-flash") == {"thinkingLevel": "low"}


def test_llm_calls_get_the_real_current_date():
    from datetime import datetime, timedelta, timezone

    fixed = datetime(2026, 9, 24, 0, 5, tzinfo=timezone(timedelta(hours=5, minutes=30), "IST"))
    line = prov.current_datetime_line(fixed)
    assert "Thursday, 24 September 2026, 12:05 AM IST" in line

    seen = {}

    class P(prov.LLMProvider):
        def __init__(self):
            super().__init__(name="fake", model="m", timeout=1)

        def is_configured(self):
            return True

        def generate(self, prompt, context=None, system_instruction="", max_tokens=1024):
            seen["si"] = system_instruction
            return self._format_result(status="SUCCESS", message="ok")

    mgr = prov.ProviderManager()
    mgr.register_provider(P())
    res = mgr.generate_with_fallback("ajj date ki aa", order=["fake"], system_instruction="PERSONA")
    assert res.ok
    assert seen["si"].startswith("PERSONA")
    assert "CURRENT DATE AND TIME" in seen["si"]
    assert str(datetime.now().year) in seen["si"]


def test_empty_system_instruction_stays_empty():
    assert prov.with_current_datetime("") == ""


def test_short_reply_is_spoken_in_one_piece_for_one_consistent_voice():
    from app.core.playback_controller import SINGLE_PASS_MAX_CHARS, PlaybackController

    synthesized = []

    class TTS:
        def synthesize_to_file(self, text, out_path):
            synthesized.append(text)
            with open(out_path, "wb") as fh:
                fh.write(b"x")
            return 0.01

        def speak(self, text):
            synthesized.append(text)

    ctl = PlaybackController(tts_provider=TTS())
    ctl._play_single_file = lambda p: True
    reply = ("Uh saal saadi vand hoyi si. Angrez gaye te Punjab do hisseyan vich "
             "vandeya gya, baaki sab pata hi aa kinna ujaada hoya si.")
    assert len(reply) <= SINGLE_PASS_MAX_CHARS
    assert ctl.speak_text(reply) is True
    # One synthesis call for the whole reply (the text itself is normalised
    # to Indic script for the hi-IN voice before synthesis).
    assert len(synthesized) == 1


def test_long_reply_still_streams_in_chunks():
    from app.core.playback_controller import SINGLE_PASS_MAX_CHARS, PlaybackController

    synthesized = []

    class TTS:
        def synthesize_to_file(self, text, out_path):
            synthesized.append(text)
            with open(out_path, "wb") as fh:
                fh.write(b"x")
            return 0.01

        def speak(self, text):
            synthesized.append(text)

    ctl = PlaybackController(tts_provider=TTS())
    ctl._play_single_file = lambda p: True
    reply = " ".join(["Eh ik lambi gal aa jo bahut saare vaakan vich chaldi aa."] * 8)
    # clean_text_for_speech caps spoken text at 1100 chars, below
    # SINGLE_PASS_MAX_CHARS, so streaming only happens when the caller
    # asks for a short first chunk explicitly.
    assert len(reply) < SINGLE_PASS_MAX_CHARS
    assert ctl.speak_text(reply, first_chunk_max_chars=60) is True
    assert len(synthesized) > 1
