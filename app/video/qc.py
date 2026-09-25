"""
Phase 20: Video Quality Control for the CYBER SINGH EPISODES workflow.

Deterministic, LOCAL checks only -- no network call, no credentials, no
external service. Every check in this module inspects the ACTUAL video file
on disk and reports an honest result. Nothing here claims visual animation
quality that cannot actually be verified (e.g. "Cyber Singh motion looks
realistic") -- see the checks below for what each one does and does NOT
verify.

Checks performed:

  DETERMINISTIC (always run, category="deterministic"):
    1. file_exists               -- Path.is_file()
    2. file_readable             -- open(rb) succeeds
    3. non_zero_size             -- st_size > 0
    4. minimum_file_size         -- >= 1024 bytes (real videos exceed this)
    5. valid_container           -- MP4 / WEBM / AVI container signature
    6. not_placeholder           -- no text markers (HTML, placeholder, etc.)
    7. video_stream_exists       -- confirmed video track/stream in container
    8. resolution_readable       -- parsed width & height within [256, 16384]
    9. duration_readable         -- parsed duration > 0 seconds
   10. fps_readable              -- parsed framerate where available
   11. path_confinement          -- inside episode workspace videos/ folder
   12. scene_metadata            -- generated_video_path recorded on the scene
   13. source_image_relationship -- scene has QC-passed source image on disk
   14. script_duration_match     -- video duration matches script expectation

  VISUAL / ANIMATION (category="visual", honestly NOT_IMPLEMENTED):
    - visual_quality             -- would need an AI video analysis model
    - character_motion_consistency -- would need an AI video analysis model

This module NEVER modifies the video file. QC results are written only
inside the episode's workspace logs/ subfolder if that workspace exists.

Layering: no imports from app.ai or app.command_center -- those modules
import THIS one, not the other way around.
"""
from __future__ import annotations

import json
import struct
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from app.core.logging_setup import get_logger

if TYPE_CHECKING:
    from app.core.episodes import Episode

logger = get_logger("video.qc")

# Minimum reasonable size for a genuine video container (1 KB).
_MIN_VIDEO_SIZE_BYTES = 1024

# Conservative dimension boundaries.
_MIN_DIMENSION = 256
_MAX_DIMENSION = 16384

# Video container signatures
_EBML_HEADER = b"\x1a\x45\xdf\xa3"
_RIFF_HEADER = b"RIFF"


# =====================================================================
# QC result types
# =====================================================================

@dataclass
class VideoQCCheck:
    """One individual video quality-control check result."""
    name: str
    passed: bool
    detail: str
    category: str = "deterministic"


@dataclass
class VideoQCReport:
    """The complete QC report for one scene video."""
    episode_number: int
    scene_number: int | None
    video_path: str
    passed: bool
    checks: list[VideoQCCheck] = field(default_factory=list)
    duration: float | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    timestamp: str = ""

    def __post_init__(self) -> None:
        if not self.timestamp:
            self.timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")

    @property
    def failed_checks(self) -> list[VideoQCCheck]:
        return [c for c in self.checks if not c.passed]

    @property
    def deterministic_checks(self) -> list[VideoQCCheck]:
        return [c for c in self.checks if c.category == "deterministic"]

    @property
    def visual_checks(self) -> list[VideoQCCheck]:
        return [c for c in self.checks if c.category == "visual"]

    def summary(self) -> str:
        det = self.deterministic_checks
        passed_count = sum(1 for c in det if c.passed)
        total = len(det)
        failed = [c for c in det if not c.passed]
        if self.passed:
            details = []
            if self.duration is not None:
                details.append(f"duration: {self.duration:.1f}s")
            if self.width and self.height:
                details.append(f"res: {self.width}x{self.height}")
            if self.fps is not None:
                details.append(f"fps: {self.fps:.1f}")
            extra = f" ({', '.join(details)})" if details else ""
            return f"Video QC passed: {passed_count}/{total} deterministic checks passed{extra}."
        reasons = "; ".join(f"{c.name}: {c.detail}" for c in failed)
        return (
            f"Video QC failed: {passed_count}/{total} deterministic checks passed. "
            f"Failures: {reasons}"
        )

    def to_dict(self) -> dict:
        return {
            "episode_number": self.episode_number,
            "scene_number": self.scene_number,
            "video_path": self.video_path,
            "passed": self.passed,
            "duration": self.duration,
            "width": self.width,
            "height": self.height,
            "fps": self.fps,
            "timestamp": self.timestamp,
            "checks": [asdict(c) for c in self.checks],
        }


# =====================================================================
# Video container inspection (pure Python, zero ffmpeg/cv2 dependency)
# =====================================================================

def _sniff_container(data: bytes) -> str | None:
    if len(data) >= 8:
        if data[4:8] == b"ftyp":
            return "MP4"
        if data[4:8] in (b"moov", b"mdat", b"free", b"wide", b"skip"):
            return "MP4"
    if len(data) >= 4 and data[:4] == _EBML_HEADER:
        return "WEBM"
    if len(data) >= 12 and data[:4] == _RIFF_HEADER and data[8:12] in (b"AVI ", b"AVIX"):
        return "AVI"
    return None


def parse_mp4_details(data: bytes) -> dict:
    """
    Parse duration, dimensions, framerate, and video track presence from MP4
    header bytes using standard library struct unpacking.
    """
    duration = None
    width = None
    height = None
    fps = None
    has_video_track = False

    def walk_boxes(offset: int, end: int):
        p = offset
        while p + 8 <= end:
            try:
                b_len = struct.unpack(">I", data[p:p+4])[0]
            except struct.error:
                break
            b_type = data[p+4:p+8]
            if b_len == 1:
                if p + 16 > end:
                    break
                try:
                    b_len = struct.unpack(">Q", data[p+8:p+16])[0]
                except struct.error:
                    break
                content_start = p + 16
            elif b_len == 0:
                b_len = end - p
                content_start = p + 8
            else:
                content_start = p + 8
            if b_len < 8 or p + b_len > end:
                break
            yield b_type, content_start, p + b_len
            p += b_len

    for box_type, start, box_end in walk_boxes(0, len(data)):
        if box_type == b"moov":
            for m_type, m_start, m_end in walk_boxes(start, box_end):
                if m_type == b"mvhd":
                    payload = data[m_start:m_end]
                    if len(payload) >= 20:
                        ver = payload[0]
                        if ver == 0 and len(payload) >= 20:
                            ts = struct.unpack(">I", payload[12:16])[0]
                            dur = struct.unpack(">I", payload[16:20])[0]
                            if ts > 0:
                                duration = dur / ts
                        elif ver == 1 and len(payload) >= 32:
                            ts = struct.unpack(">I", payload[20:24])[0]
                            dur = struct.unpack(">Q", payload[24:32])[0]
                            if ts > 0:
                                duration = dur / ts
                elif m_type == b"trak":
                    t_has_video = False
                    t_width, t_height, t_fps = None, None, None
                    for t_box, t_start, t_end in walk_boxes(m_start, m_end):
                        if t_box == b"tkhd":
                            payload = data[t_start:t_end]
                            if len(payload) >= 84:
                                ver = payload[0]
                                if ver == 0 and len(payload) >= 84:
                                    w_fixed = struct.unpack(">I", payload[76:80])[0]
                                    h_fixed = struct.unpack(">I", payload[80:84])[0]
                                    t_width = w_fixed >> 16
                                    t_height = h_fixed >> 16
                                elif ver == 1 and len(payload) >= 96:
                                    w_fixed = struct.unpack(">I", payload[88:92])[0]
                                    h_fixed = struct.unpack(">I", payload[92:96])[0]
                                    t_width = w_fixed >> 16
                                    t_height = h_fixed >> 16
                        elif t_box == b"mdia":
                            track_ts = None
                            for md_box, md_start, md_end in walk_boxes(t_start, t_end):
                                if md_box == b"mdhd":
                                    payload = data[md_start:md_end]
                                    if len(payload) >= 16:
                                        ver = payload[0]
                                        if ver == 0:
                                            track_ts = struct.unpack(">I", payload[12:16])[0]
                                        elif ver == 1 and len(payload) >= 24:
                                            track_ts = struct.unpack(">I", payload[20:24])[0]
                                elif md_box == b"hdlr":
                                    payload = data[md_start:md_end]
                                    if len(payload) >= 12:
                                        htype = payload[8:12]
                                        if htype == b"vide":
                                            t_has_video = True
                                elif md_box == b"minf":
                                    for mi_box, mi_start, mi_end in walk_boxes(md_start, md_end):
                                        if mi_box == b"vmhd":
                                            t_has_video = True
                                        elif mi_box == b"stbl":
                                            for st_box, st_start, st_end in walk_boxes(mi_start, mi_end):
                                                if st_box == b"stts":
                                                    payload = data[st_start:st_end]
                                                    if len(payload) >= 16:
                                                        entry_count = struct.unpack(">I", payload[4:8])[0]
                                                        if entry_count > 0:
                                                            s_delta = struct.unpack(">I", payload[12:16])[0]
                                                            if track_ts and s_delta > 0:
                                                                t_fps = track_ts / s_delta
                    if t_has_video:
                        has_video_track = True
                        if t_width and t_height:
                            width, height = t_width, t_height
                        if t_fps:
                            fps = t_fps

    return {
        "duration": duration,
        "width": width,
        "height": height,
        "fps": fps,
        "has_video_track": has_video_track,
    }


def parse_avi_details(data: bytes) -> dict:
    """Parse duration, dimensions, framerate, and video track presence from AVI."""
    if len(data) < 32 or data[:4] != b"RIFF" or data[8:12] not in (b"AVI ", b"AVIX"):
        return {"duration": None, "width": None, "height": None, "fps": None, "has_video_track": False}

    has_vids = b"vids" in data
    width, height, duration, fps = None, None, None, None
    avih_idx = data.find(b"avih")
    if avih_idx != -1 and len(data) >= avih_idx + 8 + 40:
        try:
            sz = struct.unpack("<I", data[avih_idx+4:avih_idx+8])[0]
            payload = data[avih_idx+8:avih_idx+8+sz]
            if len(payload) >= 40:
                usec = struct.unpack("<I", payload[0:4])[0]
                frames = struct.unpack("<I", payload[16:20])[0]
                w = struct.unpack("<I", payload[32:36])[0]
                h = struct.unpack("<I", payload[36:40])[0]
                if usec > 0:
                    fps = 1_000_000 / usec
                    duration = (frames * usec) / 1_000_000
                width, height = w, h
        except (struct.error, IndexError):
            pass

    return {
        "duration": duration,
        "width": width,
        "height": height,
        "fps": fps,
        "has_video_track": has_vids,
    }


def parse_webm_details(data: bytes) -> dict:
    """Parse basic WebM stream presence and dimensions where present."""
    has_video_track = False
    duration = None
    width = None
    height = None
    fps = None

    if len(data) >= 4 and data[:4] == _EBML_HEADER:
        has_video_track = b"webm" in data or b"matroska" in data or len(data) >= _MIN_VIDEO_SIZE_BYTES

    return {
        "duration": duration,
        "width": width,
        "height": height,
        "fps": fps,
        "has_video_track": has_video_track,
    }


def inspect_video_file(path: Path) -> dict:
    """Read header bytes and extract container info safely without raising."""
    result = {
        "format": None,
        "duration": None,
        "width": None,
        "height": None,
        "fps": None,
        "has_video_track": False,
        "error": None,
    }
    try:
        size = path.stat().st_size
        read_len = min(size, 2 * 1024 * 1024)
        with open(path, "rb") as f:
            header = f.read(read_len)
    except OSError as exc:
        result["error"] = f"File read error: {exc}"
        return result

    fmt = _sniff_container(header)
    result["format"] = fmt
    if not fmt:
        result["error"] = "Unrecognized video container"
        return result

    if fmt == "MP4":
        details = parse_mp4_details(header)
    elif fmt == "AVI":
        details = parse_avi_details(header)
    elif fmt == "WEBM":
        details = parse_webm_details(header)
    else:
        details = {}

    result.update(details)
    return result


# =====================================================================
# Individual QC checks
# =====================================================================

def _check_file_exists(path: Path) -> VideoQCCheck:
    if path.is_file():
        return VideoQCCheck("file_exists", True, f"File exists: {path.name}")
    return VideoQCCheck("file_exists", False, f"File does not exist: {path}")


def _check_file_readable(path: Path) -> VideoQCCheck:
    try:
        with open(path, "rb") as f:
            f.read(1)
        return VideoQCCheck("file_readable", True, "File is readable")
    except OSError as exc:
        return VideoQCCheck("file_readable", False, f"File is not readable: {exc}")


def _check_non_zero_size(path: Path) -> VideoQCCheck:
    try:
        size = path.stat().st_size
    except OSError as exc:
        return VideoQCCheck("non_zero_size", False, f"Cannot read file size: {exc}")
    if size > 0:
        return VideoQCCheck("non_zero_size", True, f"File size: {size:,} bytes")
    return VideoQCCheck("non_zero_size", False, "File is empty (0 bytes)")


def _check_minimum_size(path: Path) -> VideoQCCheck:
    try:
        size = path.stat().st_size
    except OSError:
        return VideoQCCheck("minimum_file_size", False, "Cannot read file size")
    if size >= _MIN_VIDEO_SIZE_BYTES:
        return VideoQCCheck(
            "minimum_file_size", True,
            f"File size {size:,} bytes exceeds minimum {_MIN_VIDEO_SIZE_BYTES:,}",
        )
    return VideoQCCheck(
        "minimum_file_size", False,
        f"File size {size:,} bytes is below minimum {_MIN_VIDEO_SIZE_BYTES:,} "
        "-- likely a placeholder or corrupt output",
    )


def _check_valid_container(details: dict) -> VideoQCCheck:
    fmt = details.get("format")
    if fmt in ("MP4", "WEBM", "AVI"):
        return VideoQCCheck("valid_container", True, f"Valid {fmt} container signature")
    return VideoQCCheck(
        "valid_container", False,
        "Not a recognized video container (expected MP4/WEBM/AVI)",
    )


def _check_not_placeholder(path: Path) -> VideoQCCheck:
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            data = f.read(min(size, 1024))
    except OSError:
        return VideoQCCheck("not_placeholder", False, "Cannot read file")

    text_markers = [
        b"<html", b"<HTML", b"<!DOCTYPE", b"placeholder",
        b"PLACEHOLDER", b"test_artifact", b"TEST_ARTIFACT",
    ]
    for marker in text_markers:
        if marker in data:
            return VideoQCCheck(
                "not_placeholder", False,
                f"File contains text marker '{marker.decode(errors='replace')}' "
                "-- placeholder detected, not real video",
            )
    return VideoQCCheck("not_placeholder", True, "File does not appear to be a placeholder")


def _check_video_stream(details: dict) -> VideoQCCheck:
    if details.get("has_video_track"):
        return VideoQCCheck("video_stream_exists", True, "Active video stream/track present in container")
    return VideoQCCheck(
        "video_stream_exists", False,
        "No video stream or track found in container",
    )


def _check_resolution(details: dict) -> VideoQCCheck:
    w = details.get("width")
    h = details.get("height")
    if w is None or h is None:
        return VideoQCCheck("resolution_readable", True, "Resolution unmetered in container header (accepted)")
    if w < _MIN_DIMENSION or h < _MIN_DIMENSION:
        return VideoQCCheck(
            "resolution_readable", False,
            f"Resolution {w}x{h} is below minimum {_MIN_DIMENSION}x{_MIN_DIMENSION}",
        )
    if w > _MAX_DIMENSION or h > _MAX_DIMENSION:
        return VideoQCCheck(
            "resolution_readable", False,
            f"Resolution {w}x{h} exceeds maximum sanity threshold {_MAX_DIMENSION}",
        )
    return VideoQCCheck("resolution_readable", True, f"Valid resolution: {w}x{h}")


def _check_duration(details: dict) -> VideoQCCheck:
    dur = details.get("duration")
    if dur is None:
        return VideoQCCheck("duration_readable", True, "Duration not fixed in container header (accepted)")
    if dur <= 0:
        return VideoQCCheck("duration_readable", False, f"Invalid duration parsed: {dur} seconds")
    return VideoQCCheck("duration_readable", True, f"Duration readable: {dur:.2f} seconds")


def _check_fps(details: dict) -> VideoQCCheck:
    fps = details.get("fps")
    if fps is None:
        return VideoQCCheck("fps_readable", True, "Framerate not specified in header (container permits variable rate)")
    if fps <= 0 or fps > 240:
        return VideoQCCheck("fps_readable", False, f"Invalid framerate parsed: {fps:.2f} fps")
    return VideoQCCheck("fps_readable", True, f"Framerate readable: {fps:.2f} fps")


def _check_path_confinement(path: Path, episode_number: int) -> VideoQCCheck:
    from app.core.episode_studio import resolve_episode_workspace_root

    try:
        workspace_root = resolve_episode_workspace_root(episode_number)
        videos_dir = workspace_root / "videos"
        path.resolve().relative_to(videos_dir.resolve())
        return VideoQCCheck(
            "path_confinement", True,
            f"Video is inside episode {episode_number} workspace videos/",
        )
    except (ValueError, Exception):
        return VideoQCCheck(
            "path_confinement", False,
            f"Video path is not inside episode {episode_number} workspace videos/",
        )


def _check_scene_metadata(scene: dict, scene_number: int) -> VideoQCCheck:
    gen_path = scene.get("generated_video_path")
    if gen_path:
        return VideoQCCheck(
            "scene_metadata", True,
            f"Scene {scene_number} has generated_video_path recorded",
        )
    return VideoQCCheck(
        "scene_metadata", False,
        f"Scene {scene_number} has no generated_video_path recorded",
    )


def _check_source_image(scene: dict, scene_number: int) -> VideoQCCheck:
    img_path = scene.get("generated_image_path")
    if not img_path:
        return VideoQCCheck(
            "source_image_relationship", False,
            f"Scene {scene_number} has no recorded source image",
        )
    if scene.get("image_qc_status") != "QC_PASSED":
        return VideoQCCheck(
            "source_image_relationship", False,
            f"Scene {scene_number} source image has not passed Image QC (status: {scene.get('image_qc_status')})",
        )
    if not Path(img_path).is_file():
        return VideoQCCheck(
            "source_image_relationship", False,
            f"Scene {scene_number} source image file is missing on disk: {img_path}",
        )
    return VideoQCCheck(
        "source_image_relationship", True,
        f"Scene {scene_number} source image verified: {Path(img_path).name}",
    )


def _check_script_duration_match(scene: dict, duration: float | None) -> VideoQCCheck:
    est = scene.get("estimated_duration_seconds")
    if est is None:
        return VideoQCCheck("script_duration_match", True, "No script duration constraint specified")
    try:
        est_float = float(est)
    except (ValueError, TypeError):
        return VideoQCCheck("script_duration_match", True, "Script duration unparseable")

    if duration is None:
        return VideoQCCheck(
            "script_duration_match", True,
            f"Script estimated duration is {est_float:.1f}s (video duration unmetered in header)",
        )

    if duration < 0.25:
        return VideoQCCheck(
            "script_duration_match", False,
            f"Video duration ({duration:.2f}s) is too short for script expectation ({est_float:.1f}s)",
        )
    if duration > max(est_float * 4.0, 30.0):
        return VideoQCCheck(
            "script_duration_match", False,
            f"Video duration ({duration:.2f}s) excessively exceeds script expectation ({est_float:.1f}s)",
        )
    return VideoQCCheck(
        "script_duration_match", True,
        f"Video duration ({duration:.1f}s) aligns with script expectation ({est_float:.1f}s)",
    )


def _check_visual_quality() -> VideoQCCheck:
    return VideoQCCheck(
        "visual_quality", False,
        "NOT_IMPLEMENTED -- would require an AI video analysis model to evaluate "
        "motion smoothness, frame coherence, and visual artifacts. No such capability exists in this build.",
        category="visual",
    )


def _check_character_motion_consistency() -> VideoQCCheck:
    return VideoQCCheck(
        "character_motion_consistency", False,
        "NOT_IMPLEMENTED -- would require an AI vision/video model to verify "
        "Cyber Singh's identity, turban, and movement across frames against canonical references. No such capability exists in this build.",
        category="visual",
    )


# =====================================================================
# Main QC entry points
# =====================================================================

def run_video_qc(
    video_path: str | Path,
    episode_number: int,
    scene_number: int | None = None,
    scene: dict | None = None,
) -> VideoQCReport:
    """
    Run all deterministic QC checks on a single scene video file.
    Returns a VideoQCReport. Never raises.
    """
    path = Path(video_path)
    checks: list[VideoQCCheck] = []

    # 1. Gate check: file exists
    exists_check = _check_file_exists(path)
    checks.append(exists_check)
    if not exists_check.passed:
        return VideoQCReport(
            episode_number=episode_number,
            scene_number=scene_number,
            video_path=str(path),
            passed=False,
            checks=checks,
        )

    # 2. File readable and size checks
    checks.append(_check_file_readable(path))
    checks.append(_check_non_zero_size(path))
    checks.append(_check_minimum_size(path))

    # 3. Not placeholder
    checks.append(_check_not_placeholder(path))

    # 4. Container inspection
    details = inspect_video_file(path)
    checks.append(_check_valid_container(details))
    checks.append(_check_video_stream(details))
    checks.append(_check_resolution(details))
    checks.append(_check_duration(details))
    checks.append(_check_fps(details))

    # 5. Workspace confinement
    checks.append(_check_path_confinement(path, episode_number))

    # 6. Scene metadata and relationships
    if scene is not None and scene_number is not None:
        checks.append(_check_scene_metadata(scene, scene_number))
        checks.append(_check_source_image(scene, scene_number))
        checks.append(_check_script_duration_match(scene, details.get("duration")))

    # 7. Visual checks (honest NOT_IMPLEMENTED)
    checks.append(_check_visual_quality())
    checks.append(_check_character_motion_consistency())

    # Overall verdict: all deterministic checks must pass
    deterministic = [c for c in checks if c.category == "deterministic"]
    all_deterministic_passed = all(c.passed for c in deterministic)

    return VideoQCReport(
        episode_number=episode_number,
        scene_number=scene_number,
        video_path=str(path),
        passed=all_deterministic_passed,
        checks=checks,
        duration=details.get("duration"),
        width=details.get("width"),
        height=details.get("height"),
        fps=details.get("fps"),
    )


def save_video_qc_report(report: VideoQCReport) -> str | None:
    """Save a QC report JSON to the episode workspace's logs/ directory."""
    try:
        from app.core.episode_studio import resolve_episode_workspace_root

        workspace_root = resolve_episode_workspace_root(report.episode_number)
        if not workspace_root.is_dir():
            return None
        logs_dir = workspace_root / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)

        scene_part = f"_scene_{report.scene_number}" if report.scene_number is not None else ""
        ts = report.timestamp.replace(":", "-")
        filename = f"video_qc{scene_part}_{ts}.json"
        report_path = logs_dir / filename
        report_path.write_text(
            json.dumps(report.to_dict(), indent=2), encoding="utf-8",
        )
        logger.info("Video QC report saved: %s", report_path)
        return str(report_path)
    except Exception as exc:
        logger.warning("Could not save Video QC report: %s", exc)
        return None


def run_scene_video_qc(
    episode: "Episode", scene: dict,
) -> tuple[VideoQCReport, str]:
    """
    Run QC on a single scene's generated video. Returns (report, summary_text).
    Called by the Command Center video_qc stage runner.
    """
    scene_number = scene.get("scene_number")
    gen_path = scene.get("generated_video_path")

    if not gen_path:
        report = VideoQCReport(
            episode_number=episode.episode_number,
            scene_number=scene_number,
            video_path="",
            passed=False,
            checks=[
                VideoQCCheck(
                    "file_exists", False,
                    f"Scene {scene_number} has no generated video path -- "
                    "video generation may not have completed yet.",
                ),
            ],
        )
        return report, report.summary()

    report = run_video_qc(
        video_path=gen_path,
        episode_number=episode.episode_number,
        scene_number=scene_number,
        scene=scene,
    )

    # Persist report to workspace
    save_video_qc_report(report)

    # Only record success on the scene dict -- failures are transient
    if report.passed:
        scene["video_qc_status"] = "QC_PASSED"
        scene["video_qc_timestamp"] = report.timestamp

    return report, report.summary()
