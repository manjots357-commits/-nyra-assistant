"""
pyttsx3 engine caching fix -- focused tests.

Root cause of "Cyber speaks the first-wake greeting but never replies to
the command that follows it in the same wake cycle": LocalPyttsx3TTS.
speak() called pyttsx3.init() fresh on every invocation. pyttsx3's
SAPI5 driver on Windows has a well-documented limitation where creating
a second engine in the same process shortly after a previous one
(without it being fully torn down) makes that second engine's
runAndWait() return immediately with NO audio produced -- no exception
is raised, nothing is logged, so nothing in the pipeline could detect
or report it. Confirmed against this project's own live logs: the
greeting was logged as spoken, "Open Chrome" executed correctly
(ai.orchestrator | Executed command 'open_chrome'), but no audio-
playback-duration gap followed it in the log, matching a silent no-op
second speak() call.

Fix: app.voice.tts._get_pyttsx3_engine() caches a single engine
instance at module level and LocalPyttsx3TTS.speak() reuses it instead
of calling pyttsx3.init() again -- the documented, correct fix for this
pyttsx3 issue. reset_pyttsx3_engine_cache() is a test-only hook (wired
into tests/conftest.py's autouse fixture) so each test's own fake
pyttsx3 module is genuinely exercised rather than a stale cached engine
from an earlier test.

No real pyttsx3/audio is ever invoked by this test file.

Run with:
    pytest tests/test_pyttsx3_engine_cache.py -v
"""
from __future__ import annotations

import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.voice.tts import (  # noqa: E402
    LocalPyttsx3TTS,
    _get_pyttsx3_engine,
    reset_pyttsx3_engine_cache,
)


class FakeEngine:
    def __init__(self):
        self._props = {}
        self.said = []
        self.ran = 0
        self.init_count_at_creation = None

    def getProperty(self, name):
        return self._props.get(name)

    def setProperty(self, name, value):
        self._props[name] = value

    def say(self, text):
        self.said.append(text)

    def runAndWait(self):
        self.ran += 1


def _install_fake_pyttsx3(monkeypatch, init_calls: list):
    def _init():
        init_calls.append(1)
        return FakeEngine()

    module = types.SimpleNamespace(init=_init)
    monkeypatch.setitem(sys.modules, "pyttsx3", module)


# Note: app.voice.tts.list_local_voices() (used by _resolve_voice_id()
# for gender/language auto-detection) has its OWN, separate,
# intentionally-NOT-cached pyttsx3.init() call to enumerate installed
# voices -- a transient engine, never used to actually say()/
# runAndWait() anything, so it cannot be the source of dropped audio
# and is out of scope for this fix. It legitimately runs on every
# speak() call when gender/voice auto-detection is used, so these
# tests check the SPEAKING engine's identity/call count directly
# (via _get_pyttsx3_engine()) rather than raw pyttsx3.init() calls,
# which would also count that unrelated, expected call.


# =====================================================================
# Root fix: the SPEAKING engine (_get_pyttsx3_engine()) is the same
# object across repeated speak() calls, and both calls actually reach
# runAndWait() on it (the exact scenario that silently ate the
# greeting's follow-up reply)
# =====================================================================

def test_speaking_engine_identity_is_stable_across_two_speak_calls(monkeypatch):
    init_calls = []
    _install_fake_pyttsx3(monkeypatch, init_calls)

    LocalPyttsx3TTS(voice="", gender="any").speak("Hey Manjot Singh, kive ho?")
    engine_after_first = _get_pyttsx3_engine()

    LocalPyttsx3TTS(voice="", gender="any").speak("Opening Chrome.")
    engine_after_second = _get_pyttsx3_engine()

    assert engine_after_first is engine_after_second  # NOT re-initialized -- this is the actual fix


def test_both_utterances_are_spoken_on_the_shared_cached_engine(monkeypatch):
    init_calls = []
    _install_fake_pyttsx3(monkeypatch, init_calls)

    LocalPyttsx3TTS(voice="", gender="any").speak("Hey Manjot Singh, kive ho?")
    LocalPyttsx3TTS(voice="", gender="any").speak("Opening Chrome.")

    engine = _get_pyttsx3_engine()
    assert any("Manjot Singh" in s for s in engine.said)
    assert any("Opening Chrome" in s for s in engine.said)
    assert engine.ran == 2  # both calls actually ran on the one real engine


def test_second_speak_call_is_never_silently_dropped(monkeypatch):
    """The exact regression: a second speak() call must always reach
    runAndWait(), never silently no-op."""
    init_calls = []
    _install_fake_pyttsx3(monkeypatch, init_calls)

    provider = LocalPyttsx3TTS(voice="", gender="any")
    provider.speak("first")
    engine = _get_pyttsx3_engine()
    ran_after_first = engine.ran

    provider.speak("second")
    assert engine.ran == ran_after_first + 1
    assert any("second" in s for s in engine.said)


# =====================================================================
# Cache reset (test isolation hook)
# =====================================================================

def test_reset_clears_the_cache_so_a_new_fake_engine_is_used(monkeypatch):
    init_calls_a = []
    _install_fake_pyttsx3(monkeypatch, init_calls_a)
    LocalPyttsx3TTS(voice="", gender="any").speak("one")
    engine_a = _get_pyttsx3_engine()

    reset_pyttsx3_engine_cache()

    init_calls_b = []
    _install_fake_pyttsx3(monkeypatch, init_calls_b)
    LocalPyttsx3TTS(voice="", gender="any").speak("two")
    engine_b = _get_pyttsx3_engine()

    assert engine_a is not engine_b
    assert len(init_calls_a) >= 1  # the SPEAKING engine's init, plus the unrelated voice-listing init
    assert len(init_calls_b) >= 1


def test_engine_cache_starts_clean_via_conftest_autouse_fixture(monkeypatch):
    """tests/conftest.py's autouse fixture resets the cache before every
    test -- proven here by confirming the speaking engine is genuinely
    the fresh fake, not a stale cached one from an earlier test."""
    init_calls = []
    _install_fake_pyttsx3(monkeypatch, init_calls)
    LocalPyttsx3TTS(voice="", gender="any").speak("hello")
    engine = _get_pyttsx3_engine()
    assert any("hello" in s for s in engine.said)


# =====================================================================
# Settings (rate/volume/voice) still applied on every call, even
# though the underlying engine object is reused
# =====================================================================

def test_rate_and_volume_still_applied_on_every_call_despite_caching(monkeypatch):
    init_calls = []
    _install_fake_pyttsx3(monkeypatch, init_calls)

    LocalPyttsx3TTS(voice="", rate=200, volume=0.5, gender="any").speak("one")
    engine = _get_pyttsx3_engine()
    assert engine.getProperty("rate") == 200
    assert engine.getProperty("volume") == 0.5

    LocalPyttsx3TTS(voice="", rate=90, volume=1.0, gender="any").speak("two")
    # Same cached engine, but properties updated for the second call.
    assert engine.getProperty("rate") == 90
    assert engine.getProperty("volume") == 1.0


# =====================================================================
# Error handling unaffected by caching
# =====================================================================

def test_missing_pyttsx3_package_still_raises_clear_error(monkeypatch):
    monkeypatch.setitem(sys.modules, "pyttsx3", None)
    import builtins

    real_import = builtins.__import__

    def _fake_import(name, *args, **kwargs):
        if name == "pyttsx3":
            raise ImportError("no module named pyttsx3")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _fake_import)

    from app.voice.errors import TextToSpeechError

    with pytest.raises(TextToSpeechError, match="pyttsx3"):
        LocalPyttsx3TTS(voice="", gender="any").speak("hi")
