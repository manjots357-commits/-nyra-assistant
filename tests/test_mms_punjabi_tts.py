"""
Offline Punjabi voice (Meta MMS-TTS, facebook/mms-tts-pan) -- the free,
no-quota backup behind Gemini TTS. The real model cannot be downloaded in
CI, so torch / model / tokenizer are faked here; the real model is checked
on the laptop with install_punjabi_voice.bat (makes a sample WAV).

Facts from the model's own vocab.json / tokenizer_config.json: Gurmukhi
letters only (no digits, no Latin, no danda), is_uroman=false, and the
nukta letters are stored decomposed (ਸ + ਼).
"""
from __future__ import annotations

import contextlib
import wave

import numpy as np
import pytest

from app.voice import tts
from app.voice.errors import TextToSpeechError

GURMUKHI = "ਸਤ ਸ੍ਰੀ ਅਕਾਲ ਜੀ। ਦੱਸੋ ਕੀ ਹਾਲ ਆ?"


class FakeTorch:
    def __init__(self):
        self.seeds = []

    def manual_seed(self, n):
        self.seeds.append(n)

    def no_grad(self):
        return contextlib.nullcontext()


class FakeWave:
    def __init__(self, n):
        self._a = np.full(n, 0.5, dtype=np.float32)

    def __getitem__(self, i):
        return self

    def cpu(self):
        return self

    def numpy(self):
        return self._a


class FakeModel:
    class config:
        sampling_rate = 16000

    def __init__(self):
        self.calls = 0

    def __call__(self, input_ids=None, **_):
        self.calls += 1
        out = type("Out", (), {})()
        out.waveform = FakeWave(100)
        return out


class FakeTok:
    def __init__(self):
        self.texts = []

    def __call__(self, text, return_tensors=None):
        self.texts.append(text)
        return {"input_ids": np.zeros((1, len(text)))}


def make(loader_bundle=None, **kw):
    bundle = loader_bundle or (FakeTorch(), FakeModel(), FakeTok())
    return tts.MmsPunjabiTTS(loader=lambda: bundle, **kw), bundle


@pytest.fixture(autouse=True)
def _clean():
    tts.clear_gurmukhi_cache()
    tts.reset_mms_cooldown()
    yield
    tts.clear_gurmukhi_cache()
    tts.reset_mms_cooldown()


def test_gurmukhi_text_becomes_wav_with_sentence_pause(tmp_path):
    p, (torch, model, tok) = make()
    out = tmp_path / "a.mp3"  # PlaybackController's temp naming
    p.synthesize_to_file(GURMUKHI, str(out))
    assert model.calls == 2 and torch.seeds == [0]
    with wave.open(str(out), "rb") as wf:
        assert (wf.getnchannels(), wf.getsampwidth(), wf.getframerate()) == (1, 2, 16000)
        pause = int(16000 * tts.MMS_SENTENCE_PAUSE_SECONDS)
        assert wf.getnframes() == 100 + pause + 100


def test_nukta_letters_are_decomposed_for_the_model_vocab():
    assert tts.mms_sentences("ਸ਼ੇਰ") == ["ਸ਼ੇਰ"]  # U+0A38 U+0A3C, not U+0A36
    assert tts.mms_sentences("ਇੱਕ। ਦੋ! three") == ["ਇੱਕ।", "ਦੋ!"]


def test_roman_reply_is_rewritten_to_gurmukhi_first(tmp_path, monkeypatch):
    seen = {}

    def fake_rewrite(text, **kw):
        seen["text"] = text
        return GURMUKHI

    monkeypatch.setattr(tts, "rewrite_in_gurmukhi", fake_rewrite)
    p, (_, _, tok) = make()
    p.synthesize_to_file("Sat Sri Akal ji. Dasso ki haal aa?", str(tmp_path / "a.wav"))
    assert seen["text"].startswith("Sat Sri Akal ji")
    assert all(tts._GURMUKHI_RE.search(t) for t in tok.texts)


def test_no_gurmukhi_available_raises_so_chain_moves_to_edge(tmp_path, monkeypatch):
    monkeypatch.setattr(tts, "rewrite_in_gurmukhi", lambda text, **kw: text)  # offline
    loaded = []
    p = tts.MmsPunjabiTTS(loader=lambda: loaded.append(1))
    with pytest.raises(TextToSpeechError):
        p.synthesize_to_file("Dasso ki haal aa?", str(tmp_path / "a.wav"))
    assert loaded == []  # model not even loaded


def test_missing_torch_is_a_clean_tts_error(tmp_path, monkeypatch):
    import builtins

    real_import = builtins.__import__

    def no_torch(name, *a, **k):
        if name in ("torch", "transformers"):
            raise ImportError(name)
        return real_import(name, *a, **k)

    tts.reset_mms_bundle()
    monkeypatch.setattr(builtins, "__import__", no_torch)
    with pytest.raises(TextToSpeechError, match="install_punjabi_voice.bat"):
        tts.MmsPunjabiTTS().synthesize_to_file(GURMUKHI, str(tmp_path / "a.wav"))


def test_model_crash_is_a_tts_error(tmp_path):
    class Boom(FakeModel):
        def __call__(self, **_):
            raise RuntimeError("bad")

    p, _ = make((FakeTorch(), Boom(), FakeTok()))
    with pytest.raises(TextToSpeechError):
        p.synthesize_to_file(GURMUKHI, str(tmp_path / "a.wav"))


def test_quota_out_gemini_falls_back_to_offline_punjabi(tmp_path):
    class Rec(tts.TTSProvider):
        def __init__(self):
            self.texts = []

        def speak(self, text):
            self.texts.append(text)

        def synthesize_to_file(self, text, out_path):
            self.texts.append(text)
            return 0.0

    class GeminiDown(tts.TTSProvider):
        def speak(self, text):
            raise TextToSpeechError("HTTP 429")

        def synthesize_to_file(self, text, out_path):
            raise TextToSpeechError("HTTP 429")

    mms, (_, model, _) = make()
    edge = Rec()
    chain = tts.FallbackTTS(
        GeminiDown(),
        tts.FallbackTTS(mms, edge, cooldown=tts._mms_cooldown),
        cooldown=tts.FailureCooldown(),
    )
    chain.synthesize_to_file(GURMUKHI, str(tmp_path / "a.mp3"))
    assert model.calls == 2 and edge.texts == []  # Punjabi, not English Edge


def test_provider_mms_builds_offline_chain():
    from app.core.config import settings

    old = settings.tts_provider
    object.__setattr__(settings, "tts_provider", "mms")
    try:
        p = tts.get_tts_provider()
        tts.reset_voice_summary_cache()
        summary = tts.resolve_selected_voice_summary()
    finally:
        object.__setattr__(settings, "tts_provider", old)
        tts.reset_voice_summary_cache()
    assert isinstance(p.primary, tts.MmsPunjabiTTS)
    assert isinstance(p.fallback.primary, tts.EdgeTTS)
    assert p.cooldown_seconds == tts.MMS_RETRY_SECONDS
    assert summary["provider"] == "mms" and summary["voice"] == tts.MMS_PUNJABI_MODEL


def test_rewrite_prompt_asks_for_numbers_as_words():
    assert "numbers as Punjabi words" in tts.GEMINI_TTS_TRANSLIT_PROMPT


def test_env_example_documents_mms():
    from pathlib import Path

    env = (Path(__file__).resolve().parents[1] / ".env.example").read_text(encoding="utf-8")
    assert '"mms"   = offline Punjabi voice' in env
    assert "install_punjabi_voice.bat" in env
