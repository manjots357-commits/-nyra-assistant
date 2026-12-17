"""
Guard for tests/conftest.py::_no_real_audio -- running the test suite must
never make the real laptop speak (2026-09-26: run_tests.bat made Cyber say
her first-wake greeting out loud over and over).
"""
from __future__ import annotations

import wave

from app.core.config import Settings
from app.voice import tts


def test_audio_backends_are_muted_during_tests(tmp_path):
    path = tmp_path / "a.wav"
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * 160)
    assert [name for name, _ in tts._AUDIO_PLAYERS] == ["muted-in-tests"]
    tts._play_audio_file(str(path))  # must return silently


def test_sounddevice_play_is_muted_during_tests():
    import sounddevice

    assert sounddevice.play(None, 16000) is None
    assert sounddevice.get_stream() is None


def test_first_wake_greeting_state_file_is_not_the_real_one(tmp_path):
    from app.core.config import settings
    from app.voice.wake_service import FirstWakeGreeter

    assert FirstWakeGreeter._get_state_file() != settings.data_dir / "cyber_first_wake.json"


def test_first_wake_greeting_is_off_by_default(monkeypatch):
    monkeypatch.delenv("CYBER_FIRST_WAKE_GREETING", raising=False)
    assert Settings().first_wake_greeting_enabled is False


def test_old_env_switch_cannot_bring_the_greeting_back(monkeypatch):
    """The user's .env may still say FIRST_WAKE_GREETING_ENABLED=true."""
    monkeypatch.delenv("CYBER_FIRST_WAKE_GREETING", raising=False)
    monkeypatch.setenv("FIRST_WAKE_GREETING_ENABLED", "true")
    assert Settings().first_wake_greeting_enabled is False


def test_greeting_off_means_cyber_never_speaks_it(set_setting):
    from app.voice.wake_service import FIRST_WAKE_GREETING, FirstWakeGreeter

    set_setting("first_wake_greeting_enabled", False)
    FirstWakeGreeter.reset_process_state()
    spoken = []

    class Voice:
        def speak(self, text):
            spoken.append(text)

    import app.voice.tts as tts_mod

    original = tts_mod.get_tts_provider
    tts_mod.get_tts_provider = lambda: Voice()
    try:
        assert FirstWakeGreeter().maybe_greet() is False
    finally:
        tts_mod.get_tts_provider = original
        FirstWakeGreeter.reset_process_state()
    assert FIRST_WAKE_GREETING not in spoken and spoken == []


def test_env_example_keeps_the_greeting_off():
    from pathlib import Path

    env = (Path(__file__).resolve().parents[1] / ".env.example").read_text(encoding="utf-8")
    assert "CYBER_FIRST_WAKE_GREETING=false" in env
