"""
STT hallucination/confidence-filter fix -- focused tests.

Root cause (live diagnostic, logs/cyber-ai.log): Whisper repeatedly
returned stock hallucinated phrases ("Thank you.", "Thanks for that.")
on near-silent/noise audio, even though faster-whisper already computes
real per-segment confidence signals for exactly this
(no_speech_prob/avg_logprob/compression_ratio -- see
faster_whisper.transcribe.Segment) -- LocalWhisperSTT.transcribe() just
joined every returned segment's text unconditionally, discarding those
signals entirely.

Fix (app/voice/stt.py): segments are now filtered post-decode using
those same fields, with thresholds matching faster-whisper's OWN
internal defaults (no_speech_threshold=0.6, log_prob_threshold=-1.0,
compression_ratio_threshold=2.4) -- not new arbitrary values, and not a
hardcoded phrase blocklist. A segment with no confidence data at all
(a simplified test double) is kept, never dropped -- this can only ever
make hallucination-shaped audio quieter, never reject real speech a
test fake represents.

Also covers the companion fix: app/voice/pipeline.py::run_voice_test()
now clears the wake-word bias (initial_prompt="") for command/
conversation transcription, matching what app/voice/wake_service.py's
run_first_wake_turn()/run_conversation_turn() already did -- wake-word
detection keeps its "Cyber"/"Cyber" bias, general transcription does not.

Run with:
    pytest tests/test_stt_confidence_filter.py -v
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import pytest  # noqa: E402

from app.voice.stt import (  # noqa: E402
    AVG_LOGPROB_MIN,
    COMPRESSION_RATIO_MAX,
    NO_SPEECH_PROB_MAX,
    LocalWhisperSTT,
)


class FakeSegment:
    def __init__(self, text, no_speech_prob=None, avg_logprob=None, compression_ratio=None):
        self.text = text
        self.no_speech_prob = no_speech_prob
        self.avg_logprob = avg_logprob
        self.compression_ratio = compression_ratio


class FakeSegmentNoConfidence:
    """A minimal double with only `.text` -- exactly what several
    pre-existing tests in this repo already use as their STT fake."""

    def __init__(self, text):
        self.text = text


class FakeModel:
    def __init__(self, segments, capture: dict | None = None):
        self.segments = segments
        self._capture = capture

    def transcribe(self, audio, **kwargs):
        if self._capture is not None:
            self._capture.update(kwargs)
        return self.segments, None


def _audio():
    return np.zeros(16000, dtype=np.float32)


# =====================================================================
# Real Whisper hallucination shapes get dropped
# =====================================================================

def test_high_no_speech_prob_segment_is_dropped():
    stt = LocalWhisperSTT()
    stt._get_model = lambda: FakeModel([
        FakeSegment(" Thank you.", no_speech_prob=0.85, avg_logprob=-0.3, compression_ratio=1.0)
    ])
    assert stt.transcribe(_audio()) == ""


def test_low_avg_logprob_segment_is_dropped():
    stt = LocalWhisperSTT()
    stt._get_model = lambda: FakeModel([
        FakeSegment(" Thanks for watching.", no_speech_prob=0.1, avg_logprob=-1.8, compression_ratio=1.0)
    ])
    assert stt.transcribe(_audio()) == ""


def test_high_compression_ratio_segment_is_dropped():
    """Repetitive/looping hallucination (e.g. "la la la la...")."""
    stt = LocalWhisperSTT()
    stt._get_model = lambda: FakeModel([
        FakeSegment(" la la la la la la", no_speech_prob=0.1, avg_logprob=-0.4, compression_ratio=3.2)
    ])
    assert stt.transcribe(_audio()) == ""


@pytest.mark.parametrize("phrase", [
    "Thank you.", "Thanks for that.", "Thank you all.", "Thanks for watching.",
])
def test_real_reported_hallucinations_are_dropped_when_low_confidence(phrase):
    """The exact phrases from the live bug report, with the confidence
    profile Whisper actually produces for silence/noise (high
    no_speech_prob, poor avg_logprob)."""
    stt = LocalWhisperSTT()
    stt._get_model = lambda: FakeModel([
        FakeSegment(f" {phrase}", no_speech_prob=0.78, avg_logprob=-1.2, compression_ratio=1.1)
    ])
    assert stt.transcribe(_audio()) == ""


# =====================================================================
# Confident, real speech is never affected
# =====================================================================

def test_confident_speech_segment_is_kept():
    stt = LocalWhisperSTT()
    stt._get_model = lambda: FakeModel([
        FakeSegment(" Open Chrome", no_speech_prob=0.03, avg_logprob=-0.2, compression_ratio=1.1)
    ])
    assert stt.transcribe(_audio()) == "Open Chrome"


def test_boundary_values_at_exact_thresholds_are_kept_not_dropped():
    """Filter uses strict '>'/'<' against the thresholds -- a segment
    exactly AT the threshold is not penalized."""
    stt = LocalWhisperSTT()
    stt._get_model = lambda: FakeModel([
        FakeSegment(
            " Open Chrome",
            no_speech_prob=NO_SPEECH_PROB_MAX,
            avg_logprob=AVG_LOGPROB_MIN,
            compression_ratio=COMPRESSION_RATIO_MAX,
        )
    ])
    assert stt.transcribe(_audio()) == "Open Chrome"


def test_mixed_segments_keeps_only_the_confident_part():
    stt = LocalWhisperSTT()
    stt._get_model = lambda: FakeModel([
        FakeSegment(" Thanks for watching.", no_speech_prob=0.9, avg_logprob=-1.5, compression_ratio=1.0),
        FakeSegment(" Cyber open chrome", no_speech_prob=0.02, avg_logprob=-0.2, compression_ratio=1.2),
    ])
    assert stt.transcribe(_audio()) == "Cyber open chrome"


# =====================================================================
# Never a hardcoded phrase blocklist -- confidence-driven only
# =====================================================================

def test_thank_you_with_high_confidence_is_kept():
    """A genuinely, confidently spoken "thank you" (real gratitude, not
    a hallucination) must NOT be rejected just because of its words --
    proves this is a confidence filter, not a banned-phrase list."""
    stt = LocalWhisperSTT()
    stt._get_model = lambda: FakeModel([
        FakeSegment(" Thank you.", no_speech_prob=0.02, avg_logprob=-0.15, compression_ratio=1.0)
    ])
    assert stt.transcribe(_audio()) == "Thank you."


# =====================================================================
# Backward compatibility: simplified test doubles without confidence
# fields are never penalized (fail-open, matches every pre-existing
# FakeSegment/FakeSTT pattern already used across this test suite)
# =====================================================================

def test_segment_without_confidence_attributes_is_kept():
    stt = LocalWhisperSTT()
    stt._get_model = lambda: FakeModel([FakeSegmentNoConfidence(" Cyber open chrome")])
    assert stt.transcribe(_audio()) == "Cyber open chrome"


def test_empty_segment_list_returns_empty_string():
    stt = LocalWhisperSTT()
    stt._get_model = lambda: FakeModel([])
    assert stt.transcribe(_audio()) == ""


# =====================================================================
# The real faster-whisper thresholds are actually passed to the model
# (not just applied post-hoc) -- documents/pins the exact values used
# =====================================================================

def test_thresholds_passed_to_model_match_faster_whisper_defaults():
    capture: dict = {}
    stt = LocalWhisperSTT()
    stt._get_model = lambda: FakeModel([], capture=capture)
    stt.transcribe(_audio())
    assert capture["no_speech_threshold"] == 0.6
    assert capture["log_prob_threshold"] == -1.0
    assert capture["compression_ratio_threshold"] == 2.4
    assert capture["vad_filter"] is True
    assert capture["condition_on_previous_text"] is False


# =====================================================================
# Area D: wake-word bias stays scoped to wake-word detection only
# =====================================================================

def test_wake_word_bias_present_by_default():
    capture: dict = {}
    stt = LocalWhisperSTT()
    stt._get_model = lambda: FakeModel([], capture=capture)
    stt.transcribe(_audio())  # no initial_prompt override -- the wake-word path's own default
    assert "Cyber" in capture["initial_prompt"]
    assert "Cyber" in capture["initial_prompt"]


def test_wake_word_bias_cleared_when_caller_passes_empty_prompt():
    capture: dict = {}
    stt = LocalWhisperSTT()
    stt._get_model = lambda: FakeModel([], capture=capture)
    stt.transcribe(_audio(), initial_prompt="")
    # empty string -> command vocabulary instead of the wake-word bias
    # (the command vocabulary itself still lists "Cyber, Cyber" among others)
    from app.voice.stt import COMMAND_STT_PROMPT
    assert capture["initial_prompt"] == COMMAND_STT_PROMPT
    wake: dict = {}
    stt._get_model = lambda: FakeModel([], capture=wake)
    stt.transcribe(_audio())
    assert capture["initial_prompt"] != wake["initial_prompt"]


def test_run_voice_test_clears_the_wake_bias_for_command_capture():
    """app/voice/pipeline.py::run_voice_test() -- the general command/
    question capture path -- must not carry the Cyber/Cyber wake bias."""
    import numpy as _np

    from app.voice.pipeline import run_voice_test

    captured = {}

    class _CapturingSTT:
        def transcribe(self, audio, initial_prompt=None):
            captured["initial_prompt"] = initial_prompt
            return "what is a black hole"

    class _NoopTTS:
        def speak(self, text):
            pass

    run_voice_test(
        record_fn=lambda dur, dev=None, on_progress=None: _np.zeros(1600, dtype=_np.float32),
        stt_provider=_CapturingSTT(),
        tts_provider=_NoopTTS(),
    )
    assert captured["initial_prompt"] == ""


def test_run_voice_test_still_works_with_a_fake_stt_that_predates_initial_prompt():
    """Backward compatibility: the many existing FakeSTT classes across
    this test suite define transcribe(self, audio) with no
    initial_prompt parameter at all -- run_voice_test() must still work
    against them (falls back to the plain call)."""
    import numpy as _np

    from app.voice.pipeline import run_voice_test

    class _OldStyleFakeSTT:
        def transcribe(self, audio):
            return "open chrome"

    class _NoopTTS:
        def speak(self, text):
            pass

    result = run_voice_test(
        record_fn=lambda dur, dev=None, on_progress=None: _np.zeros(1600, dtype=_np.float32),
        stt_provider=_OldStyleFakeSTT(),
        tts_provider=_NoopTTS(),
    )
    assert result.ok
    assert result.transcript == "open chrome"
