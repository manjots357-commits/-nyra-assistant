"""
Session-wide pytest fixtures.

The only fixture here resets app.voice.tts's cached pyttsx3 engine
before every test. That cache (see tts.py::_get_pyttsx3_engine()) is
the real-world fix for a documented pyttsx3-on-Windows issue (a second
pyttsx3.init() call in the same process often produces silent, no-op
speech) -- it deliberately persists across LocalPyttsx3TTS instances
and get_tts_provider() calls in production. In tests, that same
persistence would let one test's fake `pyttsx3` module (installed via
monkeypatch.setitem(sys.modules, "pyttsx3", ...)) leak into a LATER
test as a stale cached engine, even though monkeypatch itself correctly
undoes the sys.modules swap. Resetting the cache before each test keeps
every test's own fake genuinely exercised, matching pre-caching
behavior for test purposes only -- real Cyber usage is unaffected.
"""
from __future__ import annotations

import pytest


def _pristine_settings_values() -> dict:
    """Every Settings field as it would be with NO .env and no app env vars.

    Built once: the env var names are read from config.py itself, removed
    from os.environ while a fresh Settings() is constructed, then put back.
    """
    import dataclasses
    import os
    import re
    from pathlib import Path

    from app.core import config

    source = Path(config.__file__).read_text(encoding="utf-8")
    names = set(re.findall(r'os\.getenv\(\s*"([A-Z0-9_]+)"', source))
    saved = {n: os.environ.pop(n) for n in list(names) if n in os.environ}
    try:
        fresh = config.Settings()
    finally:
        os.environ.update(saved)
    return {f.name: getattr(fresh, f.name) for f in dataclasses.fields(fresh)}


_PRISTINE = None


@pytest.fixture(scope="session", autouse=True)
def _hermetic_settings_session():
    """Same as _hermetic_settings, applied once BEFORE any module-scoped
    fixture (those are built before function fixtures run) -- e.g. a
    module-level LocalWhisperSTT() must not pick up the real STT_LANGUAGE."""
    global _PRISTINE
    import dataclasses

    from app.core.config import settings

    if _PRISTINE is None:
        _PRISTINE = _pristine_settings_values()
    originals = {f.name: getattr(settings, f.name) for f in dataclasses.fields(settings)}
    for name, value in _PRISTINE.items():
        object.__setattr__(settings, name, value)
    yield
    for name, value in originals.items():
        object.__setattr__(settings, name, value)


@pytest.fixture(autouse=True)
def _hermetic_settings():
    """Tests must not depend on (or spend!) the real .env.

    Before this, on the real laptop the user's .env leaked into tests:
    STT_LANGUAGE=hi/pa and ELEVENLABS_MODEL_ID broke assertions, and the
    live GEMINI_API_KEY made "offline reply" tests call the real AI --
    using the free quota on every test run. Each test now starts from the
    defaults (as if .env were empty); everything is restored afterwards.
    """
    global _PRISTINE
    import dataclasses

    from app.core.config import settings

    if _PRISTINE is None:
        _PRISTINE = _pristine_settings_values()
    originals = {f.name: getattr(settings, f.name) for f in dataclasses.fields(settings)}
    for name, value in _PRISTINE.items():
        object.__setattr__(settings, name, value)
    yield
    for name, value in originals.items():
        object.__setattr__(settings, name, value)


@pytest.fixture(autouse=True)
def _reset_pyttsx3_engine_cache(tmp_path, monkeypatch):
    from app.voice import tts

    def _reset():
        tts.reset_pyttsx3_engine_cache()
        # Process-wide "skip this voice for a while" cooldowns: one test's
        # simulated failure must not leak into the next test.
        tts.reset_edge_cooldown()
        tts.reset_elevenlabs_cooldown()
        tts.reset_gemini_tts_cooldown()
        tts.reset_mms_cooldown()
        tts.reset_voice_summary_cache()
        # Voice lock state is process-wide too (verified flag, lockout).
        # Isolate session path to tmp_path so tests NEVER overwrite or clear
        # the user's real data/voice_unlock_session.json on disk!
        from app.voice import speaker_verify as _sv
        from app.voice.speaker_verify import speaker_gate
        test_session_file = tmp_path / "test_voice_unlock_session.json"
        monkeypatch.setattr(speaker_gate, "_session_path", test_session_file)
        # Gates created inside tests use the default path: isolate it too, so
        # a live Cyber unlock for this boot never leaks into the tests. A path
        # a test sets itself (voice_unlock_session_path) still wins.
        _real_default = _sv.default_boot_session_path.__wrapped__ if hasattr(
            _sv.default_boot_session_path, "__wrapped__") else _sv.default_boot_session_path

        def _isolated_default():
            from app.core.config import settings as _s
            if (getattr(_s, "voice_unlock_session_path", "") or "").strip() or \
               (getattr(_s, "speaker_profile_path", "") or "").strip():
                return _real_default()
            return test_session_file
        _isolated_default.__wrapped__ = _real_default
        monkeypatch.setattr(_sv, "default_boot_session_path", _isolated_default)
        speaker_gate.reset()
        try:
            from app.core.playback_controller import reset_playback_controller
            reset_playback_controller()
        except Exception:
            pass
        try:
            from app.voice.echo_guard import clear_assistant_replies
            clear_assistant_replies()
        except Exception:
            pass
        try:
            from app.voice.wakeword import set_quiet_mode
            set_quiet_mode(False)
        except Exception:
            pass
        try:
            from app.voice.state import voice_state
            voice_state.reset()
        except Exception:
            pass

    _reset()
    yield
    _reset()


@pytest.fixture(autouse=True)
def _no_real_audio(monkeypatch, tmp_path):
    """Tests must NEVER make sound on the real machine.

    Found 2026-09-26: running run_tests.bat made the laptop speak Cyber's
    first-wake greeting out loud again and again -- tests that don't pass a
    fake TTS reached the real voice. Every real playback path is muted here
    (tests that need their own fakes still override these):
    sounddevice.play (tts + PlaybackController), the _play_audio_file
    backends (playsound / winmm), and pyttsx3's direct SAPI speech.
    The first-wake greeting's state file also goes to a temp folder instead
    of the user's real data/ folder.
    """
    from app.voice import tts

    monkeypatch.setattr(tts, "_AUDIO_PLAYERS", (("muted-in-tests", lambda path: None),))
    try:
        import sounddevice

        for name in ("play", "wait", "stop"):
            monkeypatch.setattr(sounddevice, name, lambda *a, **k: None)
        monkeypatch.setattr(sounddevice, "get_stream", lambda *a, **k: None)
    except Exception:
        pass
    try:
        from pyttsx3 import engine as _pyttsx3_engine

        monkeypatch.setattr(_pyttsx3_engine.Engine, "say", lambda self, *a, **k: None)
    except Exception:
        pass
    from app.voice.wake_service import FirstWakeGreeter

    state_file = tmp_path / "cyber_first_wake.json"
    monkeypatch.setattr(FirstWakeGreeter, "_get_state_file", classmethod(lambda cls: state_file))
    yield


@pytest.fixture(autouse=True)
def _ensure_first_wake_greeting_in_tests(_hermetic_settings):
    # Depends on _hermetic_settings so it runs AFTER the reset to defaults
    # (the real default is now OFF; the greeting tests need it ON, and every
    # sound they make is muted by _no_real_audio).
    from app.core.config import settings

    orig = getattr(settings, "first_wake_greeting_enabled", True)
    object.__setattr__(settings, "first_wake_greeting_enabled", True)
    yield
    object.__setattr__(settings, "first_wake_greeting_enabled", orig)



@pytest.fixture
def set_setting():
    """Temporarily change a field on the FROZEN `settings` dataclass.

    `monkeypatch.setattr(settings, ...)` raises FrozenInstanceError, so
    tests use this instead: set_setting("gemini_api_key", "x"). Every
    change is restored after the test.
    """
    from app.core.config import settings

    originals: dict = {}

    def _set(name: str, value):
        if name not in originals:
            originals[name] = getattr(settings, name)
        object.__setattr__(settings, name, value)

    yield _set
    for name, value in originals.items():
        object.__setattr__(settings, name, value)


@pytest.fixture(autouse=True)
def _no_real_window_focus(monkeypatch):
    """Launch helpers must never push a real window to the front during tests."""
    from app.windows import launcher
    monkeypatch.setattr(launcher, "_FOREGROUND_ENABLED", False)


@pytest.fixture(autouse=True)
def _gemini_rest_path_for_legacy_tests(monkeypatch):
    """Existing Gemini tests mock httpx (the REST path). The google-genai SDK
    path is covered by tests/test_gemini_sdk_provider.py, which re-enables it."""
    import app.ai.providers as providers
    monkeypatch.setattr(providers, "GEMINI_USE_SDK", False)


@pytest.fixture(autouse=True)
def _clear_echo_guard_history():
    """One test's spoken replies must not make the echo guard drop the next
    test's transcript as a self-echo (order-dependent empty responses)."""
    from app.voice import echo_guard
    echo_guard.clear_assistant_replies()
    yield
    echo_guard.clear_assistant_replies()


@pytest.fixture(autouse=True)
def _reset_gemini_stt_cooldown():
    """A test that fakes a Gemini STT HTTP/network failure arms a module-level
    cooldown; without a reset the next test silently falls back to local
    Whisper instead of the mocked Gemini response."""
    from app.voice import stt
    stt._gemini_stt_skip_until = 0.0
    yield
    stt._gemini_stt_skip_until = 0.0


@pytest.fixture(autouse=True)
def _isolate_google_token(tmp_path, monkeypatch):
    """Point the Google OAuth token file at a temp path, so a real
    data/google_token.json (once the user signs in) can never make a
    test hit Gmail/YouTube for real -- e.g. a real YouTube upload."""
    import app.google.auth as google_auth
    monkeypatch.setattr(google_auth, "TOKEN_FILE", tmp_path / "google_token.json")
