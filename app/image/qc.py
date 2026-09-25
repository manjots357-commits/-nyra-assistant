"""
Phase 18: Image Quality Control for the CYBER SINGH EPISODES workflow.

Deterministic, LOCAL checks only -- no network call, no credentials, no
external service.  Every check in this module inspects the ACTUAL file
on disk and reports an honest result.  Nothing here claims visual
quality that cannot actually be verified (e.g. "Cyber Singh looks
correct") -- see the checks below for what each one does and does NOT
verify.

Checks performed:

  DETERMINISTIC (always run, category="deterministic"):
    1. file_exists       -- Path.is_file()
    2. file_readable     -- open(rb) succeeds
    3. non_zero_size     -- st_size > 0
    4. valid_format      -- PNG/JPEG/WEBP header signature
    5. minimum_file_size -- > 1 KB (real images are larger than this)
    6. dimensions        -- parsed from format header (no PIL dependency)
    7. path_confinement  -- inside the episode's workspace images/ dir
    8. scene_metadata    -- generated_image_path recorded on the scene
    9. not_placeholder   -- no text markers in file body (HTML, etc.)
   10. format_integrity  -- format-specific structural checks (PNG IHDR,
                            JPEG SOI+marker, WEBP RIFF header)

  VISUAL / REFERENCE (category="visual", honestly NOT_IMPLEMENTED):
    - visual_consistency  -- would need an AI vision model
    - character_accuracy  -- would need an AI vision model

This module NEVER modifies the image file.  QC results are written only
inside the episode's workspace logs/ subfolder if that workspace exists.

Same layering as every other app/<domain>/tools.py module: no imports
from app.ai or app.command_center -- those modules import THIS one,
not the other way around.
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

logger = get_logger("image.qc")

# A genuine AI-generated image at any reasonable resolution is at least
# several kilobytes.  A file smaller than this is almost certainly a
# placeholder, a test fixture, or a corrupt partial write.
_MIN_IMAGE_SIZE_BYTES = 1024

# Expected minimum dimension for a generated scene image.  Real
# AI-generated images are typically at least 512×512; this threshold
# is deliberately conservative.
_MIN_DIMENSION = 256

# Sanity cap against corrupt headers reporting impossibly large values.
_MAX_DIMENSION = 16384


# =====================================================================
# QC result types
# =====================================================================

@dataclass
class QCCheck:
    """One individual quality-control check result."""
    name: str
    passed: bool
    detail: str
    category: str = "deterministic"


@dataclass
class QCReport:
    """The complete QC report for one image."""
    episode_number: int
    scene_number: "int | None"
    image_path: str
    passed: bool
    checks: list[QCCheck] = field(default_factory=list)
    timestamp: str = ""

    def __post_init__(self) -> None:
        if not self.timestamp:
            self.timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")

    @property
    def failed_checks(self) -> list[QCCheck]:
        return [c for c in self.checks if not c.passed]

    @property
    def deterministic_checks(self) -> list[QCCheck]:
        return [c for c in self.checks if c.category == "deterministic"]

    @property
    def visual_checks(self) -> list[QCCheck]:
        return [c for c in self.checks if c.category == "visual"]

    def summary(self) -> str:
        det = self.deterministic_checks
        passed_count = sum(1 for c in det if c.passed)
        total = len(det)
        failed = [c for c in det if not c.passed]
        if self.passed:
            return f"QC passed: {passed_count}/{total} deterministic checks passed."
        reasons = "; ".join(f"{c.name}: {c.detail}" for c in failed)
        return (
            f"QC failed: {passed_count}/{total} deterministic checks passed. "
            f"Failures: {reasons}"
        )

    def to_dict(self) -> dict:
        return {
            "episode_number": self.episode_number,
            "scene_number": self.scene_number,
            "image_path": self.image_path,
            "passed": self.passed,
            "timestamp": self.timestamp,
            "checks": [asdict(c) for c in self.checks],
        }


# =====================================================================
# Image header parsing (no PIL dependency)
# =====================================================================

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_JPEG_SOI = b"\xff\xd8\xff"
_RIFF_HEADER = b"RIFF"
_WEBP_MARKER = b"WEBP"


def _sniff_format(data: bytes) -> "str | None":
    """Identify image format from header bytes."""
    if data[:8] == _PNG_SIGNATURE:
        return "PNG"
    if data[:3] == _JPEG_SOI:
        return "JPEG"
    if data[:4] == _RIFF_HEADER and len(data) > 11 and data[8:12] == _WEBP_MARKER:
        return "WEBP"
    return None


def _parse_png_dimensions(data: bytes) -> "tuple[int, int] | None":
    """Width, height from PNG IHDR.  None if malformed."""
    if len(data) < 24 or data[:8] != _PNG_SIGNATURE:
        return None
    if data[12:16] != b"IHDR":
        return None
    try:
        width = struct.unpack(">I", data[16:20])[0]
        height = struct.unpack(">I", data[20:24])[0]
        return (width, height)
    except struct.error:
        return None


def _parse_jpeg_dimensions(data: bytes) -> "tuple[int, int] | None":
    """Width, height from JPEG SOF marker.  None if not found."""
    if len(data) < 4 or data[:3] != _JPEG_SOI:
        return None
    i = 2
    while i < len(data) - 9:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xC0, 0xC2):
            try:
                height = struct.unpack(">H", data[i + 5 : i + 7])[0]
                width = struct.unpack(">H", data[i + 7 : i + 9])[0]
                return (width, height)
            except struct.error:
                return None
        elif marker == 0xFF:
            i += 1
            continue
        elif marker == 0xD9:
            break
        else:
            if i + 3 < len(data):
                try:
                    seg_len = struct.unpack(">H", data[i + 2 : i + 4])[0]
                    i += 2 + seg_len
                except struct.error:
                    break
            else:
                break
    return None


def _parse_webp_dimensions(data: bytes) -> "tuple[int, int] | None":
    """Width, height from WEBP header.  None if not found."""
    if len(data) < 30 or data[:4] != _RIFF_HEADER or data[8:12] != _WEBP_MARKER:
        return None
    if data[12:16] == b"VP8 " and len(data) >= 30:
        if data[23:26] == b"\x9d\x01\x2a":
            try:
                width = struct.unpack("<H", data[26:28])[0] & 0x3FFF
                height = struct.unpack("<H", data[28:30])[0] & 0x3FFF
                return (width, height)
            except struct.error:
                return None
    elif data[12:16] == b"VP8L" and len(data) >= 25:
        if data[21] != 0x2F:
            return None
        try:
            bits = struct.unpack("<I", data[22:26])[0]
            width = (bits & 0x3FFF) + 1
            height = ((bits >> 14) & 0x3FFF) + 1
            return (width, height)
        except struct.error:
            return None
    elif data[12:16] == b"VP8X" and len(data) >= 30:
        try:
            width = (data[24] | (data[25] << 8) | (data[26] << 16)) + 1
            height = (data[27] | (data[28] << 8) | (data[29] << 16)) + 1
            return (width, height)
        except (IndexError, struct.error):
            return None
    return None


def parse_image_dimensions(path: Path) -> "tuple[int, int] | None":
    """Parse width × height from an image file's header without PIL.
    Returns (width, height) or None.  Never raises."""
    try:
        with open(path, "rb") as f:
            data = f.read(4096)
    except OSError:
        return None
    if data[:8] == _PNG_SIGNATURE:
        return _parse_png_dimensions(data)
    if data[:3] == _JPEG_SOI:
        return _parse_jpeg_dimensions(data)
    if data[:4] == _RIFF_HEADER and len(data) > 11 and data[8:12] == _WEBP_MARKER:
        return _parse_webp_dimensions(data)
    return None


# =====================================================================
# Individual QC checks
# =====================================================================

def _check_file_exists(path: Path) -> QCCheck:
    if path.is_file():
        return QCCheck("file_exists", True, f"File exists: {path.name}")
    return QCCheck("file_exists", False, f"File does not exist: {path}")


def _check_file_readable(path: Path) -> QCCheck:
    try:
        with open(path, "rb") as f:
            f.read(1)
        return QCCheck("file_readable", True, "File is readable")
    except OSError as exc:
        return QCCheck("file_readable", False, f"File is not readable: {exc}")


def _check_non_zero_size(path: Path) -> QCCheck:
    try:
        size = path.stat().st_size
    except OSError as exc:
        return QCCheck("non_zero_size", False, f"Cannot read file size: {exc}")
    if size > 0:
        return QCCheck("non_zero_size", True, f"File size: {size:,} bytes")
    return QCCheck("non_zero_size", False, "File is empty (0 bytes)")


def _check_valid_format(path: Path) -> QCCheck:
    try:
        with open(path, "rb") as f:
            header = f.read(16)
    except OSError as exc:
        return QCCheck("valid_format", False, f"Cannot read file: {exc}")
    fmt = _sniff_format(header)
    if fmt:
        return QCCheck("valid_format", True, f"Valid {fmt} format")
    return QCCheck(
        "valid_format", False,
        "Not a recognized image format (expected PNG/JPEG/WEBP)",
    )


def _check_minimum_size(path: Path) -> QCCheck:
    try:
        size = path.stat().st_size
    except OSError:
        return QCCheck("minimum_file_size", False, "Cannot read file size")
    if size >= _MIN_IMAGE_SIZE_BYTES:
        return QCCheck(
            "minimum_file_size", True,
            f"File size {size:,} bytes exceeds minimum {_MIN_IMAGE_SIZE_BYTES:,}",
        )
    return QCCheck(
        "minimum_file_size", False,
        f"File size {size:,} bytes is below minimum {_MIN_IMAGE_SIZE_BYTES:,} "
        "-- likely a placeholder or test artifact, not a real generated image",
    )


def _check_dimensions(path: Path) -> QCCheck:
    dims = parse_image_dimensions(path)
    if dims is None:
        return QCCheck(
            "dimensions", False,
            "Could not parse image dimensions from file header",
        )
    width, height = dims
    if width < 1 or height < 1:
        return QCCheck("dimensions", False, f"Invalid dimensions: {width}x{height}")
    if width > _MAX_DIMENSION or height > _MAX_DIMENSION:
        return QCCheck(
            "dimensions", False,
            f"Dimensions {width}x{height} exceed maximum {_MAX_DIMENSION}",
        )
    if width < _MIN_DIMENSION or height < _MIN_DIMENSION:
        return QCCheck(
            "dimensions", False,
            f"Dimensions {width}x{height} are below minimum "
            f"{_MIN_DIMENSION}x{_MIN_DIMENSION}",
        )
    return QCCheck("dimensions", True, f"Dimensions: {width}x{height}")


def _check_path_confinement(path: Path, episode_number: int) -> QCCheck:
    """Verify the image path is inside the expected episode workspace."""
    from app.core.episode_studio import resolve_episode_workspace_root

    try:
        workspace_root = resolve_episode_workspace_root(episode_number)
        images_dir = workspace_root / "images"
        path.resolve().relative_to(images_dir.resolve())
        return QCCheck(
            "path_confinement", True,
            f"Image is inside episode {episode_number} workspace images/",
        )
    except (ValueError, Exception):
        return QCCheck(
            "path_confinement", False,
            f"Image path is not inside episode {episode_number} workspace images/",
        )


def _check_scene_metadata(scene: dict, scene_number: int) -> QCCheck:
    """Verify the scene has a recorded generated_image_path."""
    gen_path = scene.get("generated_image_path")
    if gen_path:
        return QCCheck(
            "scene_metadata", True,
            f"Scene {scene_number} has generated_image_path recorded",
        )
    return QCCheck(
        "scene_metadata", False,
        f"Scene {scene_number} has no generated_image_path -- "
        "image may not have been generated yet",
    )


def _check_not_placeholder(path: Path) -> QCCheck:
    """Verify the file is not obviously a placeholder or test artifact."""
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            data = f.read(min(size, 256))
    except OSError:
        return QCCheck("not_placeholder", False, "Cannot read file")

    text_markers = [
        b"<html", b"<HTML", b"<!DOCTYPE", b"placeholder",
        b"PLACEHOLDER", b"test_artifact", b"TEST_ARTIFACT",
    ]
    body = data[16:] if len(data) > 16 else data
    for marker in text_markers:
        if marker in body:
            return QCCheck(
                "not_placeholder", False,
                f"File body contains text marker "
                f"'{marker.decode(errors='replace')}' -- "
                "likely a placeholder, not a real image",
            )
    return QCCheck("not_placeholder", True,
                   "File does not appear to be a placeholder")


def _check_format_integrity(path: Path) -> QCCheck:
    """Format-specific structural integrity checks."""
    try:
        with open(path, "rb") as f:
            data = f.read(4096)
    except OSError:
        return QCCheck("format_integrity", False, "Cannot read file")

    fmt = _sniff_format(data)
    if fmt == "PNG":
        if len(data) < 29:
            return QCCheck("format_integrity", False,
                           "PNG file too short for a valid IHDR chunk")
        if data[12:16] != b"IHDR":
            return QCCheck("format_integrity", False,
                           "PNG missing IHDR chunk at expected position")
        ihdr_len = struct.unpack(">I", data[8:12])[0]
        if ihdr_len != 13:
            return QCCheck(
                "format_integrity", False,
                f"PNG IHDR chunk has unexpected length {ihdr_len} (expected 13)",
            )
        return QCCheck("format_integrity", True,
                       "PNG structure valid (IHDR present and correct)")
    elif fmt == "JPEG":
        if len(data) < 4:
            return QCCheck("format_integrity", False, "JPEG file too short")
        if data[:2] != b"\xff\xd8":
            return QCCheck("format_integrity", False,
                           "JPEG missing SOI marker")
        if data[2] != 0xFF:
            return QCCheck("format_integrity", False,
                           "JPEG has no valid marker after SOI")
        return QCCheck("format_integrity", True,
                       "JPEG structure valid (SOI + marker present)")
    elif fmt == "WEBP":
        if len(data) >= 12:
            return QCCheck("format_integrity", True,
                           "WEBP header structure valid")
        return QCCheck("format_integrity", False, "WEBP file too short")
    return QCCheck("format_integrity", False,
                   "Unknown format -- cannot verify integrity")


def _check_visual_consistency() -> QCCheck:
    """Honestly reports NOT_IMPLEMENTED -- never claims to verify what
    it can't.  Would need an AI vision model."""
    return QCCheck(
        "visual_consistency", False,
        "NOT_IMPLEMENTED -- would require an AI vision model to compare "
        "against Cyber Singh reference images. No such capability exists "
        "in this build.",
        category="visual",
    )


def _check_character_accuracy() -> QCCheck:
    """Honestly reports NOT_IMPLEMENTED -- would need an AI vision
    model to verify Cyber Singh's appearance."""
    return QCCheck(
        "character_accuracy", False,
        "NOT_IMPLEMENTED -- would require an AI vision model to verify "
        "Cyber Singh's appearance matches the canonical reference. "
        "No such capability exists in this build.",
        category="visual",
    )


# =====================================================================
# Main QC entry points
# =====================================================================

def run_image_qc(
    image_path: "str | Path",
    episode_number: int,
    scene_number: "int | None" = None,
    scene: "dict | None" = None,
) -> QCReport:
    """
    Run all implemented QC checks on a single image file.  Returns a
    QCReport with every check's result.  Never raises.

    This is the ONE place image QC is ever performed.  It does NOT
    modify the image file.  It does NOT advance EpisodeState -- that is
    done by the Command Center stage runner only after this reports
    success for every scene.
    """
    path = Path(image_path)
    checks: list[QCCheck] = []

    # ---- 1. File exists (gate for all file-based checks) ----
    exists_check = _check_file_exists(path)
    checks.append(exists_check)
    if not exists_check.passed:
        return QCReport(
            episode_number=episode_number,
            scene_number=scene_number,
            image_path=str(path),
            passed=False,
            checks=checks,
        )

    # ---- 2-10. Remaining deterministic checks ----
    checks.append(_check_file_readable(path))
    checks.append(_check_non_zero_size(path))
    checks.append(_check_valid_format(path))
    checks.append(_check_minimum_size(path))
    checks.append(_check_dimensions(path))
    checks.append(_check_path_confinement(path, episode_number))
    if scene is not None and scene_number is not None:
        checks.append(_check_scene_metadata(scene, scene_number))
    checks.append(_check_not_placeholder(path))
    checks.append(_check_format_integrity(path))

    # ---- Visual / reference checks (honest status) ----
    checks.append(_check_visual_consistency())
    checks.append(_check_character_accuracy())

    # Overall pass/fail: ONLY deterministic checks determine the
    # verdict.  Visual checks are informational / future.
    deterministic = [c for c in checks if c.category == "deterministic"]
    all_deterministic_passed = all(c.passed for c in deterministic)

    return QCReport(
        episode_number=episode_number,
        scene_number=scene_number,
        image_path=str(path),
        passed=all_deterministic_passed,
        checks=checks,
    )


def save_qc_report(report: QCReport) -> "str | None":
    """Save a QC report JSON to the episode workspace's logs/ directory.
    Returns the report path, or None if the workspace does not exist.
    Never raises."""
    try:
        from app.core.episode_studio import resolve_episode_workspace_root

        workspace_root = resolve_episode_workspace_root(report.episode_number)
        if not workspace_root.is_dir():
            return None
        logs_dir = workspace_root / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)

        scene_part = f"_scene_{report.scene_number}" if report.scene_number else ""
        ts = report.timestamp.replace(":", "-")
        filename = f"image_qc{scene_part}_{ts}.json"
        report_path = logs_dir / filename
        report_path.write_text(
            json.dumps(report.to_dict(), indent=2), encoding="utf-8",
        )
        logger.info("QC report saved: %s", report_path)
        return str(report_path)
    except Exception as exc:
        logger.warning("Could not save QC report: %s", exc)
        return None


def run_scene_image_qc(
    episode: "Episode", scene: dict,
) -> "tuple[QCReport, str]":
    """
    Run QC on a single scene's generated image.  Returns (report,
    summary_text).  This is what the Command Center stage runner calls.

    Only mutates the scene dict on success (sets image_qc_status /
    image_qc_timestamp) -- failures are transient in the scene dict but
    the QC report is persisted to disk regardless.
    """
    scene_number = scene.get("scene_number")
    gen_path = scene.get("generated_image_path")

    if not gen_path:
        report = QCReport(
            episode_number=episode.episode_number,
            scene_number=scene_number,
            image_path="",
            passed=False,
            checks=[
                QCCheck(
                    "file_exists", False,
                    f"Scene {scene_number} has no generated image path -- "
                    "image generation may not have completed yet.",
                ),
            ],
        )
        return report, report.summary()

    report = run_image_qc(
        image_path=gen_path,
        episode_number=episode.episode_number,
        scene_number=scene_number,
        scene=scene,
    )

    # Persist report to workspace (always, regardless of pass/fail)
    save_qc_report(report)

    # Only record success on the scene dict -- failures are transient
    # (the QC report on disk is the persistent record of a failure,
    # and re-running QC re-checks everything fresh).
    if report.passed:
        scene["image_qc_status"] = "QC_PASSED"
        scene["image_qc_timestamp"] = report.timestamp

    return report, report.summary()
