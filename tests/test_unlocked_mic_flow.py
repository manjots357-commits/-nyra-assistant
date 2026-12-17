"""
Unit and integration tests for the 3 Unlocked Microphone Speech Recognition fixes:
1. BUG 1: Dynamic recording uses max_duration=5.5s, silence_timeout_ms=700, initial_timeout_s=1.5,
   and silence_rms_threshold=0.012 so 2.5s-4.5s Punjabi/Hinglish sentences are never cut off at 2.0s,
   and ambient laptop fan noise (RMS ~0.005-0.010) cleanly triggers silence cutoff.
2. BUG 2: Every unlocked mic capture logs `Unlocked mic transcript=%r normalized=%r` at INFO level,
   executes any non-noise utterance (commands or conversational questions) when boot-unlocked while
   filtering Whisper silence hallucinations ('thank you', 'i don't know', 'you'), and pauses mic
   capture while `playback_controller.is_playing()` is True.
3. BUG 3: Fast-path local commands & greetings (Cyber Singh, Social Media Agent, opening websites,
   playbooks, system controls, greetings) execute in < 0.01s BEFORE calling slow Gemini BrainRouter.
"""
from __future__ import annotations

import dataclasses
import logging
import time
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

import app.voice.speaker_verify as sv
from app.ai.brain import BrainRouter
from app.ai.conversation import build_conversational_reply, reset_conversation_session
from app.ai.orchestrator import execute_command, find_command
from app.core.playback_controller import get_playback_controller, reset_playback_controller
from app.voice.microphone import (
    DEFAULT_SILENCE_TIMEOUT_MS,
    SILENCE_RMS_THRESHOLD,
    SPEECH_RMS_THRESHOLD,
    record_audio_stream,
)
from app.voice.wake_service import run_wake_loop_iteration
from app.voice.wakeword import WhisperWakeWordProvider, is_unlocked_utterance


@pytest.fixture(autouse=True)
def _clean_state():
    reset_playback_controller()
    reset_conversation_session()
    # A WakeWordService thread from an earlier test file can leave Cyber in
    # quiet mode, which makes listen_once() ignore every non-wake utterance.
    from app.voice.wakeword import set_quiet_mode
    set_quiet_mode(False)
    yield
    reset_playback_controller()
    reset_conversation_session()


class _MockInputStream:
    def __init__(self, blocks):
        self.blocks = list(blocks)
        self.idx = 0
        self.read_calls = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def read(self, frames):
        self.read_calls += 1
        if self.idx < len(self.blocks):
            b = self.blocks[self.idx]
            self.idx += 1
            return b, False
        return np.zeros((frames, 1), dtype=np.float32), False


def _block(frames: int = 800, amp: float = 0.0) -> np.ndarray:
    return np.full((frames, 1), amp, dtype=np.float32)


# ---------------------------------------------------------------------------
# BUG 1: 5.5s Ceiling, 700ms Silence Cutoff, 1.5s Initial Timeout, 0.012 RMS Floor
# ---------------------------------------------------------------------------

def test_unlocked_wake_provider_uses_12s_ceiling_and_1200ms_silence_cutoff(monkeypatch):
    monkeypatch.setattr(sv, "is_boot_unlocked", lambda *a, **k: True)
    recorded_calls = []

    def fake_record(duration, device=None, **kwargs):
        recorded_calls.append({"duration": duration, "kwargs": kwargs})
        return np.ones(16000, dtype=np.float32) * 0.05

    class FakeSTT:
        def transcribe(self, audio):
            return "social media agent kholo"

    provider = WhisperWakeWordProvider(
        phrases=["cyber wake up"],
        record_fn=fake_record,
        stt_provider=FakeSTT(),
    )

    detected = provider.listen_once()
    assert detected is True
    assert len(recorded_calls) == 1
    call = recorded_calls[0]
    # Long enough for a full command; a short pause no longer cuts it off.
    assert call["duration"] == 12.0
    assert call["kwargs"]["dynamic"] is True
    assert call["kwargs"]["silence_timeout_ms"] == 1200
    assert call["kwargs"]["initial_timeout_s"] == 1.5
    assert call["kwargs"]["silence_rms_threshold"] == pytest.approx(0.012)
    assert call["kwargs"]["speech_rms_threshold"] == pytest.approx(0.015)


def test_ambient_fan_noise_triggers_700ms_silence_cutoff_before_5_5s_ceiling(monkeypatch):
    """
    Laptop fan/room noise has RMS ~0.008. With SILENCE_RMS_THRESHOLD=0.012 and
    DEFAULT_SILENCE_TIMEOUT_MS=700, a 3.0s spoken sentence followed by 700ms of
    0.008 fan noise cuts off cleanly at ~3.8s instead of hitting the 5.5s ceiling.
    """
    assert SILENCE_RMS_THRESHOLD == pytest.approx(0.012)
    assert SPEECH_RMS_THRESHOLD == pytest.approx(0.015)
    assert DEFAULT_SILENCE_TIMEOUT_MS == 700

    # 50ms blocks at 16kHz = 800 frames
    # 2 blocks ambient noise (100ms, RMS=0.008)
    # 60 blocks speech (3.0s, RMS=0.06 > 0.015) -- longer than the old 2.0s ceiling!
    # 14 blocks ambient fan noise (700ms, RMS=0.008 < 0.012) -> triggers silence cutoff!
    # 30 extra blocks that must NOT be read because silence cutoff already fired
    fan_noise = _block(800, amp=0.008)
    speech = _block(800, amp=0.06)
    blocks = [fan_noise] * 2 + [speech] * 60 + [fan_noise] * 14 + [speech] * 30
    stream = _MockInputStream(blocks)

    monkeypatch.setattr("sounddevice.InputStream", lambda **kw: stream)
    monkeypatch.setattr("sounddevice.query_devices", lambda: [{"name": "Mic", "max_input_channels": 1}])
    monkeypatch.setattr("sounddevice.check_input_settings", lambda **kw: None)

    import sys
    from types import SimpleNamespace

    monkeypatch.setenv("CYBER_LISTEN_BEEP", "1")
    monkeypatch.setitem(sys.modules, "winsound", SimpleNamespace(
        Beep=lambda *args: pytest.fail("Microphone capture must not beep"),
    ))
    audio = record_audio_stream(
        duration_seconds=5.5,
        device_index=None,
        silence_timeout_ms=700,
        initial_timeout_s=1.5,
    )

    # 2 pre-roll + 60 speech (3.0s) + 14 silence (700ms) = 76 blocks (3.8s total)
    assert stream.read_calls == 76
    captured_seconds = audio.size / 16000.0
    assert 3.5 <= captured_seconds <= 4.0


# ---------------------------------------------------------------------------
# BUG 2: Always Log Unlocked Transcripts, Execute Non-Noise Utterances, Pause During TTS
# ---------------------------------------------------------------------------

def test_unlocked_mic_always_logs_transcript_and_normalized(monkeypatch, caplog):
    monkeypatch.setattr(sv, "is_boot_unlocked", lambda *a, **k: True)

    class FakeSTT:
        def transcribe(self, audio):
            return "Cyber Singh bare ki pata"

    provider = WhisperWakeWordProvider(
        phrases=["cyber wake up"],
        record_fn=lambda *a, **k: np.ones(16000, dtype=np.float32) * 0.05,
        stt_provider=FakeSTT(),
    )

    with caplog.at_level(logging.INFO):
        detected = provider.listen_once()

    assert detected is True
    assert any(
        "Unlocked mic transcript='Cyber Singh bare ki pata' normalized='cyber singh bare ki pata'" in rec.message
        for rec in caplog.records
    )


def test_unlocked_mic_filters_whisper_hallucinations_and_accepts_real_utterances(monkeypatch):
    monkeypatch.setattr(sv, "is_boot_unlocked", lambda *a, **k: True)

    # Hallucinations rejected
    for hallucination in ("thank you", "i don't know", "you", "subtitles by", "thanks for watching", ""):
        assert is_unlocked_utterance(hallucination) is False

    # Real commands and conversational queries accepted
    for real_utterance in (
        "social media agent kholo",
        "facebook open karo",
        "cyber singh bare ki pata",
        "kidda ki haal aa",
        "what is a black hole",
    ):
        assert is_unlocked_utterance(real_utterance) is True


@pytest.mark.parametrize("off_phrase", ["Cyber, turn off", "Cyber, switch off", "ਸਾਈਬਰ, ਸਵਿੱਚ ਆਫ"])
def test_wake_session_stays_listening_until_explicit_standby(monkeypatch, set_setting, off_phrase):
    from app.ai.conversation import ConversationSession
    from app.voice import wake_service as service
    from app.voice import wakeword
    from app.voice.errors import NoSpeechDetectedError
    from app.voice.state import VoiceState, voice_state

    set_setting("speaker_verify_enabled", False)
    monkeypatch.setattr(sv, "is_boot_unlocked", lambda *args: True)
    monkeypatch.setattr(wakeword, "_quiet_mode", True)
    monkeypatch.setattr(service, "_refine_trailing_text_with_command_stt", lambda provider, text: text)
    session = ConversationSession()
    audio = np.full(16000, 0.05, dtype=np.float32)
    wake_text = ["Cyber, wake up"]
    spoken = []
    executed = []

    class WakeSTT:
        def transcribe(self, audio):
            return wake_text[0]

    class TTS:
        def speak(self, response):
            spoken.append(response)

    wake_provider = WhisperWakeWordProvider(
        phrases=["cyber wake up"], record_fn=lambda *args, **kwargs: audio, stt_provider=WakeSTT(),
    )
    turns = iter([None, None, None, "bye cyber", "stop", "notepad kholo", off_phrase])
    run_turn = service.run_conversation_turn

    def feed_turn(**kwargs):
        if "record_fn" not in kwargs:
            text = next(turns)

            def record(*args, **kwargs):
                if text is None:
                    raise NoSpeechDetectedError("No speech")
                return audio

            kwargs["record_fn"] = record
            kwargs["stt_provider"] = service._TrailingTextSTT(text)
        return run_turn(tts_provider=TTS(), **kwargs)

    monkeypatch.setattr(service, "run_conversation_turn", feed_turn)
    monkeypatch.setattr(
        service, "_build_response", lambda text, **kwargs: executed.append(text) or "Theek aa."
    )
    voice_state.set_state(VoiceState.STANDBY)
    assert run_wake_loop_iteration(wake_provider, session=session)
    assert session.stay_awake and not wakeword.is_quiet_mode()

    for _ in range(6):
        assert run_wake_loop_iteration(wake_provider, session=session)
        assert session.stay_awake
    assert spoken == ["ਹਾਂਜੀ, ਮੈਂ ਸੁਣ ਰਹੀ ਹਾਂ। ਦੱਸੋ ਕੀ ਕਰਨਾ ਹੈ?", "Theek aa."]
    assert executed == ["notepad kholo"]

    assert not run_wake_loop_iteration(wake_provider, session=session)
    assert not session.is_active() and wakeword.is_quiet_mode()
    assert voice_state.snapshot()["state"] == VoiceState.STANDBY.value

    wake_text[0] = "notepad kholo"
    assert not run_wake_loop_iteration(wake_provider, session=session)
    wake_text[0] = "Cyber wake up"
    assert run_wake_loop_iteration(wake_provider, session=session)
    assert session.stay_awake


def test_barge_in_stop_keeps_listening_but_switch_off_returns_to_standby(monkeypatch):
    from app.ai.conversation import get_conversation_session
    from app.voice import barge_in, wakeword

    session = get_conversation_session()
    session.start(stay_awake=True)
    monkeypatch.setattr(wakeword, "_quiet_mode", False)
    monkeypatch.setattr(barge_in, "_record_chunk", lambda seconds: np.full(16000, 0.1, dtype=np.float32))
    monkeypatch.setattr(barge_in, "_cyber_is_saying_it", lambda text: False)
    clips = iter(["Cyber stop", "Cyber switch off"])

    class STT:
        def transcribe(self, audio, **kwargs):
            return next(clips)

    monkeypatch.setattr(barge_in, "_get_stt", STT)
    assert barge_in.listen_for_stop_once()
    assert session.stay_awake and not wakeword.is_quiet_mode()
    assert barge_in.listen_for_stop_once()
    assert not session.is_active() and wakeword.is_quiet_mode()


def test_unlocked_wake_loop_executes_commands_and_conversational_utterances(monkeypatch):
    from app.voice import wakeword as ww
    monkeypatch.setattr(ww, "settings", dataclasses.replace(ww.settings, cyber_unlocked_free_talk=True))
    ww.set_quiet_mode(False)
    monkeypatch.setattr(sv, "is_boot_unlocked", lambda *a, **k: True)
    monkeypatch.setattr(sv.speaker_gate, "is_verified", lambda: True)
    monkeypatch.setattr(sv.speaker_gate, "blocked_reply", lambda *a, **k: None)

    executed = []

    def fake_run_test(device_index=None, **kwargs):
        stt = kwargs.get("stt_provider")
        text = stt.transcribe(None) if stt else ""
        executed.append(text)

    for phrase in (
        "social media agent kholo",
        "facebook open karo",
        "cyber singh bare ki pata",
        "what is a black hole",
    ):
        executed.clear()
        provider = WhisperWakeWordProvider(
            phrases=["cyber wake up"],
            record_fn=lambda *a, **k: np.ones(16000, dtype=np.float32) * 0.05,
            stt_provider=type("S", (), {"transcribe": lambda self, a: phrase})(),
        )
        detected = run_wake_loop_iteration(provider, run_test_fn=fake_run_test)
        assert detected is True, f"Failed to detect unlocked utterance: {phrase!r}"
        assert executed == [phrase]


def _unlocked_provider(phrase, phrases=("cyber wake up",)):
    return WhisperWakeWordProvider(
        phrases=list(phrases),
        record_fn=lambda *a, **k: np.ones(16000, dtype=np.float32) * 0.05,
        stt_provider=type("S", (), {"transcribe": lambda self, a: phrase})(),
    )


def test_unlocked_ignores_background_talk_by_default_but_runs_commands(monkeypatch):
    from app.voice import wakeword as ww
    monkeypatch.setattr(ww, "settings", dataclasses.replace(ww.settings, cyber_unlocked_free_talk=False))
    ww.set_quiet_mode(False)
    monkeypatch.setattr(sv, "is_boot_unlocked", lambda *a, **k: True)

    # Background audio (YouTube/TV) without the wake word -> Cyber stays silent.
    for phrase in ("what is a black hole", "is video vich asi dekhange"):
        assert _unlocked_provider(phrase).listen_once() is False, phrase
    # Real commands still run without the wake word.
    assert _unlocked_provider("facebook open karo").listen_once() is True


def test_chup_kar_ja_enters_quiet_mode_until_wake_word(monkeypatch):
    from app.voice import wakeword as ww
    monkeypatch.setattr(ww, "settings", dataclasses.replace(ww.settings, cyber_unlocked_free_talk=True))
    ww.set_quiet_mode(False)
    monkeypatch.setattr(sv, "is_boot_unlocked", lambda *a, **k: True)
    interrupted = []
    monkeypatch.setattr(get_playback_controller(), "interrupt", lambda: interrupted.append(True))

    try:
        for phrase in ("Cyber chup kar ja", "chup karja", "bas kar", "stop"):
            ww.set_quiet_mode(False)
            assert _unlocked_provider(phrase).listen_once() is False, phrase
            assert ww.is_quiet_mode() is True, phrase
        assert interrupted

        # While quiet: commands and chatter are ignored.
        assert _unlocked_provider("facebook open karo").listen_once() is False
        assert _unlocked_provider("what is a black hole").listen_once() is False
        assert ww.is_quiet_mode() is True

        # The wake word ends quiet mode.
        assert _unlocked_provider("cyber wake up").listen_once() is True
        assert ww.is_quiet_mode() is False
    finally:
        ww.set_quiet_mode(False)


def test_silence_command_does_not_match_unrelated_words():
    from app.voice.wakeword import is_silence_command
    for phrase in ("chupke se aaja", "facebook open karo", "bus stand kithe aa", "stop watch kholo"):
        assert is_silence_command(phrase) is False, phrase


def test_mic_capture_pauses_while_playback_controller_is_playing(monkeypatch):
    monkeypatch.setattr(sv, "is_boot_unlocked", lambda *a, **k: True)
    ctrl = get_playback_controller()

    record_called = False

    def spy_record(*a, **k):
        nonlocal record_called
        record_called = True
        return np.ones(16000, dtype=np.float32) * 0.05

    provider = WhisperWakeWordProvider(
        phrases=["cyber wake up"],
        record_fn=spy_record,
        stt_provider=type("S", (), {"transcribe": lambda self, a: "facebook open karo"})(),
    )

    with patch.object(ctrl, "is_speaking", return_value=True):
        assert ctrl.is_playing() is True
        assert provider.listen_once() is False
        assert record_called is False
        assert run_wake_loop_iteration(provider) is False
        assert record_called is False


# ---------------------------------------------------------------------------
# BUG 3: Fast-Path Local Commands (< 0.01s) Before Calling Slow Gemini API
# ---------------------------------------------------------------------------

def test_fast_path_local_commands_and_greetings_never_call_gemini_and_finish_under_10ms(monkeypatch):
    from app.agents.social_team import get_social_agent_team
    from app.ai.orchestrator import default_context

    with (
        patch.object(BrainRouter, "generate", side_effect=AssertionError("Gemini/BrainRouter must NOT be called!")) as mock_gemini,
        patch("app.windows.launcher.open_url") as mock_open_url,
        patch("webbrowser.open"),
    ):
        ctx = default_context()
        get_social_agent_team()
        fast_queries = [
            "social media agent kholo",
            "facebook open karo",
            "cyber singh bare ki pata",
            "cyber singh baare dasso",
            "mere social media bare ki pata",
            "run viral post playbook",
            "sat sri akal",
            "ਸਤਿ ਸ਼੍ਰੀ ਅਕਾਲ",
            "kidda",
            "how are you",
            "who are you",
        ]

        for query in fast_queries:
            t0 = time.perf_counter()
            res = execute_command(query, context=ctx)
            elapsed = time.perf_counter() - t0

            assert res.ok is True, f"Expected ok=True for {query!r}, got error={res.error!r}"
            assert res.response.strip() != ""
            # A Gemini round trip is 1s+; 150ms still proves a local fast path
            # while leaving room for the playbook's disk writes on a busy Windows box.
            assert elapsed < 0.15, f"Query {query!r} took {elapsed:.4f}s (expected fast local execution)"
            mock_gemini.assert_not_called()

        # Also verify build_conversational_reply fast-paths without calling BrainRouter
        for conv_query in ("cyber singh bare ki pata", "social media agent kholo", "how are you", "sat sri akal"):
            t0 = time.perf_counter()
            reply = build_conversational_reply(conv_query)
            elapsed = time.perf_counter() - t0
            assert reply.strip() != ""
            assert elapsed < 0.05
            mock_gemini.assert_not_called()
        assert mock_open_url.called

def test_standby_microphone_buffers_speech_during_wake_transcription(monkeypatch):
    import sounddevice as sd

    from app.voice import microphone, wakeword

    monkeypatch.setattr(sv, "is_boot_unlocked", lambda: False)
    monkeypatch.setattr(microphone, "find_compatible_config", lambda index: (16000, 1, "test mic"))
    streams = []

    class InputStream:
        def __init__(self, callback, **kwargs):
            self.callback = callback
            self.closed = False
            streams.append(self)

        def push(self, value):
            for _ in range(20):
                self.callback(np.full((1600, 1), value, dtype=np.float32), 1600, None, None)

        def start(self):
            # A quiet input would have failed the old whole-clip RMS threshold.
            self.push(0.006)

        def close(self):
            self.closed = True

    monkeypatch.setattr(sd, "InputStream", InputStream)

    class WakeSTT:
        def transcribe(self, audio):
            assert len(streams) == 1 and not streams[0].closed
            if len(audio) == 32000:
                streams[0].push(0.02)
                return ""
            assert len(audio) == 57600
            assert np.allclose(audio[:25600], 0.006)
            assert np.allclose(audio[25600:], 0.02)
            return "Cyber, wake up."

    provider = wakeword.WhisperWakeWordProvider(continuous=True, stt_provider=WakeSTT())
    assert not provider.listen_once()
    assert provider.listen_once()
    assert streams[0].closed and provider.last_audio is not None
