"""
Unit and integration tests verifying single-instance execution and deduplication:
1. WakeWordService singleton guards (no double background services).
2. PlaybackController serialization and duplicate speech suppression.
3. Dashboard browser auto-launch strictly fires once per process run.
4. Holographic HUD HTML/CSS layout has zero duplicate or overlapping cores, headers, or drawers.
"""
from __future__ import annotations

import re
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.core.config import settings
from app.core.playback_controller import PlaybackController, get_playback_controller, reset_playback_controller
from app.voice.wake_service import WakeWordService


# ---------------------------------------------------------------------------
# 1. WakeWordService Singleton Tests
# ---------------------------------------------------------------------------

class FakeWakeProvider:
    def __init__(self):
        self.listen_count = 0

    def listen_once(self):
        self.listen_count += 1
        return False, ""


def test_wake_word_service_instance_idempotent_start():
    provider = FakeWakeProvider()
    service = WakeWordService(provider_factory=lambda: provider)
    try:
        service.start()
        first_thread = service._thread
        assert service.is_running() is True
        assert first_thread is not None and first_thread.is_alive()

        # Duplicate start on same instance must not spawn another thread
        service.start()
        assert service._thread is first_thread
    finally:
        service.stop()
        assert service.is_running() is False


def test_wake_word_service_process_wide_singleton_guard():
    p1 = FakeWakeProvider()
    p2 = FakeWakeProvider()
    s1 = WakeWordService(provider_factory=lambda: p1)
    s2 = WakeWordService(provider_factory=lambda: p2)

    try:
        s1.start()
        assert s1.is_running() is True

        # Second instance attempted while s1 is active must not start
        s2.start()
        assert s2.is_running() is False
        assert s2._thread is None
    finally:
        s1.stop()
        s2.stop()


# ---------------------------------------------------------------------------
# 2. PlaybackController Speech Singleton & Deduplication Tests
# ---------------------------------------------------------------------------

class MockTTS:
    def __init__(self):
        self.spoken = []
        self.voice = "hi-IN-SwaraNeural"

    def synthesize_to_file(self, text, path):
        self.spoken.append(text)
        with open(path, "wb") as f:
            f.write(b"RIFF\x24\x00\x00\x00WAVEfmt ")
        return 0.05

    def speak(self, text):
        self.spoken.append(text)


def test_playback_controller_suppresses_duplicate_speech_within_window():
    reset_playback_controller()
    mock_tts = MockTTS()
    controller = PlaybackController(tts_provider=mock_tts)

    with patch.object(controller, "_play_single_file", return_value=True):
        # First utterance
        res1 = controller.speak_text("ਮੈਂ ਤਿਆਰ ਹਾਂ", tts_provider=mock_tts)
        assert res1 is True
        assert len(mock_tts.spoken) == 1

        # Identical utterance immediately after must be suppressed as duplicate
        res2 = controller.speak_text("ਮੈਂ ਤਿਆਰ ਹਾਂ", tts_provider=mock_tts)
        assert res2 is True
        # Spoken list length remains 1 (duplicate was dropped)
        assert len(mock_tts.spoken) == 1


def test_playback_controller_concurrent_speech_serialization():
    reset_playback_controller()
    mock_tts = MockTTS()
    controller = PlaybackController(tts_provider=mock_tts)

    executed = []
    active_concurrent = [0]
    max_concurrent = [0]
    lock = threading.Lock()

    def fake_play(path):
        with lock:
            active_concurrent[0] += 1
            if active_concurrent[0] > max_concurrent[0]:
                max_concurrent[0] = active_concurrent[0]
        time.sleep(0.08)
        with lock:
            active_concurrent[0] -= 1
        executed.append(path)
        return True

    with patch.object(controller, "_play_single_file", side_effect=fake_play):
        t1 = threading.Thread(target=controller.speak_text, args=("First command completed",), kwargs={"tts_provider": mock_tts})
        t2 = threading.Thread(target=controller.speak_text, args=("Second command completed",), kwargs={"tts_provider": mock_tts})

        t1.start()
        t2.start()
        t1.join(timeout=3.0)
        t2.join(timeout=3.0)

    # Max concurrent audio playback must never exceed 1
    assert max_concurrent[0] == 1


# ---------------------------------------------------------------------------
# 3. Main Browser Launch Single-Fire Tests
# ---------------------------------------------------------------------------

def test_open_dashboard_browser_once_fires_only_once():
    from main import open_dashboard_browser_once, reset_browser_launch_guard

    reset_browser_launch_guard()
    url = "http://127.0.0.1:8756"

    with patch("webbrowser.open") as mock_wb:
        # First call: opens browser
        opened1 = open_dashboard_browser_once(url)
        assert opened1 is True
        assert mock_wb.call_count == 1

        # Second call: suppressed by singleton guard
        opened2 = open_dashboard_browser_once(url)
        assert opened2 is False
        assert mock_wb.call_count == 1

        # Third call: still suppressed
        opened3 = open_dashboard_browser_once(url)
        assert opened3 is False
        assert mock_wb.call_count == 1

    reset_browser_launch_guard()


# ---------------------------------------------------------------------------
# 4. Holographic HUD Layout Single-Element Integrity Tests
# ---------------------------------------------------------------------------

def test_hud_html_has_no_duplicate_elements_or_overlapping_cores():
    hud_path = Path(__file__).resolve().parent.parent / "app" / "dashboard" / "static" / "nyra.html"
    assert hud_path.is_file(), "nyra.html must exist in static dir"
    content = hud_path.read_text(encoding="utf-8")

    # 1. Exactly ONE reactor core orb container
    assert content.count('id="reactorOrb"') == 1
    assert content.count('class="reactor-art-bg"') == 1

    # 2. Backdrop must NOT duplicate the nyra_ai_core.png background image
    # (only the central reactorOrb should display the reactor artwork)
    backdrop_after = re.search(r"\.hud-backdrop::after\s*\{([^}]+)\}", content)
    assert backdrop_after is not None, "hud-backdrop::after rule must exist"
    assert "nyra_ai_core" not in backdrop_after.group(1), (
        "Backdrop ::after must NOT contain duplicate nyra_ai_core background image"
    )

    # 3. Exactly ONE brand-header
    assert content.count('class="brand-header"') == 1

    # 4. Exactly ONE interactive command drawer
    assert content.count('id="chatDrawer"') == 1

    # 5. Zero duplicate element IDs
    ids = re.findall(r'id="([^"]+)"', content)
    duplicate_ids = [item for item in set(ids) if ids.count(item) > 1]
    assert duplicate_ids == [], f"Found duplicate IDs in nyra.html: {duplicate_ids}"
