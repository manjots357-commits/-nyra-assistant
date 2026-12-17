"""Clear speech that STT turns into an empty transcript must never be a
silent, unlogged turn (live log 2026-12-16: Punjabi commands at rms
0.09-0.11 got no reply after Gemini STT fell back to weak local Whisper)."""
import numpy as np
import pytest

import app.voice.stt as stt_mod
import app.voice.wake_service as ws
from app.ai.conversation import ConversationSession, reset_conversation_session
from app.voice.state import voice_state


@pytest.fixture(autouse=True)
def _reset_state():
    reset_conversation_session()
    ws.FirstWakeGreeter.reset_process_state()
    voice_state.reset()
    yield
    reset_conversation_session()
    ws.FirstWakeGreeter.reset_process_state()
    voice_state.reset()


class _EmptySTT:
    def transcribe(self, audio, initial_prompt=None):
        return ""


class _TTS:
    def __init__(self):
        self.spoken = []

    def speak(self, text):
        self.spoken.append(text)


def _turn(rms: float, stay_awake: bool = False):
    audio = np.full(16000 * 2, rms, dtype="float32")
    session = ConversationSession()
    session.start()
    if stay_awake:
        session.stay_awake = True
    tts = _TTS()
    ws.run_conversation_turn(
        record_fn=lambda duration, device_index=None, on_progress=None: audio,
        stt_provider=_EmptySTT(),
        tts_provider=tts,
        session=session,
    )
    return tts


@pytest.mark.parametrize("stay_awake", [False, True])
def test_clear_speech_with_empty_transcript_asks_to_repeat(stay_awake, caplog):
    caplog.set_level("INFO")
    tts = _turn(0.09, stay_awake=stay_awake)
    assert tts.spoken == [ws.NOT_HEARD_REPLY]
    assert "Voice turn dropped: empty transcript from clear speech" in caplog.text


def test_quiet_noise_with_empty_transcript_stays_silent():
    tts = _turn(0.005, stay_awake=True)
    assert tts.spoken == []


def test_gemini_stt_recovers_quickly_and_waits_longer():
    assert stt_mod.GEMINI_STT_COOLDOWN_SECONDS <= 30
    assert stt_mod.GEMINI_STT_TIMEOUT_SECONDS >= 8
