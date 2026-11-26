"""The user's next-GTA-VI-Short workflow, using the existing clipper tools."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import Lock, Thread
from uuid import uuid4

import numpy as np

from app.video.gta6_clipper import (
    _clean_text,
    _font_arg,
    _is_twitch_hls,
    _notify,
    _record_twitch_live,
    _run,
    _ytdlp_cmd,
    get_stream_url,
    load_config,
    output_dir,
)

_RECORD_SECONDS = 180
_SHORT_SECONDS = 25
_running = Lock()


def _ffmpeg(*args, timeout: int) -> bytes:
    executable = shutil.which("ffmpeg")
    if not executable:
        raise RuntimeError("FFmpeg unavailable")
    result = _run([executable, "-nostdin", "-hide_banner", "-loglevel", "error",
                   *map(str, args)], timeout=timeout)
    if result.returncode:
        raise RuntimeError("FFmpeg could not finish the requested video step")
    return result.stdout


def make_contact_sheet(recording: Path, destination: Path) -> None:
    _ffmpeg("-i", recording, "-vf", "fps=1/10,scale=360:-2,tile=4x5",
            "-frames:v", 1, "-update", 1, destination, timeout=90)


def choose_window(recording: Path) -> int | None:
    """Rank candidates by visible motion, rejecting dark and still windows."""
    raw = _ffmpeg("-i", recording, "-an", "-vf", "fps=2,scale=96:54,format=gray",
                  "-pix_fmt", "gray", "-f", "rawvideo", "-", timeout=100)
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 54, 96)[:, 4:-4, 14:-14]
    length = _SHORT_SECONDS * 2
    if len(frames) < length:
        return None
    visible = frames.mean(axis=(1, 2)) > 23
    values = frames.astype(np.int16)
    motion = np.abs(np.diff(values, axis=0, prepend=values[:1])).mean(axis=(1, 2))
    eligible = np.convolve(visible, np.ones(length), mode="valid") >= length - 3
    score = np.convolve(np.minimum(motion, 30), np.ones(length), mode="valid") / length
    score[~eligible] = -1
    start = int(np.argmax(score))
    return start // 2 if score[start] >= 2.0 else None


def record_stream(url: str, recording: Path) -> None:
    if _is_twitch_hls(url):
        seconds = _record_twitch_live(url, _RECORD_SECONDS, recording, max_wait=_RECORD_SECONDS + 120)
        if seconds < _SHORT_SECONDS:
            raise RuntimeError("Too little gameplay after filtering Twitch filler")
        return
    _ffmpeg("-rw_timeout", 25_000_000, "-i", url, "-t", _RECORD_SECONDS,
            "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy", "-f", "mpegts", recording,
            timeout=_RECORD_SECONDS + 120)


def _draw_text(text: str, *, y: int, size: int, border: int) -> str:
    return (
        f"drawtext={_font_arg()}:text='{_clean_text(text)}':fontsize={size}:fontcolor=yellow:"
        f"borderw={border}:bordercolor=black:shadowcolor=black@0.7:shadowx=2:shadowy=2:"
        f"x=(w-text_w)/2:y={y}"
    )


def render_short(recording: Path, start: float, title_lines: tuple[str, str], directory: Path,
                 thumbnail_text: str) -> tuple[Path, Path]:
    short = directory / "GTA6 SHORT.mp4"
    thumb = directory / "GTA6 THUMBNAIL.jpg"
    lines = (
        _draw_text(title_lines[0], y=1150, size=52, border=4),
        _draw_text(title_lines[1], y=1240, size=52, border=4),
    )
    video = ",".join(("scale=1920:1080", "fps=30", "crop=608:1080:656:0",
                      "scale=1080:1920", "setsar=1", *lines, "format=yuv420p"))
    _ffmpeg("-ss", f"{start:.2f}", "-i", recording, "-t", _SHORT_SECONDS, "-map", "0:v:0",
            "-map", "0:a:0?", "-vf", video, "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
            "-c:v", "libx264", "-preset", "medium", "-crf", 20, "-c:a", "aac",
            "-b:a", "192k", "-movflags", "+faststart", short, timeout=270)
    caption = _draw_text(thumbnail_text, y=545, size=68, border=7)
    thumb_filter = (
        "[0:v]split[base][focus];"
        "[base]scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,"
        "boxblur=22:2,eq=brightness=-0.16[bg];"
        "[focus]scale=-2:720[portrait];"
        f"[bg][portrait]overlay=(W-w)/2:0,{caption}"
    )
    _ffmpeg("-ss", 10, "-i", short, "-filter_complex", thumb_filter, "-frames:v", 1,
            "-q:v", 2, "-update", 1, thumb, timeout=90)
    return short, thumb


def write_upload_draft(directory: Path, profile: dict, title: str, description: str, start: float,
                       *, reviewed: bool) -> Path:
    draft = directory / "YouTube and Content Rewards.txt"
    review_status = "Moment reviewed" if reviewed else "Review the chosen moment in the contact sheet before posting"
    content = (
        f"TITLE\n{title}\n\nDESCRIPTION\n{description}\n\n"
        f"Source: {profile['url']}\nClip window in local capture: {start:.1f}–{start + _SHORT_SECONDS:.1f}s\n"
        f"Review: {review_status}.\n\n"
        f"CAMPAIGN TO CHECK AFTER UPLOAD\n{profile['brief']}\n"
        "Confirm that this is the approved creator's GTA VI marathon while the campaign is open. "
        "Check music, creator framing, campaign captions and any paid disclosure in the brief.\n"
        "After your public upload, submit its URL yourself within the campaign's stated window "
        "(30 minutes for the listed Reach campaigns).\n"
        "Public views are separate from reviewed campaign views and payouts.\n"
    )
    draft.write_text(content, encoding="utf-8")
    (directory / "campaign.json").write_text(json.dumps({
        "source": profile["url"], "creator": profile["name"], "campaign_brief": profile["brief"],
        "capture_start_seconds": start, "duration_seconds": _SHORT_SECONDS, "reviewed": reviewed,
        "public_youtube_url": None, "campaign_status": "awaiting_manual_upload",
        "approved_views": None, "confirmed_payout": None,
    }, indent=2) + "\n", encoding="utf-8")
    return draft


def _work() -> None:
    try:
        parent = output_dir() / "Campaign Shorts"
        parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".nyra-gta6-", dir=parent) as scratch:
            temp = Path(scratch)
            for profile in load_config()["campaign_sources"]:
                media = get_stream_url(profile["url"])
                if not media:
                    continue
                work = temp / profile["slug"]
                work.mkdir()
                recording = work / "LIVE RECORDING.ts"
                try:
                    record_stream(media, recording)
                    start = choose_window(recording)
                    if start is None:
                        continue
                    make_contact_sheet(recording, work / "Contact sheet.jpg")
                    name = profile["name"]
                    render_short(recording, start, (f"{name} IN GTA 6", "LIVE MARATHON"), work, f"{name} IN GTA 6")
                    title = f"{name} in GTA 6 Live #Shorts #GTA6 {profile['hashtag']}"
                    description = (f"A moment from {name}'s GTA VI marathon.\n\n"
                                   f"#GTA6 {profile['hashtag']} #Shorts #GrandTheftAuto6 #Twitch")
                    write_upload_draft(work, profile, title, description, start, reviewed=False)
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                    continue
                date = datetime.now().strftime("%Y-%m-%d %H%M")
                final = parent / f"{name} GTA 6 {date} {uuid4().hex[:6]}"
                work.rename(final)
                _notify(f"{name} ਦੀ 25 ਸਕਿੰਟ ਦੀ Short draft ਤਿਆਰ ਹੈ। Campaign Shorts ਫੋਲਡਰ ਵਿੱਚ ਵੀਡੀਓ, thumbnail ਅਤੇ upload ਜਾਣਕਾਰੀ ਪਈ ਹੈ ਜੀ।")
                return
        _notify("ਇਸ ਵਾਰ campaign ਵਾਲੇ ਲਾਈਵ ਸਰੋਤਾਂ ਤੋਂ ਢੁੱਕਵੀਂ ਕਲਿੱਪ ਨਹੀਂ ਮਿਲੀ ਜੀ।")
    finally:
        _running.release()


def start_next_video() -> str:
    if not _ytdlp_cmd() or not shutil.which("ffmpeg"):
        return "Short ਬਣਾਉਣ ਲਈ yt-dlp ਤੇ FFmpeg ਚਾਹੀਦੇ ਹਨ ਜੀ।"
    if not _running.acquire(blocking=False):
        return "GTA 6 Short ਪਹਿਲਾਂ ਹੀ ਬਣ ਰਹੀ ਹੈ ਜੀ।"
    try:
        Thread(target=_work, name="gta6-next-video", daemon=True).start()
    except BaseException:
        _running.release()
        raise
    return "ਮੈਂ campaign ਵਾਲੇ Twitch ਸਰੋਤ ਚੈੱਕ ਕਰ ਰਹੀ ਆਂ। ਕਲਿੱਪ ਮਿਲੀ ਤਾਂ Short ਤੇ thumbnail ਤਿਆਰ ਕਰਾਂਗੀ ਜੀ।"
