"""
Tests for the natural-voice TTS upgrade:

- humanize_for_speech() — rewriting response text for the ear (units,
  bare URLs, long Windows paths, punctuation-driven pacing), applied
  inside speak() only, so the response text the pipeline returns and
  logs is never altered.
- The en-IN guard — an Indian-English voice is never selected while
  VOICE_LANGUAGE asks for en-US, however it was configured; asking for
  en-IN explicitly still works.
- The edge failure cooldown — after a failure, edge is skipped entirely
  for TTS_EDGE_RETRY_SECONDS so being offline costs the timeout once
  rather than once per sentence.
- The edge synthesis timeout.
- _play_audio_file()'s layered backends and temp-file cleanup.

IMPORTANT: like tests/test_tts_voice_output.py, this file covers ONLY
text-to-speech output. Wake-word detection, microphone recording, STT,
command matching, launcher security, permissions, and browser security
are covered by tests/test_phase3.py through test_phase6.py and are
deliberately untouched here.

Run with:

    pytest -q
"""
from __future__ import annotations

import asyncio
import dataclasses
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.voice.errors import TextToSpeechError  # noqa: E402
import app.voice.tts as tts_mod  # noqa: E402
from app.voice.tts import (  # noqa: E402
    DEFAULT_EDGE_FEMALE_VOICE,
    EDGE_EN_US_FEMALE_VOICES,
    EdgeTTS,
    FailureCooldown,
    FallbackTTS,
    LocalPyttsx3TTS,
    _guard_against_indian_voice,
    _play_audio_file,
    get_tts_provider,
    humanize_for_speech,
    reset_edge_cooldown,
    resolve_selected_voice_summary,
    reset_voice_summary_cache,
)


@pytest.fixture(autouse=True)
def _clean_tts_state():
    """Every test starts with no cooldown open and no cached summary."""
    reset_edge_cooldown()
    reset_voice_summary_cache()
    yield
    reset_edge_cooldown()
    reset_voice_summary_cache()


# ---------------------------------------------------------------------
# humanize_for_speech(): units and symbols
# ---------------------------------------------------------------------

@pytest.mark.parametrize(
    "raw,expected_fragment",
    [
        ("CPU at 34% used", "34 percent"),
        ("128GB free", "128 gigabytes"),
        ("512MB cached", "512 megabytes"),
        ("2TB total", "2 terabytes"),
        ("900KB left", "900 kilobytes"),
        ("Took 250ms", "250 milliseconds"),
        ("Chrome -> YouTube", "Chrome to YouTube"),
        ("Chrome & Edge", "Chrome and Edge"),
    ],
)
def test_humanize_expands_units_and_symbols(raw, expected_fragment):
    assert expected_fragment in humanize_for_speech(raw)


def test_humanize_leaves_a_bare_unit_word_in_prose_alone():
    """The digit lookbehind means only "128GB" is rewritten, not the word
    "GB" used on its own."""
    assert "gigabytes" not in humanize_for_speech("The GB variant is fine.")


def test_humanize_does_not_split_a_thousands_separator():
    assert humanize_for_speech("You have 1,000 files.") == "You have 1,000 files."


# ---------------------------------------------------------------------
# humanize_for_speech(): URLs and Windows paths
# ---------------------------------------------------------------------

@pytest.mark.parametrize(
    "raw,expected",
    [
        ("https://www.youtube.com/watch?v=abc", "youtube dot com."),
        ("http://example.org/some/deep/path", "example dot org."),
        ("https://docs.python.org/3/library/re.html", "docs dot python dot org."),
    ],
)
def test_humanize_speaks_urls_as_hosts(raw, expected):
    assert humanize_for_speech(raw) == expected


def test_humanize_collapses_a_long_windows_path_to_its_filename():
    raw = r"Opened C:\Program Files\Google\Chrome\Application\chrome.exe"
    assert humanize_for_speech(raw) == "Opened chrome.exe."


def test_humanize_handles_a_path_with_spaces_in_the_directory_names():
    """Regression: an earlier pattern stopped at the space in "Program
    Files" and read the remaining backslashes out one by one."""
    spoken = humanize_for_speech(r"Saved to C:\Users\hp\My Documents\report.txt")
    assert spoken == "Saved to report.txt."
    assert "\\" not in spoken


def test_humanize_does_not_split_a_filename_or_domain_at_its_dot():
    assert humanize_for_speech("The file chrome.exe is running") == (
        "The file chrome.exe is running."
    )
    assert "youtube. com" not in humanize_for_speech("Loaded youtube.com fine")


# ---------------------------------------------------------------------
# humanize_for_speech(): pacing and pauses
# ---------------------------------------------------------------------

def test_humanize_adds_a_terminal_full_stop_so_the_voice_lands():
    assert humanize_for_speech("Opening YouTube") == "Opening YouTube."


@pytest.mark.parametrize("terminator", [".", "?", "!"])
def test_humanize_keeps_existing_terminal_punctuation(terminator):
    assert humanize_for_speech("Ready" + terminator).endswith(terminator)
    assert not humanize_for_speech("Ready" + terminator).endswith(terminator + ".")


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Okay opening Chrome", "Okay, opening Chrome."),
        # "VS Code" is respelled "V S Code" so the voice never says "versus".
        ("Sure launching VS Code", "Sure, launching V S Code."),
        ("Done closing the browser", "Done, closing the browser."),
        ("Sorry I didn't catch that", "Sorry, I didn't catch that."),
    ],
)
def test_humanize_puts_a_beat_after_an_opening_discourse_marker(raw, expected):
    assert humanize_for_speech(raw) == expected


def test_humanize_does_not_double_up_an_existing_comma():
    assert humanize_for_speech("Okay, opening Chrome.") == "Okay, opening Chrome."


def test_humanize_turns_line_breaks_into_sentence_pauses():
    raw = "CPU at 34 percent\nRAM at 61 percent\ndisk at 70 percent"
    spoken = humanize_for_speech(raw)
    assert spoken == "CPU at 34 percent. RAM at 61 percent. disk at 70 percent."
    assert "\n" not in spoken


def test_humanize_separates_a_run_on_sentence_boundary():
    assert humanize_for_speech("Done.Opening Chrome") == "Done. Opening Chrome."


def test_humanize_collapses_runs_of_whitespace():
    assert humanize_for_speech("Opening    Chrome   now") == "Opening Chrome now."


# ---------------------------------------------------------------------
# humanize_for_speech(): safety properties
# ---------------------------------------------------------------------

@pytest.mark.parametrize("raw", ["", "   ", "\n"])
def test_humanize_passes_empty_text_straight_through(raw):
    assert humanize_for_speech(raw) == raw


def test_humanize_is_idempotent():
    once = humanize_for_speech("Okay opening https://www.youtube.com/watch?v=x at 34%")
    assert humanize_for_speech(once) == once


def test_humanize_is_disabled_by_tts_humanize_false(monkeypatch):
    monkeypatch.setattr(
        tts_mod, "settings", dataclasses.replace(settings, tts_humanize=False)
    )
    assert humanize_for_speech("Opening YouTube") == "Opening YouTube"


def test_humanize_never_raises_and_speaks_the_original_on_failure(monkeypatch):
    def boom(_text):
        raise ValueError("regex exploded")

    monkeypatch.setattr(tts_mod, "_humanize", boom)
    assert humanize_for_speech("Opening YouTube") == "Opening YouTube"


# ---------------------------------------------------------------------
# Humanization happens inside speak(), and nowhere else
# ---------------------------------------------------------------------

class _FakeVoice:
    def __init__(self, voice_id, name):
        self.id = voice_id
        self.name = name
        self.gender = ""


class _FakeEngine:
    def __init__(self, voices):
        self._voices = voices
        self._props = {"voices": voices}
        self.said = []

    def getProperty(self, name):
        return self._props.get(name)

    def setProperty(self, name, value):
        self._props[name] = value

    def say(self, text):
        self.said.append(text)

    def runAndWait(self):
        pass


def _install_fake_pyttsx3(monkeypatch):
    engine = _FakeEngine([
        _FakeVoice("...TTS_MS_EN-US_ZIRA_11.0", "Microsoft Zira Desktop - English (United States)"),
    ])
    module = type("FakePyttsx3", (), {"init": staticmethod(lambda *a, **k: engine)})
    monkeypatch.setitem(sys.modules, "pyttsx3", module)
    return engine


def test_local_provider_speaks_the_humanized_text(monkeypatch):
    engine = _install_fake_pyttsx3(monkeypatch)
    LocalPyttsx3TTS(voice="Zira", gender="female", language="en-US").speak(
        "Okay opening Chrome at 34%"
    )
    assert engine.said == ["Okay, opening Chrome at 34 percent."]


def test_humanization_does_not_change_the_text_the_caller_passed_in():
    """The pipeline's returned/logged response must stay byte-identical --
    tests/test_phase2.py and test_phase4.py assert `tts.spoken ==
    [result.response]` against it."""
    original = "Opening YouTube"
    humanize_for_speech(original)
    assert original == "Opening YouTube"


# ---------------------------------------------------------------------
# The en-IN guard
# ---------------------------------------------------------------------

def test_guard_replaces_an_en_in_voice_when_the_locale_is_en_us():
    assert _guard_against_indian_voice("en-IN-NeerjaNeural", "en-US") == (
        DEFAULT_EDGE_FEMALE_VOICE
    )


@pytest.mark.parametrize("language", ["en-IN", "en-in", "EN-IN", "en_IN"])
def test_guard_allows_en_in_when_en_in_was_explicitly_requested(language):
    assert _guard_against_indian_voice("en-IN-NeerjaNeural", language) == (
        "en-IN-NeerjaNeural"
    )


def test_guard_leaves_a_non_indian_voice_alone():
    assert _guard_against_indian_voice("en-GB-SoniaNeural", "en-GB") == (
        "en-GB-SoniaNeural"
    )


def test_a_stale_en_in_tts_voice_in_env_cannot_override_en_us(monkeypatch):
    """The real failure mode this guards: TTS_VOICE left over from an
    earlier config, silently winning over VOICE_LANGUAGE=en-US."""
    monkeypatch.setattr(
        tts_mod,
        "settings",
        dataclasses.replace(
            settings, tts_voice="en-IN-NeerjaNeural", voice_language="en-US",
            voice_gender="female",
        ),
    )
    assert EdgeTTS().voice == "en-US-JennyNeural"


def test_an_explicit_en_in_setup_still_works_end_to_end(monkeypatch):
    monkeypatch.setattr(
        tts_mod,
        "settings",
        dataclasses.replace(
            settings, tts_voice="", voice_language="en-IN", voice_gender="female",
        ),
    )
    assert EdgeTTS().voice == "en-IN-NeerjaNeural"


def test_voice_summary_reports_the_guarded_voice_not_the_raw_setting(monkeypatch):
    """The dashboard must not advertise a voice that would never be used."""
    monkeypatch.setattr(
        tts_mod,
        "settings",
        dataclasses.replace(
            settings, tts_provider="edge", tts_voice="en-IN-NeerjaNeural",
            voice_language="en-US", voice_gender="female",
        ),
    )
    assert resolve_selected_voice_summary()["voice"] == "en-US-JennyNeural"


def test_curated_en_us_female_voices_are_all_en_us_and_include_the_default():
    assert DEFAULT_EDGE_FEMALE_VOICE in EDGE_EN_US_FEMALE_VOICES
    for voice in EDGE_EN_US_FEMALE_VOICES:
        assert voice.startswith("en-US-")
        assert "en-IN" not in voice


# ---------------------------------------------------------------------
# FailureCooldown and the FallbackTTS cooldown behaviour
# ---------------------------------------------------------------------

class _CountingProvider:
    def __init__(self, error: TextToSpeechError | None = None):
        self.error = error
        self.spoken: list[str] = []
        self.calls = 0

    def speak(self, text: str) -> None:
        self.calls += 1
        if self.error is not None:
            raise self.error
        self.spoken.append(text)


def test_failure_cooldown_starts_and_clears():
    cooldown = FailureCooldown()
    assert not cooldown.active()
    cooldown.start(30)
    assert cooldown.active()
    assert 0 < cooldown.remaining() <= 30
    cooldown.clear()
    assert not cooldown.active()
    assert cooldown.remaining() == 0.0


def test_a_zero_second_cooldown_is_never_active():
    cooldown = FailureCooldown()
    cooldown.start(0)
    assert not cooldown.active()


def test_edge_is_skipped_entirely_while_the_cooldown_is_open():
    """The point of the cooldown: being offline costs the edge timeout
    once, not once per sentence."""
    primary = _CountingProvider(error=TextToSpeechError("no internet"))
    fallback = _CountingProvider()
    tts = FallbackTTS(primary, fallback, cooldown_seconds=60)

    tts.speak("one")
    tts.speak("two")
    tts.speak("three")

    assert primary.calls == 1, "edge should only have been tried once"
    assert fallback.spoken == ["one", "two", "three"]


def test_edge_is_retried_once_the_cooldown_lapses():
    primary = _CountingProvider(error=TextToSpeechError("no internet"))
    fallback = _CountingProvider()
    cooldown = FailureCooldown()
    tts = FallbackTTS(primary, fallback, cooldown=cooldown, cooldown_seconds=60)

    tts.speak("one")
    assert primary.calls == 1
    cooldown.clear()  # stand-in for "60 seconds have passed"
    tts.speak("two")
    assert primary.calls == 2


def test_a_success_clears_an_earlier_cooldown():
    primary = _CountingProvider(error=TextToSpeechError("no internet"))
    fallback = _CountingProvider()
    cooldown = FailureCooldown()
    tts = FallbackTTS(primary, fallback, cooldown=cooldown, cooldown_seconds=0)

    tts.speak("one")            # fails, opens a 0s (already-lapsed) cooldown
    primary.error = None        # network comes back
    tts.speak("two")
    assert not cooldown.active()
    assert primary.spoken == ["two"]


def test_a_directly_constructed_fallback_tts_has_its_own_cooldown():
    """Two FallbackTTS instances must not leak cooldown state into each
    other -- only get_tts_provider() opts into the shared process-wide one."""
    a = FallbackTTS(_CountingProvider(error=TextToSpeechError("x")), _CountingProvider())
    b = FallbackTTS(_CountingProvider(), _CountingProvider())
    a.speak("hi")
    assert a.cooldown.active()
    assert not b.cooldown.active()


def test_get_tts_provider_uses_the_shared_process_wide_cooldown(monkeypatch):
    monkeypatch.setattr(
        tts_mod, "settings", dataclasses.replace(settings, tts_provider="edge")
    )
    first = get_tts_provider()
    second = get_tts_provider()
    assert first.cooldown is second.cooldown is tts_mod._edge_cooldown


def test_cooldown_seconds_defaults_to_the_configured_setting(monkeypatch):
    monkeypatch.setattr(
        tts_mod, "settings", dataclasses.replace(settings, tts_edge_retry_seconds=99.0)
    )
    tts = FallbackTTS(_CountingProvider(), _CountingProvider())
    assert tts.cooldown_seconds == 99.0


def test_both_providers_failing_still_raises_the_fallback_error():
    tts = FallbackTTS(
        _CountingProvider(error=TextToSpeechError("no internet")),
        _CountingProvider(error=TextToSpeechError("no voices installed")),
    )
    with pytest.raises(TextToSpeechError, match="no voices installed"):
        tts.speak("hi")


# ---------------------------------------------------------------------
# Edge synthesis timeout
# ---------------------------------------------------------------------

def _install_fake_edge_tts(monkeypatch, communicate_cls):
    module = type("FakeEdgeTTS", (), {"Communicate": communicate_cls})
    monkeypatch.setitem(sys.modules, "edge_tts", module)
    return module


def test_edge_synthesis_timeout_raises_a_clear_text_to_speech_error(monkeypatch):
    class SlowCommunicate:
        def __init__(self, text, voice, **kwargs):
            pass

        async def save(self, out_path):
            await asyncio.sleep(5)

    _install_fake_edge_tts(monkeypatch, SlowCommunicate)
    monkeypatch.setattr(tts_mod, "_play_audio_file", lambda path: None)

    provider = EdgeTTS(voice="en-US-JennyNeural", timeout=0.05)
    with pytest.raises(TextToSpeechError, match="timed out"):
        provider.speak("hello")


def test_an_edge_timeout_falls_back_to_the_local_voice(monkeypatch):
    """The behaviour that actually matters: a hung network makes CYBER AI
    speak with the offline voice, not go silent."""
    class SlowCommunicate:
        def __init__(self, text, voice, **kwargs):
            pass

        async def save(self, out_path):
            await asyncio.sleep(5)

    _install_fake_edge_tts(monkeypatch, SlowCommunicate)
    fallback = _CountingProvider()
    FallbackTTS(EdgeTTS(voice="en-US-JennyNeural", timeout=0.05), fallback).speak("hi")
    assert fallback.spoken == ["hi"]


def test_edge_reports_an_error_when_the_service_returns_no_audio(monkeypatch):
    class EmptyCommunicate:
        def __init__(self, text, voice, **kwargs):
            pass

        async def save(self, out_path):
            Path(out_path).write_bytes(b"")

    _install_fake_edge_tts(monkeypatch, EmptyCommunicate)
    with pytest.raises(TextToSpeechError, match="no audio"):
        EdgeTTS(voice="en-US-JennyNeural").speak("hello")


def test_edge_passes_the_configured_pitch_through(monkeypatch):
    seen = {}

    class PitchCommunicate:
        def __init__(self, text, voice, rate=None, volume=None, pitch=None):
            seen["pitch"] = pitch

        async def save(self, out_path):
            Path(out_path).write_bytes(b"audio")

    _install_fake_edge_tts(monkeypatch, PitchCommunicate)
    monkeypatch.setattr(tts_mod, "_play_audio_file", lambda path: None)

    EdgeTTS(voice="en-US-JennyNeural", pitch="-2Hz").speak("hello")
    assert seen["pitch"] == "-2Hz"


def test_edge_omits_pitch_on_a_version_that_does_not_support_it(monkeypatch):
    """An older pinned edge-tts must degrade to no pitch control rather
    than crash on an unexpected keyword."""
    class NoPitchCommunicate:
        def __init__(self, text, voice, rate=None, volume=None):
            pass

        async def save(self, out_path):
            Path(out_path).write_bytes(b"audio")

    _install_fake_edge_tts(monkeypatch, NoPitchCommunicate)
    monkeypatch.setattr(tts_mod, "_play_audio_file", lambda path: None)

    EdgeTTS(voice="en-US-JennyNeural", pitch="-2Hz").speak("hello")  # must not raise


# ---------------------------------------------------------------------
# Temporary audio files: unique per utterance, always cleaned up
# ---------------------------------------------------------------------

def _install_saving_edge_tts(monkeypatch, seen_paths):
    class SavingCommunicate:
        def __init__(self, text, voice, **kwargs):
            pass

        async def save(self, out_path):
            seen_paths.append(out_path)
            Path(out_path).write_bytes(b"audio")

    _install_fake_edge_tts(monkeypatch, SavingCommunicate)


def test_each_utterance_gets_its_own_temp_file(monkeypatch):
    """Regression: a single fixed filename meant two overlapping speak()
    calls could play each other's audio."""
    seen: list[str] = []
    _install_saving_edge_tts(monkeypatch, seen)
    monkeypatch.setattr(tts_mod, "_play_audio_file", lambda path: None)

    provider = EdgeTTS(voice="en-US-JennyNeural")
    provider.speak("one")
    provider.speak("two")

    assert len(seen) == 2
    assert seen[0] != seen[1]


def test_the_temp_file_is_removed_after_playback(monkeypatch):
    seen: list[str] = []
    _install_saving_edge_tts(monkeypatch, seen)
    monkeypatch.setattr(tts_mod, "_play_audio_file", lambda path: None)

    EdgeTTS(voice="en-US-JennyNeural").speak("hello")
    assert not Path(seen[0]).exists()


def test_the_temp_file_is_removed_even_when_playback_fails(monkeypatch):
    seen: list[str] = []
    _install_saving_edge_tts(monkeypatch, seen)

    def boom(path):
        raise TextToSpeechError("no audio device")

    monkeypatch.setattr(tts_mod, "_play_audio_file", boom)

    with pytest.raises(TextToSpeechError):
        EdgeTTS(voice="en-US-JennyNeural").speak("hello")
    assert not Path(seen[0]).exists()


# ---------------------------------------------------------------------
# _play_audio_file(): layered backends
# ---------------------------------------------------------------------

def test_play_audio_file_uses_the_first_backend_that_works(monkeypatch):
    calls = []
    monkeypatch.setattr(
        tts_mod,
        "_AUDIO_PLAYERS",
        (
            ("first", lambda p: calls.append("first")),
            ("second", lambda p: calls.append("second")),
        ),
    )
    _play_audio_file("x.mp3")
    assert calls == ["first"]


def test_play_audio_file_falls_through_to_the_next_backend(monkeypatch):
    calls = []

    def missing(_path):
        raise ImportError("no soundfile")

    monkeypatch.setattr(
        tts_mod,
        "_AUDIO_PLAYERS",
        (
            ("first", missing),
            ("second", lambda p: calls.append("second")),
        ),
    )
    _play_audio_file("x.mp3")
    assert calls == ["second"]


def test_play_audio_file_raises_only_when_every_backend_fails(monkeypatch):
    def missing(_path):
        raise ImportError("not installed")

    monkeypatch.setattr(
        tts_mod, "_AUDIO_PLAYERS", (("first", missing), ("second", missing))
    )
    with pytest.raises(TextToSpeechError, match="any available backend"):
        _play_audio_file("x.mp3")


# ---------------------------------------------------------------------
# Voice summary caching
# ---------------------------------------------------------------------

def test_voice_summary_is_cached_between_calls(monkeypatch):
    """The dashboard polls /api/status continuously; resolving the local
    provider means initialising a COM speech engine each time."""
    calls = {"n": 0}
    real = tts_mod._resolve_selected_voice_summary_uncached

    def counting():
        calls["n"] += 1
        return real()

    monkeypatch.setattr(tts_mod, "_resolve_selected_voice_summary_uncached", counting)
    resolve_selected_voice_summary()
    resolve_selected_voice_summary()
    resolve_selected_voice_summary()
    assert calls["n"] == 1


def test_resetting_the_cache_forces_a_fresh_resolution(monkeypatch):
    calls = {"n": 0}
    real = tts_mod._resolve_selected_voice_summary_uncached

    def counting():
        calls["n"] += 1
        return real()

    monkeypatch.setattr(tts_mod, "_resolve_selected_voice_summary_uncached", counting)
    resolve_selected_voice_summary()
    reset_voice_summary_cache()
    resolve_selected_voice_summary()
    assert calls["n"] == 2


def test_a_cached_summary_cannot_be_mutated_by_a_caller():
    first = resolve_selected_voice_summary()
    first["voice"] = "tampered"
    assert resolve_selected_voice_summary()["voice"] != "tampered"


# ---------------------------------------------------------------------
# Event loop safety and fallback visibility regression tests
# ---------------------------------------------------------------------

def test_edge_tts_synthesize_to_file_in_sync_context(monkeypatch, tmp_path):
    class NormalCommunicate:
        def __init__(self, text, voice, **kwargs):
            pass

        async def save(self, out_path):
            Path(out_path).write_bytes(b"audio data")

    _install_fake_edge_tts(monkeypatch, NormalCommunicate)
    out_file = str(tmp_path / "sync_out.mp3")
    provider = EdgeTTS(voice="en-US-JennyNeural")
    latency = provider.synthesize_to_file("hello world", out_file)
    assert latency > 0
    assert Path(out_file).read_bytes() == b"audio data"


def test_edge_tts_synthesize_to_file_in_running_event_loop_context(monkeypatch, tmp_path):
    """
    Regression test for: 'asyncio.run() cannot be called from a running event loop'.
    When called from inside an active asyncio event loop (e.g. FastAPI / AnyIO runner),
    EdgeTTS.synthesize_to_file must delegate to a worker thread and succeed cleanly.
    """
    class NormalCommunicate:
        def __init__(self, text, voice, **kwargs):
            pass

        async def save(self, out_path):
            Path(out_path).write_bytes(b"async audio data")

    _install_fake_edge_tts(monkeypatch, NormalCommunicate)
    out_file = str(tmp_path / "async_out.mp3")
    provider = EdgeTTS(voice="en-US-JennyNeural")

    async def _run_in_loop():
        return provider.synthesize_to_file("hello from event loop", out_file)

    latency = asyncio.run(_run_in_loop())
    assert latency > 0
    assert Path(out_file).read_bytes() == b"async audio data"


def test_edge_tts_speak_in_running_event_loop_context(monkeypatch):
    """
    Calling EdgeTTS.speak() inside a running event loop must not crash on asyncio.run().
    """
    played = []

    class NormalCommunicate:
        def __init__(self, text, voice, **kwargs):
            pass

        async def save(self, out_path):
            Path(out_path).write_bytes(b"speak audio")

    _install_fake_edge_tts(monkeypatch, NormalCommunicate)
    monkeypatch.setattr(tts_mod, "_play_audio_file", lambda p: played.append(p))

    provider = EdgeTTS(voice="en-US-JennyNeural")

    async def _speak_in_loop():
        provider.speak("speaking inside event loop")

    asyncio.run(_speak_in_loop())
    assert len(played) == 1


def test_fallback_tts_in_running_event_loop_does_not_trip_fallback(monkeypatch, tmp_path):
    """
    In an event loop context, EdgeTTS succeeds so FallbackTTS must not fall back
    to pyttsx3 / Microsoft Zira.
    """
    class NormalCommunicate:
        def __init__(self, text, voice, **kwargs):
            pass

        async def save(self, out_path):
            Path(out_path).write_bytes(b"primary voice audio")

    _install_fake_edge_tts(monkeypatch, NormalCommunicate)
    monkeypatch.setattr(tts_mod, "_play_audio_file", lambda p: None)

    fallback = _CountingProvider()
    tts = FallbackTTS(EdgeTTS(voice="en-US-JennyNeural"), fallback)

    async def _call():
        tts.speak("test utterance")

    asyncio.run(_call())
    assert fallback.spoken == []
    assert tts.is_fallback_active() is False


def test_misleading_error_message_does_not_claim_internet_access_on_code_error(monkeypatch, tmp_path):
    """
    A runtime code error (e.g. ValueError, TypeError) must never be falsely
    reported as 'requires internet access'.
    """
    class CodeErrorCommunicate:
        def __init__(self, text, voice, **kwargs):
            pass

        async def save(self, out_path):
            raise ValueError("invalid math calculation or internal bug")

    _install_fake_edge_tts(monkeypatch, CodeErrorCommunicate)
    out_file = str(tmp_path / "err_out.mp3")
    provider = EdgeTTS(voice="en-US-JennyNeural")

    with pytest.raises(TextToSpeechError) as exc_info:
        provider.synthesize_to_file("trigger error", out_file)

    err_str = str(exc_info.value)
    assert "requires internet access" not in err_str
    assert "Edge TTS synthesis error" in err_str
    assert "invalid math calculation" in err_str


def test_fallback_visibility_and_hud_system_checks():
    """
    Ensures fallback status methods exist, voice summary reflects fallback state,
    and dashboard system checks report 'Degraded (Fallback)' when active.
    """
    from app.voice.tts import is_fallback_active, get_fallback_cooldown_remaining, reset_edge_cooldown, _edge_cooldown
    from app.dashboard.server import _system_checks

    reset_edge_cooldown()
    assert is_fallback_active() is False
    assert get_fallback_cooldown_remaining() == 0.0

    summary_normal = resolve_selected_voice_summary()
    assert summary_normal["fallback_active"] is False
    assert summary_normal["fallback_cooldown_remaining"] == 0.0

    # Simulate active fallback
    _edge_cooldown.start(45.0)
    try:
        assert is_fallback_active() is True
        assert get_fallback_cooldown_remaining() > 0.0

        summary_degraded = resolve_selected_voice_summary()
        assert summary_degraded["fallback_active"] is True
        assert summary_degraded["fallback_cooldown_remaining"] > 0.0

        checks = _system_checks({}, {"enabled": True}, {"state": "STANDBY"})
        by_label = {c["label"]: c for c in checks}
        assert by_label["TTS"]["state"] == "Degraded (Fallback)"
        assert by_label["TTS"]["ok"] is False
    finally:
        reset_edge_cooldown()

    # Back to normal
    assert is_fallback_active() is False
    checks = _system_checks({}, {"enabled": True}, {"state": "STANDBY"})
    by_label = {c["label"]: c for c in checks}
    assert by_label["TTS"]["state"] == "Ready"
    assert by_label["TTS"]["ok"] is True
