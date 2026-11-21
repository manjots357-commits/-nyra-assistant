"""
GTA 6 clipper: one voice/text command -> a finished YouTube Short + thumbnail.

    "NYRA lacy di 33 second di clip bana ke do"
      -> resolve streamer (fuzzy, survives Whisper typos like "lesi"/"quay")
      -> parse duration ("32 to 33 seconds" -> 33, default 33)
      -> background thread: yt-dlp stream URL -> ffmpeg buffer -> loudest
         window of `duration` seconds -> 1080x1920 Short (yellow hook bar on
         top, gameplay crop below, loudnorm) + 1280x720 thumbnail
      -> files in the GTA 6 folder, status note in the Command Console.

The command handler returns immediately; all slow work runs in a daemon
thread. Streamer/campaign data lives in gta6_config.json next to this file
and is read only here. Windows-native subprocess calls, no shell.
Manjot uploads and submits themselves: this module only makes files.
"""
from __future__ import annotations

import difflib
import json
import re
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from app.core.logging_setup import get_logger

logger = get_logger("video.gta6_clipper")

CONFIG_PATH = Path(__file__).with_name("gta6_config.json")
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_LOCK = threading.Lock()
_active: dict[str, "ClipJob"] = {}
_last_results: list[dict] = []

_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)


# ----------------------------------------------------------------- config

_config_cache: Optional[dict] = None


def load_config() -> dict:
    global _config_cache
    if _config_cache is None:
        _config_cache = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    return _config_cache


def output_dir() -> Path:
    from app.video.screen_recorder import record_dir  # honours NYRA_RECORD_DIR
    return record_dir()


# --------------------------------------------------------------- parsing

def resolve_target(text: str) -> tuple[Optional[str], Optional[str]]:
    """Return (streamer_key, url). A URL in the text wins; else fuzzy name match."""
    raw = text or ""
    m = _URL_RE.search(raw)
    if m:
        url = m.group(0).rstrip(".,!?)")
        tw = re.search(r"twitch\.tv/([A-Za-z0-9_]+)", url)
        if tw:
            key = tw.group(1).lower()
            if key in load_config()["streamers"]:
                return key, url
        return None, url

    t = raw.lower()
    streamers = load_config()["streamers"]
    # 1) exact alias hit (longest alias first, word-bounded for Latin)
    pairs = sorted(
        ((alias.lower(), key) for key, s in streamers.items() for alias in s["aliases"]),
        key=lambda p: len(p[0]), reverse=True,
    )
    for alias, key in pairs:
        if alias.isascii():
            if re.search(rf"(?<![a-z]){re.escape(alias)}(?![a-z])", t):
                return key, None
        elif alias in t:
            return key, None
    # 2) fuzzy: each Latin word against Latin aliases
    latin = [(a, k) for a, k in pairs if a.isascii() and " " not in a and len(a) >= 4]
    names = [a for a, _ in latin]
    for word in re.findall(r"[a-z]{4,}", t):
        close = difflib.get_close_matches(word, names, n=1, cutoff=0.8)
        if close:
            return dict(latin)[close[0]], None
    return None, None


_DIGITS = str.maketrans("੦੧੨੩੪੫੬੭੮੯०१२३४५६७८९", "01234567890123456789")
_NUM_WORDS = {
    # Punjabi (Gurmukhi)
    "ਇੱਕ": 1, "ਇਕ": 1, "ਦੋ": 2, "ਤਿੰਨ": 3, "ਪੰਜ": 5, "ਦਸ": 10, "ਪੰਦਰਾਂ": 15, "ਵੀਹ": 20,
    "ਪੱਚੀ": 25, "ਤੀਹ": 30, "ਇਕੱਤੀ": 31, "ਬੱਤੀ": 32, "ਤੇਤੀ": 33, "ਤੇਂਤੀ": 33, "ਚੌਂਤੀ": 34,
    "ਪੈਂਤੀ": 35, "ਚਾਲੀ": 40, "ਪੰਤਾਲੀ": 45, "ਪੰਜਾਹ": 50, "ਸੱਠ": 60, "ਨੱਬੇ": 90,
    # Hindi / Hinglish / Roman Punjabi
    "ek": 1, "do": 2, "teen": 3, "tin": 3, "panj": 5, "paanch": 5, "das": 10, "pandra": 15,
    "bees": 20, "vih": 20, "pachchi": 25, "tees": 30, "battis": 32, "batti": 32, "tetis": 33,
    "teti": 33, "chalis": 40, "chaali": 40, "pachas": 50, "panjah": 50, "saath": 60, "sath": 60,
    "एक": 1, "दो": 2, "तीन": 3, "तीस": 30, "बत्तीस": 32, "तैंतीस": 33, "चालीस": 40, "साठ": 60,
    # English
    "one": 1, "two": 2, "three": 3, "five": 5, "ten": 10, "fifteen": 15, "twenty": 20,
    "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
}
_NUM = r"\d+(?:\.\d+)?|" + "|".join(sorted(map(re.escape, _NUM_WORDS), key=len, reverse=True))
_SEC_UNIT = r"s\b|sec\w*|second\w*|sekand\w*|sakand\w*|ਸਕਿੰਟ\w*|ਸੈਕਿੰਡ\w*|ਸੈਕੰਡ\w*|सेकंड\w*|सेकेंड\w*"
_MIN_UNIT = r"min\w*|ਮਿੰਟ\w*|मिनट\w*"
_RANGE = r"\s*(?:-|to|ton|tak|se|or|ja|ya|ਤੋਂ|ਜਾਂ|ਯਾ|से|या)\s*"
_DUR_RE = re.compile(
    rf"(?<![\w.])({_NUM})(?:{_RANGE}({_NUM}))?\s*(?:ਦੀ\s+|di\s+|ki\s+|की\s+)?({_SEC_UNIT}|{_MIN_UNIT})",
    re.IGNORECASE,
)


def _num(token: Optional[str]) -> Optional[float]:
    if not token:
        return None
    try:
        return float(token)
    except ValueError:
        return float(_NUM_WORDS.get(token.lower(), _NUM_WORDS.get(token, 0))) or None


def parse_duration(text: str) -> int:
    """Seconds asked for ("32 to 33 seconds" -> 33, "2 minute" -> 120); default from config."""
    cfg = load_config()
    t = (text or "").translate(_DIGITS)
    m = _DUR_RE.search(t)
    if not m:
        return int(cfg["default_duration"])
    vals = [v for v in (_num(m.group(1)), _num(m.group(2))) if v]
    if not vals:
        return int(cfg["default_duration"])
    secs = max(vals)
    if re.match(_MIN_UNIT, m.group(3), re.IGNORECASE):
        secs *= 60
    return int(min(max(round(secs), cfg["min_duration"]), cfg["max_duration"]))


# ----------------------------------------------------------------- tools

def _ytdlp_cmd() -> Optional[list[str]]:
    from app.video.stream_recorder import _ytdlp_cmd as find
    return find()


def get_stream_url(page_url: str, timeout: float = 30.0) -> Optional[str]:
    base = _ytdlp_cmd()
    if not base:
        return None
    try:
        out = subprocess.run(
            base + ["--no-warnings", "-g", "-f", "best/b", page_url],
            capture_output=True, text=True, timeout=timeout, creationflags=_NOWIN,
        )
    except Exception as exc:
        logger.warning("yt-dlp failed for %s: %s", page_url, exc)
        return None
    lines = [l for l in (out.stdout or "").splitlines() if l.startswith("http")]
    return lines[0] if lines else None


def _is_twitch_hls(media: str) -> bool:
    return "ttvnw.net" in media and ".m3u8" in media


def _record_twitch_live(media: str, seconds: float, out_ts: Path, max_wait: float) -> float:
    """Poll a Twitch HLS playlist and keep only segments tagged `live`.

    Twitch stitches "Commercial break" ad segments into the playlist for
    logged-out viewers; their #EXTINF title is not `live`, so they are dropped.
    Returns the seconds of live video written to `out_ts`.
    """
    import urllib.request

    def get(url: str, t: float = 15) -> bytes:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=t) as r:
            return r.read()

    seen: set[int] = set()
    got = 0.0
    deadline = time.time() + max_wait
    with open(out_ts, "wb") as fh:
        while got < seconds and time.time() < deadline:
            try:
                lines = get(media).decode("utf-8", "ignore").splitlines()
            except Exception as exc:
                logger.debug("Twitch playlist fetch failed: %s", exc)
                time.sleep(2)
                continue
            seq = 0
            target = 2.0
            pending: Optional[tuple[float, str]] = None
            for line in lines:
                if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
                    seq = int(line.split(":", 1)[1])
                elif line.startswith("#EXT-X-TARGETDURATION:"):
                    target = float(line.split(":", 1)[1])
                elif line.startswith("#EXTINF:"):
                    dur, _, title = line[8:].partition(",")
                    pending = (float(dur or 0), title.strip())
                elif line and not line.startswith("#") and pending:
                    dur, title = pending
                    pending = None
                    n, seq = seq, seq + 1
                    if n in seen:
                        continue
                    seen.add(n)
                    if title != "live":
                        continue  # ad / filler segment
                    try:
                        fh.write(get(line))
                        got += dur
                    except Exception as exc:
                        logger.debug("Twitch segment fetch failed: %s", exc)
                    if got >= seconds:
                        break
            if got < seconds:
                time.sleep(max(1.0, target / 2))
    return got


def _run(cmd: list[str], timeout: float) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=_NOWIN)


def _clean_text(s: str) -> str:
    """drawtext-safe: no quotes/colons/emoji, uppercase."""
    return re.sub(r"[^A-Z0-9 !?.\-]", "", (s or "").upper()).strip()[:28]


def _font_arg() -> str:
    font = load_config()["font"].replace("\\", "/").replace(":", r"\:")
    return f"fontfile='{font}'"


def _loudest_start(buffer: Path, duration: int, total: float, skip: int = 0) -> tuple[float, bool]:
    """Start second of the loudest `duration` window at or after `skip`; (start, has_audio)."""
    import numpy as np
    ffmpeg = shutil.which("ffmpeg")
    try:
        res = _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(buffer),
                    "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], timeout=120)
        pcm = np.frombuffer(res.stdout, dtype=np.int16).astype(np.float32)
    except Exception as exc:
        logger.warning("Audio analysis failed: %s", exc)
        pcm = np.zeros(0, dtype=np.float32)
    skip = max(0, min(skip, int(total) - duration))
    fallback = max(float(skip), (total - duration) / 2)
    if pcm.size < 8000:
        return fallback, False
    secs = pcm.size // 8000
    rms = np.sqrt((pcm[: secs * 8000].reshape(secs, 8000) ** 2).mean(axis=1))
    rms = rms[skip:]
    if rms.size <= duration:
        return float(skip), True
    window = np.convolve(rms, np.ones(duration), mode="valid")
    return float(skip + int(window.argmax())), True


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    for i in range(2, 1000):
        p = path.with_name(f"{path.stem}_{i}{path.suffix}")
        if not p.exists():
            return p
    return path


# ------------------------------------------------------------------- job

@dataclass
class ClipJob:
    key: str                 # streamer key, or "url"
    duration: int
    streamer: Optional[str] = None
    url: Optional[str] = None
    status: str = "starting"
    short_path: str = ""
    thumb_path: str = ""
    error: str = ""
    started: float = field(default_factory=time.time)


def _notify(text: str) -> None:
    """Command Console note + activity log + spoken line."""
    try:
        from app.voice.conversation_state import conversation_state
        conversation_state.add_nyra_turn(text)
    except Exception:
        pass
    try:
        from app.core.database import log_activity
        log_activity("gta6_clipper", text[:200])
    except Exception:
        pass
    try:
        from app.voice.echo_guard import record_assistant_reply
        record_assistant_reply(text)
        from app.core.playback_controller import get_playback_controller
        get_playback_controller().speak_async(text)
    except Exception as exc:
        logger.debug("Clip notify speech skipped: %s", exc)


def _find_live(cfg: dict) -> tuple[Optional[str], Optional[str]]:
    for key, s in cfg["streamers"].items():
        url = get_stream_url(s["url"])
        if url:
            return key, url
    return None, None


def _work(job: ClipJob) -> None:
    cfg = load_config()
    ffmpeg = shutil.which("ffmpeg")
    tmp = Path(tempfile.mkdtemp(prefix="nyra_clip_"))
    try:
        # 1. stream URL
        if job.streamer:
            media = get_stream_url(cfg["streamers"][job.streamer]["url"])
        elif job.url:
            media = get_stream_url(job.url)
        else:
            job.streamer, media = _find_live(cfg)
        if not media:
            who = cfg["streamers"][job.streamer]["name"] if job.streamer else "koi streamer"
            raise RuntimeError(f"offline:{who}")
        name = cfg["streamers"][job.streamer]["name"] if job.streamer else "GTA6"
        job.status = "recording"

        # 2. buffer (live: takes real time)
        # Twitch shows a "Commercial break" pre-roll to logged-out clients when
        # the stream is opened; skip that part of the buffer.
        skip = int(cfg.get("preroll_skip_seconds", 30))
        buf_len = int(min(max(cfg["min_buffer_seconds"], skip + job.duration + 20),
                          cfg["max_buffer_seconds"] + skip))
        buffer = tmp / "buffer.mp4"
        if _is_twitch_hls(media):
            # Ad segments are filtered out at the playlist level, so no skip.
            skip = 0
            buf_len = int(min(max(cfg["min_buffer_seconds"], job.duration + 20),
                              cfg["max_buffer_seconds"]))
            raw = tmp / "buffer.ts"
            got = _record_twitch_live(media, buf_len, raw, max_wait=buf_len + 240)
            buf_len = int(got)
            src = str(raw)
        else:
            src = media
        res = _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", src,
                    "-t", str(buf_len), "-c", "copy", "-bsf:a", "aac_adtstoasc", str(buffer)],
                   timeout=buf_len + 120)
        if not buffer.exists() or buffer.stat().st_size < 100_000:
            raise RuntimeError("record:" + (res.stderr or b"").decode("utf-8", "ignore")[-200:])

        # 3. pick the loudest window
        job.status = "editing"
        start, has_audio = _loudest_start(buffer, job.duration, buf_len, skip)
        hook = cfg["hook"]
        l1 = _clean_text(hook["line1"].replace("{NAME}", name))
        l2 = _clean_text(hook["line2"])
        sub = _clean_text(hook["sub"])
        font = _font_arg()
        tag = f"{name.replace(' ', '_')}_CLIP_{job.duration}S"
        out_dir = output_dir()
        short = _unique(out_dir / f"{tag}_SHORT.mp4")
        thumb = _unique(out_dir / f"{tag}_THUMB.jpg")

        # 4. Short 1080x1920: 300px hook bar + 1620px gameplay
        d = job.duration
        fc = (
            f"[0:v]scale=1920:1080,setsar=1,fps=30,crop={cfg['gameplay_crop']},scale=1080:1620[g];"
            f"color=c=black:s=1080x300:r=30:d={d}[bg];"
            f"[bg]drawtext={font}:text='{l1}':fontcolor=yellow:fontsize=56:x=(w-text_w)/2:y=30,"
            f"drawtext={font}:text='{l2}':fontcolor=yellow:fontsize=56:x=(w-text_w)/2:y=100,"
            f"drawtext={font}:text='{sub}':fontcolor=white:fontsize=36:x=(w-text_w)/2:y=215[top];"
            f"[top][g]vstack=inputs=2,format=yuv420p[v]"
        )
        cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
               "-ss", f"{start:.2f}", "-t", str(d), "-i", str(buffer)]
        if has_audio:
            fc += ";[0:a]loudnorm=I=-14:TP=-1.5:LRA=11[a]"
        cmd += ["-filter_complex", fc, "-map", "[v]"]
        if has_audio:
            cmd += ["-map", "[a]", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
        cmd += ["-t", str(d), "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                "-movflags", "+faststart", str(short)]
        res = _run(cmd, timeout=600)
        if res.returncode != 0 or not short.exists():
            raise RuntimeError("short:" + (res.stderr or b"").decode("utf-8", "ignore")[-300:])

        # 5. thumbnail 1280x720 from the middle of the clip
        vf = (
            f"scale=1920:1080,crop={cfg['thumbnail_crop']},scale=1280:720,"
            f"eq=brightness=0.06:contrast=1.15,"
            f"drawtext={font}:text='{l1}':fontcolor=yellow:fontsize=84:borderw=8:bordercolor=black:"
            f"x=(w-text_w)/2:y=h-160"
        )
        res = _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                    "-ss", f"{start + d / 2:.2f}", "-i", str(buffer),
                    "-frames:v", "1", "-vf", vf, "-q:v", "2", str(thumb)], timeout=120)
        if res.returncode != 0:
            logger.warning("Thumbnail failed: %s", (res.stderr or b"")[-200:])

        job.short_path, job.thumb_path, job.status = str(short), str(thumb) if thumb.exists() else "", "done"
        logger.info("GTA 6 clip ready: %s (start=%.0fs)", short, start)
        _notify(f"ਮਨਜੋਤ ਜੀ, {name} ਦੀ {d} ਸਕਿੰਟ ਦੀ clip ਤਿਆਰ ਆ: {short.name}. GTA 6 ਫੋਲਡਰ ਵਿੱਚ ਪਈ ਆ।")
    except Exception as exc:
        job.status, job.error = "failed", str(exc)
        logger.error("GTA 6 clip failed: %s", exc)
        if str(exc).startswith("offline:"):
            _notify(f"ਮਾਫ਼ ਕਰਨਾ, {str(exc)[8:]} ਹਾਲੇ ਲਾਈਵ ਨਹੀਂ, clip ਨਹੀਂ ਬਣ ਸਕੀ।")
        else:
            _notify("ਮਾਫ਼ ਕਰਨਾ ਮਨਜੋਤ ਜੀ, clip ਬਣਾਉਂਦੇ ਹੋਏ ਗੜਬੜ ਹੋ ਗਈ। ਲੌਗ ਵਿੱਚ ਵੇਰਵਾ ਆ।")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        with _LOCK:
            _active.pop(job.key, None)
            _last_results.insert(0, job.__dict__.copy())
            del _last_results[10:]


def start_clip(text: str) -> tuple[bool, str, Optional[ClipJob]]:
    """Non-blocking. Returns (started, reason, job). Reasons: started, already, no_tools."""
    if not shutil.which("ffmpeg") or not _ytdlp_cmd():
        return False, "no_tools", None
    streamer, url = resolve_target(text)
    job = ClipJob(key=streamer or ("url" if url else "auto"), duration=parse_duration(text),
                  streamer=streamer, url=url)
    with _LOCK:
        if job.key in _active:
            return False, "already", _active[job.key]
        _active[job.key] = job
    threading.Thread(target=_work, args=(job,), daemon=True, name=f"gta6-clip-{job.key}").start()
    return True, "started", job


def recent_results() -> list[dict]:
    with _LOCK:
        return list(_last_results)
