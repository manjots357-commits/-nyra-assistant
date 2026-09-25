"""
Hardware control layer for CYBER AI.

Provides safe, allowlisted programmatic control over local hardware settings:
  - Audio master volume (query, set, step up/down, mute, unmute)
  - Display brightness (query, set, step up/down via Windows WMI)
  - Battery and power status (percentage, charging state via psutil)

All actions are SAFE (local convenience adjustments). No external services or
unallowlisted shell executions are used. Functions allow injecting mock
backends for deterministic unit testing.
"""
from __future__ import annotations

import subprocess
from typing import Any, Callable

from app.core.logging_setup import get_logger

logger = get_logger("system.hardware")


# ---------------------------------------------------------------------------
# Audio Volume Control (via pycaw / Windows CoreAudio)
# ---------------------------------------------------------------------------

def _get_default_volume_endpoint():
    """Retrieve the master endpoint volume object via pycaw."""
    try:
        from pycaw.pycaw import AudioUtilities
        devices = AudioUtilities.GetSpeakers()
        if hasattr(devices, "EndpointVolume"):
            return devices.EndpointVolume
        # Backward compatibility for older pycaw versions if encountered
        from comtypes import CLSCTX_ALL
        from ctypes import cast, POINTER
        from pycaw.pycaw import IAudioEndpointVolume
        interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        return cast(interface, POINTER(IAudioEndpointVolume))
    except Exception as exc:
        logger.warning("Could not access audio endpoint volume: %s", exc)
        return None


def get_volume(volume_endpoint: Any = None) -> int | None:
    """Return current master volume as an integer percentage (0-100), or None on error."""
    ep = volume_endpoint if volume_endpoint is not None else _get_default_volume_endpoint()
    if ep is None:
        return None
    try:
        scalar = ep.GetMasterVolumeLevelScalar()
        return int(round(scalar * 100))
    except Exception as exc:
        logger.warning("Failed to get master volume: %s", exc)
        return None


def set_volume(percent: int, volume_endpoint: Any = None) -> int | None:
    """
    Set master volume to `percent` (clamped to 0-100).
    Automatically unmutes if volume is set > 0.
    Returns the new volume percentage, or None on error.
    """
    ep = volume_endpoint if volume_endpoint is not None else _get_default_volume_endpoint()
    if ep is None:
        return None
    clamped = max(0, min(100, int(percent)))
    scalar = clamped / 100.0
    try:
        ep.SetMasterVolumeLevelScalar(scalar, None)
        if clamped > 0 and hasattr(ep, "GetMute") and ep.GetMute():
            ep.SetMute(0, None)
        logger.info("Master volume set to %d%%", clamped)
        return clamped
    except Exception as exc:
        logger.warning("Failed to set master volume to %d%%: %s", clamped, exc)
        return None


def change_volume(delta: int, volume_endpoint: Any = None) -> int | None:
    """
    Adjust master volume by `delta` percentage points (e.g. +10 or -10).
    Returns the new volume percentage, or None on error.
    """
    current = get_volume(volume_endpoint=volume_endpoint)
    if current is None:
        return None
    target = max(0, min(100, current + int(delta)))
    return set_volume(target, volume_endpoint=volume_endpoint)


def get_mute(volume_endpoint: Any = None) -> bool | None:
    """Return True if audio is muted, False if unmuted, or None on error."""
    ep = volume_endpoint if volume_endpoint is not None else _get_default_volume_endpoint()
    if ep is None:
        return None
    try:
        return bool(ep.GetMute())
    except Exception as exc:
        logger.warning("Failed to get mute status: %s", exc)
        return None


def set_mute(mute: bool, volume_endpoint: Any = None) -> bool | None:
    """Set mute state (True to mute, False to unmute). Returns new mute state, or None on error."""
    ep = volume_endpoint if volume_endpoint is not None else _get_default_volume_endpoint()
    if ep is None:
        return None
    val = 1 if mute else 0
    try:
        ep.SetMute(val, None)
        logger.info("Audio mute set to %s", bool(val))
        return bool(val)
    except Exception as exc:
        logger.warning("Failed to set mute to %s: %s", bool(val), exc)
        return None


# ---------------------------------------------------------------------------
# Display Brightness Control (via Windows WMI)
# ---------------------------------------------------------------------------

def _run_wmi_brightness_command(command: str) -> subprocess.CompletedProcess[str]:
    """Execute a powershell WMI command safely with NoProfile."""
    return subprocess.run(
        ["powershell", "-NoProfile", "-Command", command],
        capture_output=True,
        text=True,
        check=False,
    )


def get_brightness(runner: Callable[[str], Any] | None = None) -> int | None:
    """
    Query current display brightness percentage (0-100) via WMI.
    Returns integer percentage, or None if unavailable (e.g. desktop monitor).
    """
    exec_fn = runner or _run_wmi_brightness_command
    cmd = "(Get-WmiObject -Namespace root/wmi -Class WmiMonitorBrightness).CurrentBrightness"
    try:
        res = exec_fn(cmd)
        if hasattr(res, "stdout"):
            out = res.stdout.strip()
        else:
            out = str(res).strip()
        if out.isdigit():
            val = int(out)
            return max(0, min(100, val))
        return None
    except Exception as exc:
        logger.warning("Failed to query display brightness: %s", exc)
        return None


def set_brightness(percent: int, runner: Callable[[str], Any] | None = None) -> int | None:
    """
    Set display brightness to `percent` (0-100) via WMI.
    Returns the new brightness percentage, or None if unavailable.
    """
    exec_fn = runner or _run_wmi_brightness_command
    clamped = max(0, min(100, int(percent)))
    cmd = f"(Get-WmiObject -Namespace root/wmi -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1, {clamped})"
    try:
        res = exec_fn(cmd)
        rc = getattr(res, "returncode", 0)
        if rc == 0:
            logger.info("Display brightness set to %d%%", clamped)
            return clamped
        logger.warning("Failed to set brightness to %d%% (returncode %s)", clamped, rc)
        return None
    except Exception as exc:
        logger.warning("Failed to set display brightness to %d%%: %s", clamped, exc)
        return None


def change_brightness(delta: int, runner: Callable[[str], Any] | None = None) -> int | None:
    """
    Adjust display brightness by `delta` percentage points (e.g. +10 or -10).
    Returns the new brightness percentage, or None on error.
    """
    current = get_brightness(runner=runner)
    if current is None:
        return None
    target = max(0, min(100, current + int(delta)))
    return set_brightness(target, runner=runner)


# ---------------------------------------------------------------------------
# Battery Status
# ---------------------------------------------------------------------------

def get_battery_status() -> dict[str, Any] | None:
    """
    Query battery status via psutil.
    Returns dict with 'percent', 'plugged_in', 'secsleft', or None if no battery.
    """
    try:
        import psutil
        b = psutil.sensors_battery()
        if b is None:
            return None
        return {
            "percent": int(round(b.percent)),
            "plugged_in": bool(b.power_plugged),
            "secsleft": b.secsleft,
        }
    except Exception as exc:
        logger.warning("Failed to query battery status: %s", exc)
        return None
