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
behavior for test purposes only -- real NYRA usage is unaffected.
"""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _reset_pyttsx3_engine_cache():
    from app.voice.tts import reset_pyttsx3_engine_cache

    reset_pyttsx3_engine_cache()
    yield
    reset_pyttsx3_engine_cache()


@pytest.fixture(autouse=True)
def _ensure_first_wake_greeting_in_tests():
    from app.core.config import settings

    orig = getattr(settings, "first_wake_greeting_enabled", True)
    object.__setattr__(settings, "first_wake_greeting_enabled", True)
    yield
    object.__setattr__(settings, "first_wake_greeting_enabled", orig)

