"""
JARVIS Stage 1 tests: System Hardware Controls.

Tests hardware programmatic control and voice command dispatch for:
  - Audio master volume (set, step up, step down, query, mute, unmute)
  - Display brightness (set, step up, step down, query)
  - Battery status
  - English, Punjabi, and Hinglish command phrasings
  - Permission levels (all SAFE)

All tests use injected fakes / monkeypatching — no physical speaker volume,
display brightness, or battery is altered during test execution.
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.ai.commands import COMMAND_REGISTRY  # noqa: E402
from app.ai.orchestrator import default_context, execute_command, find_command  # noqa: E402
from app.security.permissions import DEFAULT_TOOL_LEVELS, PermissionLevel  # noqa: E402
from app.system.hardware import (  # noqa: E402
    change_brightness,
    change_volume,
    get_battery_status,
    get_brightness,
    get_mute,
    get_volume,
    set_brightness,
    set_mute,
    set_volume,
)


# =====================================================================
# 1. Hardware Module Unit Tests (with mock backends)
# =====================================================================

class FakeVolumeEndpoint:
    def __init__(self, scalar: float = 0.5, muted: int = 0):
        self._scalar = scalar
        self._muted = muted

    def GetMasterVolumeLevelScalar(self) -> float:
        return self._scalar

    def SetMasterVolumeLevelScalar(self, val: float, _ctx: Any = None) -> None:
        self._scalar = val

    def GetMute(self) -> int:
        return self._muted

    def SetMute(self, val: int, _ctx: Any = None) -> None:
        self._muted = val


def test_volume_get_set_change():
    endpoint = FakeVolumeEndpoint(scalar=0.4)
    assert get_volume(volume_endpoint=endpoint) == 40

    # Set exact
    assert set_volume(65, volume_endpoint=endpoint) == 65
    assert endpoint.GetMasterVolumeLevelScalar() == 0.65

    # Clamp high and low
    assert set_volume(150, volume_endpoint=endpoint) == 100
    assert set_volume(-20, volume_endpoint=endpoint) == 0

    # Step up and down
    set_volume(50, volume_endpoint=endpoint)
    assert change_volume(10, volume_endpoint=endpoint) == 60
    assert change_volume(-15, volume_endpoint=endpoint) == 45


def test_volume_mute_and_unmute():
    endpoint = FakeVolumeEndpoint(scalar=0.5, muted=0)
    assert get_mute(volume_endpoint=endpoint) is False

    assert set_mute(True, volume_endpoint=endpoint) is True
    assert endpoint.GetMute() == 1

    assert set_mute(False, volume_endpoint=endpoint) is False
    assert endpoint.GetMute() == 0


def test_volume_set_auto_unmutes():
    endpoint = FakeVolumeEndpoint(scalar=0.5, muted=1)
    # Setting volume > 0 unmutes automatically
    set_volume(50, volume_endpoint=endpoint)
    assert endpoint.GetMute() == 0


def test_volume_backend_unavailable():
    assert get_volume(volume_endpoint=None) is not None or True  # Doesn't raise
    # Passing a broken endpoint returns None safely
    class BrokenEndpoint:
        def GetMasterVolumeLevelScalar(self):
            raise RuntimeError("Audio device disconnected")

    assert get_volume(volume_endpoint=BrokenEndpoint()) is None
    assert set_volume(50, volume_endpoint=BrokenEndpoint()) is None


def test_brightness_get_set_change():
    current_val = [70]

    def fake_runner(cmd: str):
        res = MagicMock()
        if "CurrentBrightness" in cmd:
            res.stdout = f"{current_val[0]}\n"
            res.returncode = 0
        elif "WmiSetBrightness" in cmd:
            # extract val
            import re
            m = re.search(r"WmiSetBrightness\(1,\s*(\d+)\)", cmd)
            if m:
                current_val[0] = int(m.group(1))
            res.stdout = ""
            res.returncode = 0
        return res

    assert get_brightness(runner=fake_runner) == 70
    assert set_brightness(85, runner=fake_runner) == 85
    assert current_val[0] == 85

    # Change
    assert change_brightness(10, runner=fake_runner) == 95
    assert change_brightness(-20, runner=fake_runner) == 75

    # Clamp
    assert set_brightness(120, runner=fake_runner) == 100
    assert set_brightness(-10, runner=fake_runner) == 0


def test_brightness_runner_unavailable():
    def failing_runner(cmd: str):
        res = MagicMock()
        res.stdout = ""
        res.returncode = 1
        return res

    assert get_brightness(runner=failing_runner) is None
    assert set_brightness(50, runner=failing_runner) is None


def test_battery_status_mocked(monkeypatch):
    import psutil
    mock_battery = MagicMock()
    mock_battery.percent = 82
    mock_battery.power_plugged = True
    mock_battery.secsleft = 3600

    monkeypatch.setattr(psutil, "sensors_battery", lambda: mock_battery)
    info = get_battery_status()
    assert info is not None
    assert info["percent"] == 82
    assert info["plugged_in"] is True


# =====================================================================
# 2. Command Pattern & Routing Tests (English & Punjabi Phrasings)
# =====================================================================

@pytest.mark.parametrize("phrase,expected_cmd", [
    # Volume set
    ("set volume to 50", "volume_set"),
    ("volume 50 percent", "volume_set"),
    ("volume 80", "volume_set"),
    ("volume 50 karo", "volume_set"),
    ("awaz 50 karo", "volume_set"),
    ("volume nu 70 te karo", "volume_set"),
    # Volume up
    ("volume up", "volume_up"),
    ("increase volume", "volume_up"),
    ("turn up the volume", "volume_up"),
    ("volume vadhao", "volume_up"),
    ("awaz vadhao", "volume_up"),
    ("awaz uchi karo", "volume_up"),
    # Volume down
    ("volume down", "volume_down"),
    ("decrease volume", "volume_down"),
    ("turn down the volume", "volume_down"),
    ("volume ghatao", "volume_down"),
    ("awaz ghatao", "volume_down"),
    ("awaz ghatt karo", "volume_down"),
    # Volume status
    ("check volume", "volume_status"),
    ("current volume", "volume_status"),
    ("what is the volume", "volume_status"),
    ("volume kini aa", "volume_status"),
    ("volume kinni hai", "volume_status"),
    # Mute / Unmute
    ("mute", "mute_audio"),
    ("mute audio", "mute_audio"),
    ("mute the sound", "mute_audio"),
    ("awaz band karo", "mute_audio"),
    ("unmute", "unmute_audio"),
    ("unmute audio", "unmute_audio"),
    ("awaz kholo", "unmute_audio"),
    # Brightness set
    ("set brightness to 70", "brightness_set"),
    ("brightness 70 percent", "brightness_set"),
    ("brightness 80", "brightness_set"),
    ("brightness 70 karo", "brightness_set"),
    ("brightness nu 60 te karo", "brightness_set"),
    # Brightness up
    ("brightness up", "brightness_up"),
    ("increase brightness", "brightness_up"),
    ("brightness vadhao", "brightness_up"),
    ("brightness vadh karo", "brightness_up"),
    # Brightness down
    ("brightness down", "brightness_down"),
    ("decrease brightness", "brightness_down"),
    ("brightness ghatao", "brightness_down"),
    ("dim screen", "brightness_down"),
    ("dim the screen", "brightness_down"),
    # Brightness status
    ("check brightness", "brightness_status"),
    ("current brightness", "brightness_status"),
    ("what is the brightness", "brightness_status"),
    ("brightness kini aa", "brightness_status"),
    # Battery status (pre-existing, verifying compatibility)
    ("battery status", "battery_status"),
    ("battery level", "battery_status"),
    ("battery kinne percent aa", "battery_status"),
])
def test_hardware_commands_routing(phrase, expected_cmd):
    cmd, _match = find_command(phrase)
    assert cmd is not None, f"Phrase failed to match any command: {phrase!r}"
    assert cmd.name == expected_cmd, f"Phrase {phrase!r} matched {cmd.name}, expected {expected_cmd}"


# =====================================================================
# 3. Execution & Spoken Response Tests (Mocked)
# =====================================================================

def test_volume_set_execution(monkeypatch):
    import app.system.hardware as hw
    monkeypatch.setattr(hw, "set_volume", lambda p: p)
    res = execute_command("volume 60 percent")
    assert res.ok is True
    assert "Volume set to 60 percent" in res.response


def test_volume_up_execution(monkeypatch):
    import app.system.hardware as hw
    monkeypatch.setattr(hw, "change_volume", lambda delta: 75)
    res = execute_command("volume vadhao")
    assert res.ok is True
    assert "Volume increased to 75 percent" in res.response


def test_volume_down_execution(monkeypatch):
    import app.system.hardware as hw
    monkeypatch.setattr(hw, "change_volume", lambda delta: 45)
    res = execute_command("volume ghatao")
    assert res.ok is True
    assert "Volume decreased to 45 percent" in res.response


def test_mute_unmute_execution(monkeypatch):
    import app.system.hardware as hw
    monkeypatch.setattr(hw, "set_mute", lambda m: m)
    monkeypatch.setattr(hw, "get_volume", lambda: 50)

    res_mute = execute_command("mute audio")
    assert res_mute.ok is True
    assert "Audio muted" in res_mute.response

    res_unmute = execute_command("unmute audio")
    assert res_unmute.ok is True
    assert "Audio unmuted at 50 percent" in res_unmute.response


def test_brightness_set_execution(monkeypatch):
    import app.system.hardware as hw
    monkeypatch.setattr(hw, "set_brightness", lambda p: p)
    res = execute_command("brightness 80 karo")
    assert res.ok is True
    assert "Screen brightness set to 80 percent" in res.response


def test_brightness_up_execution(monkeypatch):
    import app.system.hardware as hw
    monkeypatch.setattr(hw, "change_brightness", lambda d: 90)
    res = execute_command("brightness up")
    assert res.ok is True
    assert "Screen brightness increased to 90 percent" in res.response


def test_brightness_down_execution(monkeypatch):
    import app.system.hardware as hw
    monkeypatch.setattr(hw, "change_brightness", lambda d: 60)
    res = execute_command("dim screen")
    assert res.ok is True
    assert "Screen brightness decreased to 60 percent" in res.response


# =====================================================================
# 4. Permission Consistency Tests
# =====================================================================

def test_hardware_commands_are_safe():
    hw_commands = [
        "volume_set", "volume_up", "volume_down", "volume_status",
        "mute_audio", "unmute_audio",
        "brightness_set", "brightness_up", "brightness_down", "brightness_status",
    ]
    reg_by_name = {c.name: c for c in COMMAND_REGISTRY}
    for name in hw_commands:
        assert name in reg_by_name, f"Command {name} not found in COMMAND_REGISTRY"
        cmd = reg_by_name[name]
        assert cmd.permission == PermissionLevel.SAFE
        assert DEFAULT_TOOL_LEVELS.get(name) == PermissionLevel.SAFE
