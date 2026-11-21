"""
Twitch stream recorder for GTA 6 clipping (video + audio).

yt-dlp resolves the live stream URL, ffmpeg copies it to an MP4 for a
fixed length (default 180s) in the background. Files go to the same
GTA 6 folder as screen recordings. Spec: docs/NYRA_GTA6_MODULE.md.

yt-dlp is installed in the system Python, not the venv, so it is found
via the yt-dlp executable on PATH or `py -m yt_dlp`.
"""
from __future__ import annotations

import shutil
import subprocess
import threading
from datetime import datetime
from typing import Optional

from app.core.logging_setup import get_logger
from app.video.screen_recorder import record_dir

logger = get_logger("video.stream_recorder")

STREAMERS = {
    "lacy": "lacy",
    "sypherpk": "sypherpk",
    "sypher": "sypherpk",
    "luckylatvian": "luckylatvian",
    "lucky latvian": "luckylatvian",
    "latvian": "luckylatvian",
    "bichouu": "bichouu",
    "bichou": "bichouu",
    "ਲੇਸੀ": "lacy",
    "ਲੈਸੀ": "lacy",
    "ਸਾਈਫਰ": "sypherpk",
    "ਲਾਤਵੀਅਨ": "luckylatvian",
    "ਬਿਸ਼ੂ": "bichouu",
    "ਬੀਚੂ": "bichouu",
}
DEFAULT_SECONDS = 180

_LOCK = threading.Lock()
_active: dict[str, subprocess.Popen] = {}
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def resolve_streamer(text: str) -> Optional[str]:
    t = (text or "").lower()
    for key in sorted(STREAMERS, key=len, reverse=True):
        if key in t:
            return STREAMERS[key]
    return None


def _ytdlp_cmd() -> Optional[list[str]]:
    exe = shutil.which("yt-dlp")
    if exe:
        return [exe]
    py = shutil.which("py")
    if py:
        return [py, "-m", "yt_dlp"]
    return None


def get_stream_url(channel: str, timeout: float = 25.0) -> Optional[str]:
    base = _ytdlp_cmd()
    if not base:
        return None
    try:
        out = subprocess.run(
            base + ["--no-warnings", "-g", "-f", "best", f"https://www.twitch.tv/{channel}"],
            capture_output=True, text=True, timeout=timeout, creationflags=_NOWIN,
        )
    except Exception as exc:
        logger.warning("yt-dlp failed for %s: %s", channel, exc)
        return None
    lines = [l for l in (out.stdout or "").splitlines() if l.startswith("http")]
    return lines[0] if lines else None


def is_recording(channel: str) -> bool:
    p = _active.get(channel)
    return p is not None and p.poll() is None


def start_stream_recording(channel: str, seconds: int = DEFAULT_SECONDS) -> tuple[bool, str]:
    """Returns (started, path_or_reason). Reasons: already, no_tools, offline, error."""
    with _LOCK:
        if is_recording(channel):
            return False, "already"
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg or not _ytdlp_cmd():
            return False, "no_tools"
        url = get_stream_url(channel)
        if not url:
            return False, "offline"
        path = record_dir() / f"{channel.upper()} LIVE REC {datetime.now():%Y%m%d_%H%M%S}.mp4"
        cmd = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", url,
            "-t", str(int(seconds)), "-c", "copy", "-bsf:a", "aac_adtstoasc", str(path),
        ]
        try:
            _active[channel] = subprocess.Popen(
                cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=_NOWIN,
            )
        except Exception as exc:
            logger.error("Stream recording failed to start: %s", exc)
            return False, "error"
        logger.info("Stream recording started: %s (%ss)", path, seconds)
        return True, str(path)


def stop_all_stream_recordings() -> int:
    """Stop running stream recordings early (file is kept). Returns how many."""
    stopped = 0
    with _LOCK:
        for ch, p in list(_active.items()):
            if p.poll() is None:
                try:
                    p.stdin.write(b"q")
                    p.stdin.flush()
                    p.wait(timeout=10)
                except Exception:
                    p.terminate()
                stopped += 1
            _active.pop(ch, None)
    return stopped
