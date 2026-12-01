"""
Unit tests for app.core.playback_controller.
"""

import os
import threading
import time
from unittest.mock import MagicMock, patch

import pytest
from app.core.playback_controller import (
    PlaybackController,
    get_playback_controller,
    reset_playback_controller,
)
from app.voice.state import VoiceState, voice_state
from app.voice.tts import TTSProvider


@pytest.fixture(autouse=True)
def clean_voice_state():
    reset_playback_controller()
    voice_state.reset()
    yield
    reset_playback_controller()
    voice_state.reset()


class MockTTSProvider(TTSProvider):
    def __init__(self, synth_delay: float = 0.01):
        self.synth_delay = synth_delay
        self.synthesized_chunks: list[str] = []

    def speak(self, text: str) -> None:
        pass

    def synthesize_to_file(self, text: str, out_path: str) -> float:
        self.synthesized_chunks.append(text)
        time.sleep(self.synth_delay)
        with open(out_path, "wb") as f:
            f.write(b"MOCK_MP3_AUDIO_DATA_FOR_TEST")
        return self.synth_delay


def test_empty_text_returns_true_immediately():
    controller = PlaybackController(tts_provider=MockTTSProvider())
    assert controller.speak_text("") is True
    assert controller.speak_text("   \n\t ") is True


def test_sequential_playback_with_mock_audio():
    mock_provider = MockTTSProvider(synth_delay=0.01)
    controller = PlaybackController(tts_provider=mock_provider)

    # Mock _play_single_file so real audio hardware is not touched
    played_files = []
    def fake_play(path):
        played_files.append(path)
        assert os.path.exists(path)
        return True

    controller._play_single_file = fake_play

    text = "First sentence here. Second sentence starts now. Third sentence is final."
    latencies = []
    def record_first_audio(latency):
        latencies.append(latency)

    completed = controller.speak_text(
        text,
        on_first_audio=record_first_audio,
        first_chunk_max_chars=30,
    )

    assert completed is True
    assert len(mock_provider.synthesized_chunks) == 3
    assert len(played_files) == 3
    assert len(latencies) == 1
    assert latencies[0] > 0.0

    # Verify temp files were cleaned up
    for p in played_files:
        assert not os.path.exists(p)


def test_interruption_stops_playback_immediately():
    mock_provider = MockTTSProvider(synth_delay=0.02)
    controller = PlaybackController(tts_provider=mock_provider)

    played_files = []
    def fake_play(path):
        played_files.append(path)
        # Interrupt when first chunk is playing
        if len(played_files) == 1:
            controller.interrupt()
        return True

    controller._play_single_file = fake_play

    text = "First sentence here. Second sentence starts now. Third sentence is final."
    completed = controller.speak_text(text, first_chunk_max_chars=30)

    # Must return False due to interruption
    assert completed is False
    # Should not have played all 3 chunks
    assert len(played_files) <= 2
    assert controller.is_interrupted() is True
    # Telemetry should register the interruption
    snapshot = voice_state.snapshot()
    assert snapshot["interrupted"] is True
    assert snapshot["interruption_count"] >= 1


def test_singleton_get_and_reset():
    c1 = get_playback_controller()
    c2 = get_playback_controller()
    assert c1 is c2
    reset_playback_controller()
    c3 = get_playback_controller()
    assert c3 is not c1
    reset_playback_controller()
