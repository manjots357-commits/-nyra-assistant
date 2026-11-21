"""
Screen recorder for GTA 6 clipping: records the whole desktop to an MP4
with ffmpeg (gdigrab) until stopped. One recording at a time.

Files go to ~/OneDrive/Desktop/GTA 6 (override with NYRA_RECORD_DIR).
Stopping sends "q" to ffmpeg so the MP4 is finalized properly.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from app.core.logging_setup import get_logger

logger = get_logger("video.screen_recorder")

MAX_SECONDS = 3 * 60 * 60  # safety cap: 3 hours

_LOCK = threading.Lock()
_proc: Optional[subprocess.Popen] = None
_path: Optional[Path] = None
_started: float = 0.0


def record_dir() -> Path:
    d = Path(os.environ.get("NYRA_RECORD_DIR") or Path.home() / "OneDrive" / "Desktop" / "GTA 6")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _ffmpeg() -> Optional[str]:
    return shutil.which("ffmpeg")


def _primary_monitor_args() -> list[str]:
    """gdigrab region for the main monitor only (whole desktop if unknown)."""
    if os.environ.get("NYRA_RECORD_ALL_SCREENS", "").strip() in ("1", "true", "yes"):
        return []
    try:
        import mss
        with mss.mss() as sct:
            m = sct.monitors[1]
        w, h = m["width"] // 2 * 2, m["height"] // 2 * 2
        return ["-offset_x", str(m["left"]), "-offset_y", str(m["top"]), "-video_size", f"{w}x{h}"]
    except Exception:
        return []


def is_recording() -> bool:
    return _proc is not None and _proc.poll() is None


def start_recording(prefix: str = "gta6") -> tuple[bool, str]:
    """Start recording. Returns (started, path_or_reason)."""
    global _proc, _path, _started
    with _LOCK:
        if is_recording():
            return False, f"already:{_path}"
        exe = _ffmpeg()
        if not exe:
            return False, "no_ffmpeg"
        path = record_dir() / f"{prefix}_{datetime.now():%Y%m%d_%H%M%S}.mp4"
        cmd = [
            exe, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "gdigrab", "-framerate", "30", "-draw_mouse", "0",
            *_primary_monitor_args(), "-i", "desktop",
            "-t", str(MAX_SECONDS),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-pix_fmt", "yuv420p", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
            str(path),
        ]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            _proc = subprocess.Popen(
                cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, creationflags=flags,
            )
        except Exception as exc:
            logger.error("Screen recording failed to start: %s", exc)
            _proc = None
            return False, f"error:{exc}"
        time.sleep(0.8)
        if _proc.poll() is not None:
            err = (_proc.stderr.read() or b"").decode("utf-8", "ignore").strip()[-200:]
            _proc = None
            logger.error("ffmpeg exited at start: %s", err)
            return False, f"error:{err}"
        _path, _started = path, time.monotonic()
        logger.info("Screen recording started: %s", path)
        return True, str(path)


def stop_recording() -> tuple[bool, str, float]:
    """Stop recording. Returns (stopped, path, seconds)."""
    global _proc, _path
    with _LOCK:
        if not is_recording():
            _proc = None
            return False, "", 0.0
        proc, path = _proc, _path
        seconds = time.monotonic() - _started
        try:
            proc.stdin.write(b"q")
            proc.stdin.flush()
            proc.stdin.close()
            proc.wait(timeout=15)
        except Exception:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()
        _proc, _path = None, None
        logger.info("Screen recording saved: %s (%.0fs)", path, seconds)
        return True, str(path), seconds
