"""
Phase 19: Video Generation for the CYBER SINGH EPISODES workflow.

Builds a provider-independent boundary for generating scene videos from
QC-verified scene images and motion/video prompts.

Design rules (same strict discipline as Phases 15-18):
  1. Never fakes video generation -- if no real video-generation provider is
     configured, reports PROVIDER_NOT_CONFIGURED honestly.
  2. Never creates a placeholder video and claims SUCCESS.
  3. Validates that the source image exists, is readable, and has passed
     Image QC (Phase 18: image_qc_status == 'QC_PASSED') before video
     generation can proceed.
  4. Generates scene-specific motion prompts combining Cyber Singh identity lore
     (app.image.references) and scene content (story analysis video_prompt,
     visual_direction, description, duration).
  5. Confines output strictly to the episode workspace's videos/ subfolder
     (<episodes_root>/episode-<N>/videos/scene_<M>.mp4).
  6. Verifies generated video output on disk: file exists, readable, non-zero size,
     valid container signature (MP4/WEBM/AVI), duration metadata where available,
     and not a placeholder.
  7. Does NOT modify .env or credentials.
  8. Does NOT modify the EpisodeState enum.
  9. Does NOT touch DaVinci Resolve or perform any publishing/deletion.
 10. Does NOT import app.ai or app.command_center -- those modules import THIS one.
"""
from __future__ import annotations

import struct
from pathlib import Path
from typing import TYPE_CHECKING

from app.core.config import settings
from app.core.logging_setup import get_logger
from app.core.providers import ProviderResult
from app.image.references import resolve_reference_assets

if TYPE_CHECKING:
    from app.core.episodes import Episode

logger = get_logger("video.tools")

# Minimum reasonable file size for a real generated video file (1 KB)
_MIN_VIDEO_SIZE_BYTES = 1024

# Video container signatures
_EBML_HEADER = b"\x1a\x45\xdf\xa3"  # WebM / MKV
_RIFF_HEADER = b"RIFF"              # AVI


def _sniff_video_format(header: bytes) -> str | None:
    """
    Identify container format from header bytes without external tools.
    Supports MP4 (ftyp box at byte 4 or other MP4 top-level boxes),
    WebM/MKV (EBML header), and AVI (RIFF + AVI).
    """
    if len(header) >= 8:
        # MP4 standard: 4-byte length + 'ftyp'
        if header[4:8] == b"ftyp":
            return "MP4"
        # Alternative top-level box at beginning
        if header[4:8] in (b"moov", b"mdat", b"free", b"wide", b"skip"):
            return "MP4"
    if len(header) >= 4 and header[:4] == _EBML_HEADER:
        return "WEBM"
    if len(header) >= 12 and header[:4] == _RIFF_HEADER and header[8:12] in (b"AVI ", b"AVIX"):
        return "AVI"
    return None


def parse_mp4_duration(data: bytes) -> float | None:
    """
    Extract duration in seconds from an MP4 file's moov -> mvhd box using pure
    standard-library struct unpacking (no ffmpeg / ffprobe / cv2 dependency).
    Returns duration in seconds or None if not found/unparseable.
    """
    if len(data) < 16:
        return None
    pos = 0
    while pos + 8 <= len(data):
        try:
            box_len = struct.unpack(">I", data[pos:pos+4])[0]
        except struct.error:
            break
        box_type = data[pos+4:pos+8]
        if box_len == 0 or box_len > len(data) - pos:
            break
        if box_type == b"moov":
            moov_pos = pos + 8
            moov_end = pos + box_len
            while moov_pos + 8 <= moov_end:
                try:
                    sub_len = struct.unpack(">I", data[moov_pos:moov_pos+4])[0]
                except struct.error:
                    break
                sub_type = data[moov_pos+4:moov_pos+8]
                if sub_len == 0 or sub_len > moov_end - moov_pos:
                    break
                if sub_type == b"mvhd":
                    payload = data[moov_pos+8:moov_pos+sub_len]
                    if len(payload) >= 20:
                        version = payload[0]
                        if version == 0:
                            timescale = struct.unpack(">I", payload[12:16])[0]
                            duration = struct.unpack(">I", payload[16:20])[0]
                            if timescale > 0:
                                return duration / timescale
                        elif version == 1 and len(payload) >= 32:
                            timescale = struct.unpack(">I", payload[20:24])[0]
                            duration = struct.unpack(">Q", payload[24:32])[0]
                            if timescale > 0:
                                return duration / timescale
                moov_pos += sub_len
        pos += box_len
    return None


def parse_video_metadata(video_path: Path | str) -> dict:
    """
    Inspect a video file on disk and return a metadata dictionary.
    Safe and deterministic; never raises.
    """
    path = Path(video_path)
    meta = {
        "path": str(path),
        "exists": False,
        "size_bytes": 0,
        "format": None,
        "duration_seconds": None,
        "is_valid": False,
        "error": None,
    }
    if not path.is_file():
        meta["error"] = "File does not exist"
        return meta

    meta["exists"] = True
    try:
        size = path.stat().st_size
        meta["size_bytes"] = size
        if size == 0:
            meta["error"] = "File is empty (0 bytes)"
            return meta

        with open(path, "rb") as f:
            header = f.read(min(size, 65536))

        fmt = _sniff_video_format(header)
        meta["format"] = fmt
        if not fmt:
            meta["error"] = "Not a recognized video container format (expected MP4/WEBM/AVI)"
            return meta

        if fmt == "MP4":
            duration = parse_mp4_duration(header)
            meta["duration_seconds"] = duration

        meta["is_valid"] = True
        return meta
    except OSError as exc:
        meta["error"] = f"Error reading file: {exc}"
        return meta


def verify_generated_video(
    video_path: Path | str,
    expected_episode: int | None = None,
    expected_scene: int | None = None,
) -> str | None:
    """
    Rigorous, deterministic output validation on an actual generated video file.
    Returns None if valid, or a descriptive error string on any failure.

    Checks:
      1. File exists on disk.
      2. File is readable.
      3. Non-zero size and meets minimum threshold (>= 1,024 bytes).
      4. Recognized container format (MP4 / WEBM / AVI).
      5. Not a placeholder or HTML error document.
      6. Duration metadata is valid (> 0) when readable.
      7. Path confinement to the episode workspace's videos/ directory.
      8. Scene file naming (scene_<N>.*).
    """
    path = Path(video_path)
    if not path.is_file():
        return f"Video file does not exist: {path}"

    try:
        size = path.stat().st_size
    except OSError as exc:
        return f"Cannot read video file stat: {exc}"

    if size == 0:
        return "Video file is empty (0 bytes)"
    if size < _MIN_VIDEO_SIZE_BYTES:
        return f"Video file size ({size} bytes) is below minimum {_MIN_VIDEO_SIZE_BYTES} bytes -- likely corrupt or placeholder"

    try:
        with open(path, "rb") as f:
            chunk = f.read(min(size, 65536))
    except OSError as exc:
        return f"Video file cannot be read: {exc}"

    # Placeholder detection
    text_markers = [b"<html", b"<HTML", b"<!DOCTYPE", b"placeholder", b"PLACEHOLDER", b"test_artifact"]
    check_head = chunk[:512]
    for marker in text_markers:
        if marker in check_head:
            return f"Video file contains text marker '{marker.decode(errors='replace')}' -- placeholder detected"

    fmt = _sniff_video_format(chunk)
    if not fmt:
        return "Video file does not have a recognized video signature (expected MP4, WEBM, or AVI)"

    # If MP4 duration is readable, verify it is sane
    if fmt == "MP4":
        duration = parse_mp4_duration(chunk)
        if duration is not None and duration <= 0:
            return f"Parsed video duration ({duration}s) is invalid"

    # Workspace path confinement
    if expected_episode is not None:
        from app.core.episode_studio import resolve_episode_workspace_root
        try:
            workspace_root = resolve_episode_workspace_root(expected_episode)
            videos_dir = workspace_root / "videos"
            path.resolve().relative_to(videos_dir.resolve())
        except (ValueError, Exception):
            return f"Video path is not confined inside episode {expected_episode} workspace videos/ directory"

    # Scene naming consistency
    if expected_scene is not None:
        expected_stem = f"scene_{expected_scene}"
        if not path.stem.startswith(expected_stem):
            return f"Video filename '{path.name}' does not match expected scene '{expected_stem}'"

    return None


def validate_source_image_for_video(episode: "Episode", scene: dict) -> str | None:
    """
    Verify that the scene has an actual, QC-passed image before video generation.
    Returns None if valid, or a descriptive reason why video generation is blocked.
    """
    scene_number = scene.get("scene_number")
    img_path_str = scene.get("generated_image_path")
    if not img_path_str:
        return f"Scene {scene_number} has no generated image -- run image generation and image QC first."

    qc_status = scene.get("image_qc_status")
    if qc_status != "QC_PASSED":
        return (
            f"Scene {scene_number} image has not passed Quality Control "
            f"(status: {qc_status or 'unverified'}) -- run image QC first."
        )

    img_path = Path(img_path_str)
    if not img_path.is_file():
        return f"Scene {scene_number} image file is missing on disk ({img_path}) -- regenerate image and run image QC."

    from app.image.tools import verify_generated_image
    problem = verify_generated_image(img_path)
    if problem:
        return f"Scene {scene_number} image failed verification ({problem}) -- rerun image QC."

    return None


def build_scene_motion_prompt(episode: "Episode", scene: dict) -> str:
    """
    Combines the Cyber Singh canonical identity lore, scene description,
    visual direction, video prompt, and camera/motion directions into a rich
    motion prompt for video generation.
    Returns "" if the scene has no descriptive content.
    """
    refs = resolve_reference_assets()
    parts = [refs.identity_prompt]

    description = (scene.get("description") or "").strip()
    visual_direction = (scene.get("visual_direction") or "").strip()
    video_prompt = (scene.get("video_prompt") or "").strip()
    image_prompt = (scene.get("image_prompt") or "").strip()

    if not (description or visual_direction or video_prompt or image_prompt):
        return ""

    if description:
        parts.append(f"Scene context: {description}")
    if visual_direction:
        parts.append(f"Visual atmosphere: {visual_direction}")
    if image_prompt:
        parts.append(f"Base composition: {image_prompt}")
    if video_prompt:
        parts.append(f"Motion action: {video_prompt}")
    else:
        parts.append("Motion action: Cinematic camera pan, high-intensity smooth animation, realistic character motion.")

    duration = scene.get("estimated_duration_seconds", 5.0)
    parts.append(f"Target duration: {duration} seconds. Cinematic 4k 60fps aesthetic.")

    episode_name = (episode.episode_name or "").strip()
    if episode_name:
        parts.append(f"Episode: {episode_name}")

    return "\n\n".join(parts)


# --------------------------- provider boundary ---------------------------

class VideoGenerator:
    """
    Abstract interface for video-generation providers (e.g. Runway, Pika, Kling, Luma).
    """
    def is_configured(self) -> bool:
        raise NotImplementedError

    def generate_video(
        self,
        prompt: str,
        image_path: Path,
        output_path: Path,
        duration_seconds: float = 5.0,
    ) -> ProviderResult:
        raise NotImplementedError


class NullVideoGenerator(VideoGenerator):
    """
    Default provider when no real video-generation service is configured.
    Never fakes video generation, never writes a file, never reports SUCCESS.
    """
    def is_configured(self) -> bool:
        provider = getattr(settings, "video_provider", "")
        api_key = getattr(settings, "video_api_key", "")
        return bool(provider.strip() and api_key.strip())

    def generate_video(
        self,
        prompt: str,
        image_path: Path,
        output_path: Path,
        duration_seconds: float = 5.0,
    ) -> ProviderResult:
        if not self.is_configured():
            return ProviderResult(
                status="PROVIDER_NOT_CONFIGURED",
                message="Video generation provider is not configured. Set VIDEO_PROVIDER and VIDEO_API_KEY in .env.",
            )
        prov = getattr(settings, "video_provider", "")
        return ProviderResult(
            status="NOT_IMPLEMENTED",
            message=f"Video generation provider '{prov}' is configured, but no real video-generation client is implemented in this build.",
        )


_active_video_provider: VideoGenerator = NullVideoGenerator()


def get_video_provider() -> VideoGenerator:
    return _active_video_provider


def set_video_provider(provider: VideoGenerator) -> None:
    global _active_video_provider
    _active_video_provider = provider


def generate_scene_video(episode: "Episode", scene: dict) -> ProviderResult:
    """
    Orchestrates the generation of one scene video:
      1. Validates the source image (exists and passed QC).
      2. Builds the motion prompt from real scene lore.
      3. Resolves the path-confined output path in Episode Studio.
      4. Invokes the video-generation provider.
      5. Strictly validates the resulting video file on disk.
      6. Updates scene metadata on success.
    """
    scene_number = scene.get("scene_number")

    # 1. Source image validation gate
    img_problem = validate_source_image_for_video(episode, scene)
    if img_problem:
        return ProviderResult(status="BLOCKED", message=img_problem)

    # 2. Motion prompt construction
    prompt = build_scene_motion_prompt(episode, scene)
    if not prompt:
        return ProviderResult(
            status="ERROR",
            message=f"Scene {scene_number} has no descriptive content to build a video prompt -- run story analysis first.",
        )

    # 3. Path resolution & confinement
    from app.core.episode_studio import ensure_episode_workspace

    workspace = ensure_episode_workspace(episode.episode_number)
    output_path = workspace.videos_dir / f"scene_{scene_number}.mp4"

    try:
        output_path.resolve().relative_to(workspace.videos_dir.resolve())
    except ValueError:
        return ProviderResult(status="ERROR", message="Resolved output path is outside the episode workspace.")

    duration = float(scene.get("estimated_duration_seconds", 5.0))
    image_path = Path(scene["generated_image_path"])

    # 4. Invoke provider
    provider = get_video_provider()
    result = provider.generate_video(
        prompt=prompt,
        image_path=image_path,
        output_path=output_path,
        duration_seconds=duration,
    )
    if result.status != "SUCCESS":
        return result

    # 5. Output verification
    problem = verify_generated_video(
        output_path,
        expected_episode=episode.episode_number,
        expected_scene=scene_number,
    )
    if problem:
        logger.warning(
            "Video provider reported SUCCESS for episode %s scene %s but output failed verification: %s",
            episode.episode_number, scene_number, problem,
        )
        return ProviderResult(
            status="ERROR",
            message=f"Provider reported success but output failed verification: {problem}.",
        )

    # 6. Record success
    scene["generated_video_path"] = str(output_path)
    scene["video_status"] = "VIDEO_GENERATED"
    scene["video_duration_seconds"] = duration
    logger.info(
        "Video generated and verified: episode %s scene %s -> %s",
        episode.episode_number, scene_number, output_path,
    )
    return ProviderResult(
        status="SUCCESS",
        message=f"Video generated and verified for scene {scene_number}.",
        data={"video_path": str(output_path), "duration_seconds": duration},
    )
