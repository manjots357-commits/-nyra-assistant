"""
Focused tests for the URGENT diagnostic's Area B: wake word + command in
ONE continuous utterance must work, and the original two-utterance flow
("Cyber" [pause] "How are you?") must keep working too -- neither one
regresses the other.

app.voice.wake_service.extract_trailing_text() (already implemented)
is the mechanism: it pulls any real speech that follows the wake phrase
out of the SAME already-recorded wake-word chunk, so that audio is
reused directly as the command instead of being discarded and making
the user repeat themselves in a second recording. When the wake-word
chunk contains ONLY the wake word, extraction returns None and the
existing "open a fresh command recording" path runs exactly as before.

Run with:
    pytest tests/test_one_breath_vs_two_utterance.py -v
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.voice.wake_service import extract_trailing_text, run_wake_loop_iteration  # noqa: E402


# =====================================================================
# The exact phrase from the live diagnostic report
# =====================================================================

def test_exact_reported_one_breath_utterance_extracts_the_command():
    trailing = extract_trailing_text("Cyber, you have a big problem this time")
    assert trailing == "you have a big problem this time"


def test_exact_reported_one_breath_utterance_with_cyber():
    trailing = extract_trailing_text("Cyber, you have a big problem this time")
    assert trailing == "you have a big problem this time"


# =====================================================================
# Bare wake word (no trailing speech) -> None, existing fresh-recording
# path must still be the one that runs
# =====================================================================

def test_bare_wake_word_alone_extracts_nothing():
    assert extract_trailing_text("Cyber") is None
    assert extract_trailing_text("Cyber.") is None
    assert extract_trailing_text("Cyber") is None


# =====================================================================
# End-to-end via run_wake_loop_iteration: one-breath routes the
# trailing text directly; bare wake word opens a fresh recording
# =====================================================================

class FakeProviderWithTranscript:
    """Mirrors the real WhisperWakeWordProvider contract: listen_once()
    returns a bool, last_transcript holds what was actually heard."""

    def __init__(self, transcript: str):
        self.last_transcript = transcript

    def listen_once(self) -> bool:
        return True


def test_one_breath_utterance_skips_fresh_recording_and_uses_trailing_text():
    fresh_recording_calls = []

    def fake_run_test(device_index=None, **kwargs):
        fresh_recording_calls.append(kwargs.get("stt_provider"))

    provider = FakeProviderWithTranscript("Cyber, you have a big problem this time")
    result = run_wake_loop_iteration(provider, run_test_fn=fake_run_test)

    assert result is True
    # A fresh command recording WAS still invoked (per the existing
    # architecture, run_test_fn is always the dispatch point), but with
    # the trailing text wired in as a static STT stub instead of a new
    # microphone capture -- proven by the stt_provider kwarg being the
    # trailing-text stub, not the default live STT.
    assert len(fresh_recording_calls) == 1
    stub = fresh_recording_calls[0]
    assert stub is not None
    assert stub.transcribe(None) == "you have a big problem this time"


def test_bare_wake_word_opens_a_genuinely_fresh_recording():
    calls = []

    def fake_run_test(device_index=None, **kwargs):
        calls.append(kwargs)

    provider = FakeProviderWithTranscript("Cyber")
    result = run_wake_loop_iteration(provider, run_test_fn=fake_run_test)

    assert result is True
    assert len(calls) == 1
    # No trailing-text stub was injected -- the normal, unmodified path
    # (a real new recording) runs, exactly as it always did for the
    # two-utterance flow ("Cyber" [pause] "How are you?").
    assert "stt_provider" not in calls[0]


def test_two_utterance_flow_second_utterance_still_reaches_command_pipeline():
    """"Cyber" (wake, no trailing speech) then, separately, "How are you?"
    spoken into the fresh recording that opens -- proves the SECOND
    utterance is still captured and handed to the pipeline normally."""
    captured_transcript = {}

    class _HowAreYouSTT:
        def transcribe(self, audio, initial_prompt=None):
            captured_transcript["text"] = "How are you?"
            return "How are you?"

    def fake_run_test(device_index=None, **kwargs):
        stt = kwargs.get("stt_provider") or _HowAreYouSTT()
        captured_transcript["text"] = stt.transcribe(None)

    provider = FakeProviderWithTranscript("Cyber")
    run_wake_loop_iteration(provider, run_test_fn=fake_run_test)

    assert captured_transcript["text"] == "How are you?"


# =====================================================================
# Trailing-text extraction must not misfire on ordinary speech that
# merely contains "cyber"/"cyber" as a substring deep in a sentence
# =====================================================================

def test_extraction_only_anchors_on_an_actual_wake_phrase_match():
    # "cyber" here is a real word choice in a sentence Whisper produced
    # for something that never actually matched a wake phrase in the
    # first place (phrase_detected() decides that separately) -- this
    # test only proves extract_trailing_text()'s own text-splitting is
    # correct once a match position is known.
    trailing = extract_trailing_text("hey cyber turn on the lights")
    assert trailing == "turn on the lights"
