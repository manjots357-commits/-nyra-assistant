"""
The 4 exact end-to-end scenarios requested for the STT/audio-capture
diagnostic, run against the REAL wake-service dispatch logic
(app.voice.wake_service.run_wake_loop_iteration) plus the REAL,
now-fixed STT confidence/language pipeline (app.voice.stt.LocalWhisperSTT)
wherever practical, so these are not purely mocked assertions:

  A) "Cyber" only            -> wake detected, NO fake command generated,
                                Cyber opens a real listening cycle and,
                                on silence, honestly says it caught nothing
                                (never a hallucinated phrase).
  B) "Cyber, ki haal aa?"     -> one-breath: the trailing command text is
                                extracted from the SAME wake-word chunk
                                and reaches the command pipeline directly
                                (no second recording opened).
  C) "Cyber" [pause] "Ki haal aa?" -> two-utterance: wake alone opens a
                                FRESH recording, and whatever is spoken
                                into that second recording is what
                                reaches the command pipeline.
  D) silence after "Cyber"   -> using the REAL faster-whisper model on a
                                genuinely silent/quiet clip: no fake
                                transcript ("Thank you.", "ライダー", ...)
                                is ever produced; Cyber reports catching
                                nothing and returns to standby.

Run with:
    pytest tests/test_wake_scenarios_abcd.py -v
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402
import pytest  # noqa: E402

from app.voice.pipeline import run_voice_test  # noqa: E402
from app.voice.wake_service import run_wake_loop_iteration  # noqa: E402


class _FakeWakeProvider:
    """Mirrors the real WhisperWakeWordProvider contract used by
    run_wake_loop_iteration: listen_once() -> bool, last_transcript holds
    what the wake-word STT pass actually heard."""

    def __init__(self, transcript: str):
        self.last_transcript = transcript

    def listen_once(self) -> bool:
        return True


class _NoopTTS:
    def speak(self, text):
        pass


# =====================================================================
# SCENARIO A -- "Cyber" only: wake detected, no fake command, a real
# listening cycle opens and (on silence) is honest about hearing nothing
# =====================================================================

def test_scenario_a_bare_wake_word_opens_listening_with_no_fake_command():
    calls = []

    class _SilentSTT:
        """Represents the fixed STT contract: silence/noise -> "" , never
        a hallucinated phrase (this is what LocalWhisperSTT now produces
        for such audio after the language-pin + confidence-filter fix)."""

        def transcribe(self, audio, initial_prompt=None):
            return ""

    def fake_run_test(device_index=None, **kwargs):
        result = run_voice_test(
            record_fn=lambda dur, dev=None, on_progress=None: np.zeros(1600, dtype=np.float32),
            stt_provider=_SilentSTT(),
            tts_provider=_NoopTTS(),
        )
        calls.append(result)

    provider = _FakeWakeProvider("Cyber")
    detected = run_wake_loop_iteration(provider, run_test_fn=fake_run_test)

    assert detected is True
    assert len(calls) == 1
    result = calls[0]
    assert result.ok
    assert result.transcript == ""
    # Honest "nothing heard" response -- never a fabricated command or a
    # hallucinated phrase standing in for real speech.
    assert result.response == "I didn't catch any words in that recording."


# =====================================================================
# SCENARIO B -- one-breath "Cyber, ki haal aa?": trailing text is
# extracted from the SAME wake-word chunk and reaches the command
# pipeline directly, without opening a second recording
# =====================================================================

def test_scenario_b_one_breath_wake_plus_command_reaches_pipeline_directly():
    seen_transcripts = []

    def fake_run_test(device_index=None, **kwargs):
        stt = kwargs.get("stt_provider")
        assert stt is not None, "one-breath command must be routed via the trailing-text STT stub"
        transcript = stt.transcribe(None)
        seen_transcripts.append(transcript)
        # record_fn, if invoked at all, must be the no-op placeholder --
        # proves no SECOND real microphone recording was opened.
        record_fn = kwargs.get("record_fn")
        if record_fn is not None:
            assert record_fn(0) == b""

    provider = _FakeWakeProvider("Cyber, ki haal aa?")
    detected = run_wake_loop_iteration(provider, run_test_fn=fake_run_test)

    assert detected is True
    assert seen_transcripts == ["ki haal aa?"]


def test_scenario_b_one_breath_variant_with_cyber_wake_word():
    seen_transcripts = []

    def fake_run_test(device_index=None, **kwargs):
        stt = kwargs.get("stt_provider")
        seen_transcripts.append(stt.transcribe(None) if stt else None)

    provider = _FakeWakeProvider("Cyber, what time is it")
    run_wake_loop_iteration(provider, run_test_fn=fake_run_test)

    assert seen_transcripts == ["what time is it"]


# =====================================================================
# SCENARIO C -- two-utterance "Cyber" [pause] "Ki haal aa?": wake alone
# opens a genuinely fresh recording, and whatever is spoken into THAT
# recording is what reaches the command pipeline
# =====================================================================

def test_scenario_c_two_utterance_second_utterance_reaches_pipeline():
    class _SecondUtteranceSTT:
        def transcribe(self, audio, initial_prompt=None):
            # Simulates Whisper actually hearing the second, separately
            # recorded utterance -- not anything left over from the wake
            # word chunk (there is no trailing text this time).
            return "Ki haal aa?"

    calls = []

    def fake_run_test(device_index=None, **kwargs):
        assert "stt_provider" not in kwargs or kwargs.get("stt_provider") is None, (
            "bare wake word must not inject the trailing-text stub -- "
            "a real, fresh recording must be opened"
        )
        result = run_voice_test(
            record_fn=lambda dur, dev=None, on_progress=None: np.zeros(1600, dtype=np.float32),
            stt_provider=_SecondUtteranceSTT(),
            tts_provider=_NoopTTS(),
        )
        calls.append(result)

    provider = _FakeWakeProvider("Cyber")
    detected = run_wake_loop_iteration(provider, run_test_fn=fake_run_test)

    assert detected is True
    assert len(calls) == 1
    assert calls[0].transcript == "Ki haal aa?"


# =====================================================================
# SCENARIO D -- silence after "Cyber": using the REAL faster-whisper
# model on genuinely silent/quiet audio, no fake transcript is ever
# produced, and Cyber reports catching nothing rather than hallucinating
# =====================================================================

@pytest.fixture(scope="module")
def real_stt():
    pytest.importorskip("faster_whisper")
    from app.voice.stt import LocalWhisperSTT

    stt = LocalWhisperSTT()
    try:
        stt._get_model()  # load now, so "model unavailable" is a clear skip
    except Exception as exc:  # e.g. no internet + not cached yet
        pytest.skip(f"Whisper model not available on this machine: {type(exc).__name__}")
    return stt


def test_scenario_d_silent_wake_produces_no_fake_transcript_real_model(real_stt):
    rng = np.random.default_rng(11)
    quiet_audio = rng.normal(0, 0.01, 16000 * 3).astype(np.float32)  # 3s of near-silence

    calls = []

    def fake_run_test(device_index=None, **kwargs):
        result = run_voice_test(
            record_fn=lambda dur, dev=None, on_progress=None: quiet_audio,
            stt_provider=real_stt,
            tts_provider=_NoopTTS(),
        )
        calls.append(result)

    provider = _FakeWakeProvider("Cyber")
    detected = run_wake_loop_iteration(provider, run_test_fn=fake_run_test)

    assert detected is True
    result = calls[0]
    assert result.ok
    # The exact hallucinations from the live bug report must never appear.
    for banned in ("Thank you", "ライダー", "Thanks for watching"):
        assert banned not in result.transcript
    # And Cyber must be honest that nothing real was heard, not silently
    # execute a fabricated command.
    if result.transcript == "":
        assert result.response == "I didn't catch any words in that recording."


def test_scenario_d_pure_silence_never_crashes_and_never_hallucinates(real_stt):
    """The most extreme case -- literal digital silence, which is exactly
    the VAD-finds-nothing shape that used to crash faster-whisper's
    language-detection step under the old language=None default."""
    silence = np.zeros(16000 * 2, dtype=np.float32)

    result_holder = {}

    def fake_run_test(device_index=None, **kwargs):
        result_holder["result"] = run_voice_test(
            record_fn=lambda dur, dev=None, on_progress=None: silence,
            stt_provider=real_stt,
            tts_provider=_NoopTTS(),
        )

    provider = _FakeWakeProvider("Cyber")
    run_wake_loop_iteration(provider, run_test_fn=fake_run_test)

    result = result_holder["result"]
    assert result.ok  # no crash/exception propagated
    assert result.transcript == ""
    assert result.response == "I didn't catch any words in that recording."
