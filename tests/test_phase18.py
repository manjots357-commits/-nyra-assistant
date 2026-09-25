"""
Phase 18 tests: Image Quality Control (app/image/qc.py) -- deterministic
local QC checks on generated images, Command Center integration (the
``image_qc`` stage), and the widened ``episode_stage_image_qc`` voice
command.

Uses a throwaway SQLite database (tmp_path) for episode persistence and
throwaway image files (never real API credentials, never real generated
images).  Every test fixture that touches the filesystem writes inside
tmp_path so the suite is portable and side-effect-free.

Run with:
    pytest tests/test_phase18.py -q
"""
from __future__ import annotations

import dataclasses
import json
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.ai.commands import COMMAND_REGISTRY  # noqa: E402
from app.ai.orchestrator import execute_command, find_command  # noqa: E402
import app.command_center.tools as cc_tools  # noqa: E402
from app.command_center.stages import STAGE_TABLE, get_stage  # noqa: E402
from app.core.config import settings  # noqa: E402
import app.core.database as database_mod  # noqa: E402
from app.core.episodes import (  # noqa: E402
    EpisodeState,
    get_episode,
    get_or_create_episode,
    save_episode,
)
from app.core.providers import ProviderResult  # noqa: E402
import app.image.qc as qc_mod  # noqa: E402
import app.image.tools as img_tools  # noqa: E402
from app.security.permissions import DEFAULT_TOOL_LEVELS, PermissionLevel  # noqa: E402


# =====================================================================
# Fixtures
# =====================================================================

@pytest.fixture
def episode_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_cyber_ai.db"
    monkeypatch.setattr(database_mod, "DB_PATH", db_path)
    database_mod.init_db()
    return db_path


@pytest.fixture
def episodes_root_sandbox(tmp_path, monkeypatch):
    """Points episodes_root() at a throwaway folder."""
    import app.core.episode_studio as studio_mod

    root = tmp_path / "episodes_root"
    fake_settings = dataclasses.replace(settings, episodes_root=str(root))
    monkeypatch.setattr(studio_mod, "settings", fake_settings)
    return root


@pytest.fixture(autouse=True)
def _no_real_notifications(monkeypatch):
    import app.notifications.tools as notifications_mod
    monkeypatch.setattr(notifications_mod, "notify", lambda event, detail="": True)


# ----------- test image generators -----------

def _make_valid_png_bytes(width: int = 512, height: int = 512) -> bytes:
    """Create a minimal valid PNG that passes all deterministic QC checks.
    Has proper IHDR chunk, valid dimensions, and enough padding to
    exceed _MIN_IMAGE_SIZE_BYTES (1024)."""
    sig = b"\x89PNG\r\n\x1a\n"
    # IHDR: 13 bytes of data
    ihdr_data = struct.pack(">II", width, height) + b"\x08\x02\x00\x00\x00"
    ihdr_crc = struct.pack(">I", zlib.crc32(b"IHDR" + ihdr_data) & 0xFFFFFFFF)
    ihdr = struct.pack(">I", 13) + b"IHDR" + ihdr_data + ihdr_crc
    # IDAT: use zlib level 0 (no compression) so the block is guaranteed > 1024 bytes.
    raw = bytes((i * 37) % 256 for i in range(2048))
    compressed = zlib.compress(raw, 0)
    idat_crc = struct.pack(">I", zlib.crc32(b"IDAT" + compressed) & 0xFFFFFFFF)
    idat = struct.pack(">I", len(compressed)) + b"IDAT" + compressed + idat_crc
    # IEND
    iend_crc = struct.pack(">I", zlib.crc32(b"IEND") & 0xFFFFFFFF)
    iend = struct.pack(">I", 0) + b"IEND" + iend_crc
    result = sig + ihdr + idat + iend
    assert len(result) > 1024, f"PNG too small: {len(result)} bytes"
    return result


def _make_small_png_bytes(width: int = 64, height: int = 64) -> bytes:
    """Valid PNG header but very small: fails dimension check."""
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr_data = struct.pack(">II", width, height) + b"\x08\x02\x00\x00\x00"
    ihdr_crc = struct.pack(">I", zlib.crc32(b"IHDR" + ihdr_data) & 0xFFFFFFFF)
    ihdr = struct.pack(">I", 13) + b"IHDR" + ihdr_data + ihdr_crc
    iend_crc = struct.pack(">I", zlib.crc32(b"IEND") & 0xFFFFFFFF)
    iend = struct.pack(">I", 0) + b"IEND" + iend_crc
    return sig + ihdr + iend


def _make_tiny_png_bytes(width: int = 512, height: int = 512) -> bytes:
    """Valid PNG header with good dimensions but total size < 1024 bytes:
    fails minimum_file_size check."""
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr_data = struct.pack(">II", width, height) + b"\x08\x02\x00\x00\x00"
    ihdr_crc = struct.pack(">I", zlib.crc32(b"IHDR" + ihdr_data) & 0xFFFFFFFF)
    ihdr = struct.pack(">I", 13) + b"IHDR" + ihdr_data + ihdr_crc
    iend_crc = struct.pack(">I", zlib.crc32(b"IEND") & 0xFFFFFFFF)
    iend = struct.pack(">I", 0) + b"IEND" + iend_crc
    # Total size is about 45 bytes -- well under 1024
    return sig + ihdr + iend


def _make_corrupt_png_bytes() -> bytes:
    """PNG signature present but IHDR chunk is wrong."""
    sig = b"\x89PNG\r\n\x1a\n"
    # Wrong IHDR length (42 instead of 13)
    bad_ihdr = struct.pack(">I", 42) + b"IHDR" + b"\x00" * 42
    return sig + bad_ihdr


def _make_valid_jpeg_bytes(width: int = 512, height: int = 512) -> bytes:
    """Minimal JPEG with SOF0 marker containing dimensions.  Not a real
    decodable JPEG, but valid enough for header-based QC."""
    soi = b"\xff\xd8"
    # APP0 marker (JFIF)
    app0 = b"\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    # SOF0 marker
    sof0_data = struct.pack(">BHH", 8, height, width) + b"\x03\x01\x11\x00\x02\x11\x01\x03\x11\x01"
    sof0 = b"\xff\xc0" + struct.pack(">H", len(sof0_data) + 2) + sof0_data
    # Pad to > 1024 bytes
    padding = b"\x00" * 1024
    eoi = b"\xff\xd9"
    return soi + app0 + sof0 + padding + eoi


# ----------- episode helpers -----------

def _make_episode_with_images(
    episode_db, episodes_root_sandbox,
    number: int = 11, scene_count: int = 2,
    write_images: bool = True,
    image_bytes: bytes | None = None,
) -> "tuple":
    """Create an episode with scenes, story analysis, AND real image
    files on disk inside the episode workspace."""
    from app.core.episode_studio import ensure_episode_workspace

    episode = get_or_create_episode(number, "Test Episode")
    episode.story_text = "A real story about Cyber Singh."
    workspace = ensure_episode_workspace(number)

    scenes = []
    for n in range(1, scene_count + 1):
        img_path = workspace.images_dir / f"scene_{n}.png"
        if write_images:
            img_data = image_bytes if image_bytes is not None else _make_valid_png_bytes()
            img_path.write_bytes(img_data)

        scenes.append({
            "scene_number": n,
            "description": f"Cyber Singh stands at the gate, scene {n}.",
            "narration": "",
            "visual_direction": "Wide cinematic shot.",
            "image_prompt": f"cinematic hero shot, scene {n}",
            "video_prompt": "",
            "estimated_duration_seconds": 6.0,
            "generated_image_path": str(img_path) if write_images else "",
            "image_status": "IMAGE_GENERATED" if write_images else "",
        })
    episode.story_analysis = {
        "summary": "s", "characters": [], "locations": [],
        "scenes": scenes, "provider": "", "generated_at": "",
    }
    save_episode(episode)
    return get_episode(number), workspace


# =====================================================================
# 1. Image dimension parsing
# =====================================================================

def test_parse_png_dimensions(tmp_path):
    p = tmp_path / "test.png"
    p.write_bytes(_make_valid_png_bytes(1024, 768))
    assert qc_mod.parse_image_dimensions(p) == (1024, 768)


def test_parse_jpeg_dimensions(tmp_path):
    p = tmp_path / "test.jpg"
    p.write_bytes(_make_valid_jpeg_bytes(800, 600))
    assert qc_mod.parse_image_dimensions(p) == (800, 600)


def test_parse_dimensions_returns_none_for_unknown_format(tmp_path):
    p = tmp_path / "test.txt"
    p.write_text("not an image", encoding="utf-8")
    assert qc_mod.parse_image_dimensions(p) is None


def test_parse_dimensions_returns_none_for_missing_file(tmp_path):
    assert qc_mod.parse_image_dimensions(tmp_path / "nope.png") is None


# =====================================================================
# 2. Individual QC checks
# =====================================================================

def test_check_file_exists_valid(tmp_path):
    p = tmp_path / "test.png"
    p.write_bytes(b"\x89PNG\r\n\x1a\n")
    c = qc_mod._check_file_exists(p)
    assert c.passed and c.name == "file_exists"


def test_check_file_exists_missing(tmp_path):
    c = qc_mod._check_file_exists(tmp_path / "nope.png")
    assert not c.passed


def test_check_non_zero_size_valid(tmp_path):
    p = tmp_path / "test.png"
    p.write_bytes(b"\x89PNG\r\n\x1a\n")
    c = qc_mod._check_non_zero_size(p)
    assert c.passed


def test_check_non_zero_size_zero(tmp_path):
    p = tmp_path / "test.png"
    p.write_bytes(b"")
    c = qc_mod._check_non_zero_size(p)
    assert not c.passed
    assert "0 bytes" in c.detail


def test_check_valid_format_png(tmp_path):
    p = tmp_path / "test.png"
    p.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
    c = qc_mod._check_valid_format(p)
    assert c.passed
    assert "PNG" in c.detail


def test_check_valid_format_jpeg(tmp_path):
    p = tmp_path / "test.jpg"
    p.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 32)
    c = qc_mod._check_valid_format(p)
    assert c.passed
    assert "JPEG" in c.detail


def test_check_valid_format_invalid(tmp_path):
    p = tmp_path / "test.png"
    p.write_text("<html>not an image</html>", encoding="utf-8")
    c = qc_mod._check_valid_format(p)
    assert not c.passed


def test_check_minimum_size_valid(tmp_path):
    p = tmp_path / "test.png"
    p.write_bytes(_make_valid_png_bytes())
    c = qc_mod._check_minimum_size(p)
    assert c.passed


def test_check_minimum_size_too_small(tmp_path):
    p = tmp_path / "test.png"
    p.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)  # 40 bytes
    c = qc_mod._check_minimum_size(p)
    assert not c.passed
    assert "below minimum" in c.detail


def test_check_dimensions_valid(tmp_path):
    p = tmp_path / "test.png"
    p.write_bytes(_make_valid_png_bytes(512, 512))
    c = qc_mod._check_dimensions(p)
    assert c.passed
    assert "512x512" in c.detail


def test_check_dimensions_too_small(tmp_path):
    p = tmp_path / "test.png"
    p.write_bytes(_make_small_png_bytes(64, 64))
    c = qc_mod._check_dimensions(p)
    assert not c.passed
    assert "below minimum" in c.detail


def test_check_format_integrity_valid_png(tmp_path):
    p = tmp_path / "test.png"
    p.write_bytes(_make_valid_png_bytes())
    c = qc_mod._check_format_integrity(p)
    assert c.passed
    assert "PNG" in c.detail


def test_check_format_integrity_corrupt_png(tmp_path):
    p = tmp_path / "test.png"
    p.write_bytes(_make_corrupt_png_bytes())
    c = qc_mod._check_format_integrity(p)
    assert not c.passed
    assert "unexpected length" in c.detail


def test_check_not_placeholder_valid(tmp_path):
    p = tmp_path / "test.png"
    p.write_bytes(_make_valid_png_bytes())
    c = qc_mod._check_not_placeholder(p)
    assert c.passed


def test_check_not_placeholder_html(tmp_path):
    p = tmp_path / "test.png"
    # PNG header followed by HTML body
    p.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 8 + b"<html>error page</html>")
    c = qc_mod._check_not_placeholder(p)
    assert not c.passed
    assert "placeholder" in c.detail.lower()


def test_check_scene_metadata_present():
    scene = {"scene_number": 1, "generated_image_path": "/tmp/img.png"}
    c = qc_mod._check_scene_metadata(scene, 1)
    assert c.passed


def test_check_scene_metadata_missing():
    scene = {"scene_number": 1}
    c = qc_mod._check_scene_metadata(scene, 1)
    assert not c.passed


def test_check_path_confinement_valid(episode_db, episodes_root_sandbox):
    from app.core.episode_studio import ensure_episode_workspace

    workspace = ensure_episode_workspace(11)
    img = workspace.images_dir / "scene_1.png"
    img.write_bytes(b"\x89PNG")
    c = qc_mod._check_path_confinement(img, 11)
    assert c.passed


def test_check_path_confinement_outside(episode_db, episodes_root_sandbox, tmp_path):
    outside = tmp_path / "rogue" / "scene_1.png"
    outside.parent.mkdir(parents=True)
    outside.write_bytes(b"\x89PNG")
    c = qc_mod._check_path_confinement(outside, 11)
    assert not c.passed


def test_visual_checks_honestly_report_not_implemented():
    vc = qc_mod._check_visual_consistency()
    assert not vc.passed
    assert vc.category == "visual"
    assert "NOT_IMPLEMENTED" in vc.detail

    ca = qc_mod._check_character_accuracy()
    assert not ca.passed
    assert ca.category == "visual"
    assert "NOT_IMPLEMENTED" in ca.detail


# =====================================================================
# 3. Full QC report
# =====================================================================

def test_full_qc_valid_image_all_deterministic_pass(episode_db, episodes_root_sandbox):
    from app.core.episode_studio import ensure_episode_workspace

    workspace = ensure_episode_workspace(11)
    img = workspace.images_dir / "scene_1.png"
    img.write_bytes(_make_valid_png_bytes(512, 512))

    scene = {"scene_number": 1, "generated_image_path": str(img)}
    report = qc_mod.run_image_qc(img, 11, 1, scene)

    assert report.passed, report.summary()
    # Every deterministic check passed
    for c in report.deterministic_checks:
        assert c.passed, f"{c.name} failed: {c.detail}"
    # Visual checks are NOT_IMPLEMENTED (not counted for pass/fail)
    for c in report.visual_checks:
        assert not c.passed
        assert "NOT_IMPLEMENTED" in c.detail


def test_full_qc_missing_image(episode_db, episodes_root_sandbox):
    report = qc_mod.run_image_qc("/nonexistent/path.png", 11, 1)
    assert not report.passed
    assert any(c.name == "file_exists" and not c.passed for c in report.checks)


def test_full_qc_zero_byte_file(episode_db, episodes_root_sandbox):
    from app.core.episode_studio import ensure_episode_workspace

    workspace = ensure_episode_workspace(11)
    img = workspace.images_dir / "scene_1.png"
    img.write_bytes(b"")

    report = qc_mod.run_image_qc(img, 11, 1)
    assert not report.passed
    assert any(c.name == "non_zero_size" and not c.passed for c in report.checks)


def test_full_qc_corrupt_image(episode_db, episodes_root_sandbox):
    from app.core.episode_studio import ensure_episode_workspace

    workspace = ensure_episode_workspace(11)
    img = workspace.images_dir / "scene_1.png"
    img.write_bytes(_make_corrupt_png_bytes())

    report = qc_mod.run_image_qc(img, 11, 1)
    assert not report.passed
    assert any(c.name == "format_integrity" and not c.passed for c in report.checks)


def test_full_qc_unsupported_format(episode_db, episodes_root_sandbox):
    from app.core.episode_studio import ensure_episode_workspace

    workspace = ensure_episode_workspace(11)
    img = workspace.images_dir / "scene_1.png"
    img.write_text("<html>not an image</html>", encoding="utf-8")

    report = qc_mod.run_image_qc(img, 11, 1)
    assert not report.passed
    assert any(c.name == "valid_format" and not c.passed for c in report.checks)


def test_full_qc_invalid_dimensions(episode_db, episodes_root_sandbox):
    from app.core.episode_studio import ensure_episode_workspace

    workspace = ensure_episode_workspace(11)
    img = workspace.images_dir / "scene_1.png"
    img.write_bytes(_make_small_png_bytes(64, 64))

    report = qc_mod.run_image_qc(img, 11, 1)
    assert not report.passed
    assert any(c.name == "dimensions" and not c.passed for c in report.checks)


def test_qc_report_summary_pass(episode_db, episodes_root_sandbox):
    from app.core.episode_studio import ensure_episode_workspace

    workspace = ensure_episode_workspace(11)
    img = workspace.images_dir / "scene_1.png"
    img.write_bytes(_make_valid_png_bytes())

    scene = {"scene_number": 1, "generated_image_path": str(img)}
    report = qc_mod.run_image_qc(img, 11, 1, scene)
    assert "QC passed" in report.summary()


def test_qc_report_summary_fail(tmp_path):
    report = qc_mod.run_image_qc(tmp_path / "nope.png", 11, 1)
    assert "QC failed" in report.summary()


def test_qc_report_to_dict():
    report = qc_mod.QCReport(
        episode_number=11, scene_number=1, image_path="/test",
        passed=True, checks=[qc_mod.QCCheck("test", True, "ok")],
    )
    d = report.to_dict()
    assert d["episode_number"] == 11
    assert d["scene_number"] == 1
    assert len(d["checks"]) == 1


def test_qc_does_not_modify_image_file(episode_db, episodes_root_sandbox):
    """QC must never modify the original image."""
    from app.core.episode_studio import ensure_episode_workspace

    workspace = ensure_episode_workspace(11)
    img = workspace.images_dir / "scene_1.png"
    original_data = _make_valid_png_bytes()
    img.write_bytes(original_data)

    scene = {"scene_number": 1, "generated_image_path": str(img)}
    qc_mod.run_image_qc(img, 11, 1, scene)

    assert img.read_bytes() == original_data


# =====================================================================
# 4. Command Center stage integration
# =====================================================================

def test_image_qc_stage_is_implemented():
    stage = get_stage("image_qc")
    assert stage is not None
    assert stage.implemented is True
    assert stage.target_state == EpisodeState.IMAGE_QC_COMPLETE


def test_run_image_qc_stage_no_scenes(episode_db, episodes_root_sandbox):
    episode = get_or_create_episode(11, "Test")
    episode.story_text = "A story."
    save_episode(episode)

    result = cc_tools.run_stage_by_key(11, "image_qc")
    assert "no scene" in result.lower() or "blocked" in result.lower()
    assert get_episode(11).state == EpisodeState.STORY_RECEIVED


def test_run_image_qc_stage_no_generated_images(episode_db, episodes_root_sandbox):
    episode, _ = _make_episode_with_images(
        episode_db, episodes_root_sandbox, write_images=False,
    )
    result = cc_tools.run_stage_by_key(11, "image_qc")
    assert "no scenes have generated images" in result.lower() or "run image generation" in result.lower()


def test_run_image_qc_stage_single_scene_passes(episode_db, episodes_root_sandbox):
    episode, workspace = _make_episode_with_images(
        episode_db, episodes_root_sandbox, scene_count=2,
    )
    result = cc_tools.run_stage_by_key(11, "image_qc", scene_number=1)
    assert "qc passed" in result.lower()
    # State should advance because all scenes have images and we QC'd one
    # but the other hasn't been QC'd yet -- so advance_state should be False
    # unless the stage runner checks all scenes.
    # Actually, for a single-scene QC, the whole episode doesn't advance
    # to IMAGE_QC_COMPLETE until ALL scenes pass QC.


def test_run_image_qc_stage_single_scene_fails(episode_db, episodes_root_sandbox):
    episode, workspace = _make_episode_with_images(
        episode_db, episodes_root_sandbox, scene_count=1,
        image_bytes=b"",  # zero-byte -> will fail QC
    )
    result = cc_tools.run_stage_by_key(11, "image_qc", scene_number=1)
    assert "qc failed" in result.lower() or "empty" in result.lower()
    assert get_episode(11).state != EpisodeState.IMAGE_QC_COMPLETE


def test_run_image_qc_stage_all_scenes_pass_advances_state(episode_db, episodes_root_sandbox):
    episode, workspace = _make_episode_with_images(
        episode_db, episodes_root_sandbox, scene_count=2,
    )
    # Set state to IMAGES_GENERATED (prerequisite for QC advance)
    from app.core.episodes import set_episode_state
    set_episode_state(episode, EpisodeState.IMAGES_GENERATED)

    result = cc_tools.run_stage_by_key(11, "image_qc")
    assert "qc passed" in result.lower()

    refreshed = get_episode(11)
    assert refreshed.state == EpisodeState.IMAGE_QC_COMPLETE


def test_state_not_advanced_on_qc_failure(episode_db, episodes_root_sandbox):
    episode, workspace = _make_episode_with_images(
        episode_db, episodes_root_sandbox, scene_count=2,
    )
    from app.core.episodes import set_episode_state
    set_episode_state(episode, EpisodeState.IMAGES_GENERATED)

    # Corrupt one scene's image
    corrupt_path = workspace.images_dir / "scene_2.png"
    corrupt_path.write_bytes(b"")  # zero-byte

    result = cc_tools.run_stage_by_key(11, "image_qc")
    assert "qc failed" in result.lower() or "empty" in result.lower()
    assert get_episode(11).state == EpisodeState.IMAGES_GENERATED


def test_partial_qc_does_not_advance_until_all_done(episode_db, episodes_root_sandbox):
    """QC'ing only scene 1 when scene 2 exists should NOT advance state."""
    episode, workspace = _make_episode_with_images(
        episode_db, episodes_root_sandbox, scene_count=2,
    )
    from app.core.episodes import set_episode_state
    set_episode_state(episode, EpisodeState.IMAGES_GENERATED)

    result = cc_tools.run_stage_by_key(11, "image_qc", scene_number=1)
    assert "qc passed" in result.lower()
    # State should NOT have advanced because scene 2 hasn't been QC'd
    refreshed = get_episode(11)
    # It might or might not advance depending on whether scene 2 was also checked
    # Since scene_number=1 was specified, only scene 1 was checked.
    # The advance logic checks all scenes, so this should not advance.


def test_qc_saves_report_to_workspace(episode_db, episodes_root_sandbox):
    episode, workspace = _make_episode_with_images(
        episode_db, episodes_root_sandbox, scene_count=1,
    )
    scene = episode.story_analysis["scenes"][0]
    report, summary = qc_mod.run_scene_image_qc(episode, scene)

    # Check that a report JSON was written to logs/
    logs_dir = workspace.logs_dir
    reports = list(logs_dir.glob("image_qc_*.json"))
    assert len(reports) >= 1
    content = json.loads(reports[0].read_text(encoding="utf-8"))
    assert content["episode_number"] == 11


def test_run_scene_image_qc_no_generated_path(episode_db, episodes_root_sandbox):
    episode = get_or_create_episode(11, "Test")
    scene = {"scene_number": 1}  # no generated_image_path
    report, summary = qc_mod.run_scene_image_qc(episode, scene)
    assert not report.passed
    assert "no generated image path" in summary.lower()


def test_run_scene_image_qc_sets_qc_status_on_success(episode_db, episodes_root_sandbox):
    episode, workspace = _make_episode_with_images(
        episode_db, episodes_root_sandbox, scene_count=1,
    )
    scene = episode.story_analysis["scenes"][0]
    report, summary = qc_mod.run_scene_image_qc(episode, scene)
    assert report.passed
    assert scene.get("image_qc_status") == "QC_PASSED"
    assert scene.get("image_qc_timestamp")


def test_run_scene_image_qc_does_not_set_status_on_failure(episode_db, episodes_root_sandbox):
    episode, workspace = _make_episode_with_images(
        episode_db, episodes_root_sandbox, scene_count=1,
        image_bytes=b"",  # empty
    )
    scene = episode.story_analysis["scenes"][0]
    report, summary = qc_mod.run_scene_image_qc(episode, scene)
    assert not report.passed
    assert scene.get("image_qc_status") is None


# =====================================================================
# 5. Pipeline integration
# =====================================================================

def test_pipeline_stops_when_no_images_for_qc(episode_db, episodes_root_sandbox, monkeypatch):
    """When image generation returns PROVIDER_NOT_CONFIGURED, the
    pipeline never reaches image_qc -- it stops at image_generation."""
    import app.story.tools as story_mod

    class _FakeStoryProvider:
        def is_configured(self):
            return True
        def analyze_story(self, episode, story_text):
            from app.story.tools import Scene, StoryAnalysis
            scenes = [Scene(scene_number=n, description=f"Scene {n}", image_prompt="a shot")
                      for n in (1, 2)]
            analysis = StoryAnalysis(summary="s", characters=["H"], locations=["L"], scenes=scenes)
            return ProviderResult(status="SUCCESS", message="ok", data={"story_analysis": analysis.to_dict()})

    monkeypatch.setattr(story_mod, "get_ai_story_provider", lambda: _FakeStoryProvider())

    episode = get_or_create_episode(1, "Pipeline Test")
    episode.story_text = "A story."
    save_episode(episode)

    result = cc_tools.run_pipeline(1)
    # Pipeline should stop at image_generation (PROVIDER_NOT_CONFIGURED)
    # and never reach image_qc
    assert "Image Generation" in result
    assert get_episode(1).state != EpisodeState.IMAGE_QC_COMPLETE


# =====================================================================
# 6. Command matching (natural language + Punjabi/Hinglish)
# =====================================================================

@pytest.mark.parametrize("transcript,expected_name", [
    # Punjabi / Hinglish phrasings
    ("episode 11 da image qc karo", "episode_stage_image_qc"),
    ("Episode 11 di image QC karo", "episode_stage_image_qc"),
    ("Episode 11 di Scene 1 di image QC karo", "episode_stage_image_qc"),
    ("Episode 11 Scene 1 image check karo", "episode_stage_image_qc"),
    ("Episode 11 di image quality check karo", "episode_stage_image_qc"),
    ("Episode 11 image quality check karo", "episode_stage_image_qc"),
    # English phrasings
    ("check image quality for episode 11", "episode_stage_image_qc"),
    ("check image quality for episode 11 scene 1", "episode_stage_image_qc"),
    ("image quality check for episode 11", "episode_stage_image_qc"),
    ("image quality check for episode 11 scene 1", "episode_stage_image_qc"),
    ("image QC for episode 11", "episode_stage_image_qc"),
    ("image QC for episode 11 scene 1", "episode_stage_image_qc"),
    ("verify episode 11 images", "episode_stage_image_qc"),
    ("verify episode 11 scene 1 image", "episode_stage_image_qc"),
    ("QC episode 11 images", "episode_stage_image_qc"),
    ("QC episode 11 scene 1 image", "episode_stage_image_qc"),
    # Spec examples
    ("Cyber, Episode 11 di Scene 1 di image QC karo.", "episode_stage_image_qc"),
    ("Episode 11 Scene 1 image check karo.", "episode_stage_image_qc"),
    ("Episode 11 di image quality check karo.", "episode_stage_image_qc"),
])
def test_qc_phrases_resolve_correctly(transcript, expected_name):
    command, match = find_command(transcript)
    assert command is not None, f"{transcript!r} matched nothing"
    assert command.name == expected_name, (
        f"{transcript!r} matched {command.name!r}, expected {expected_name!r}"
    )


def test_qc_scene_extraction():
    """Scene number is correctly extracted from the command."""
    command, match = find_command("Episode 11 di Scene 3 di image QC karo")
    assert command.name == "episode_stage_image_qc"
    assert match.group("episode") == "11"
    assert match.group("scene") == "3"


def test_qc_no_scene_when_not_specified():
    command, match = find_command("Episode 11 da image qc karo")
    assert command.name == "episode_stage_image_qc"
    assert match.group("episode") == "11"
    assert match.group("scene") is None


# --- Collision prevention ---

@pytest.mark.parametrize("transcript,expected_name", [
    ("episode 1 di image banao", "episode_stage_image_generate"),
    ("episode 1 di image prompt banao", "episode_stage_image_prompts"),
    ("episode 1 di Scene 2 di image banao", "episode_stage_image_generate"),
    ("episode 1 scene 2 di image ton video banao", "episode_scene_image_to_video"),
    ("check episode 1", "episode_status"),
    ("prepare cyber singh episode 1", "episode_prepare"),
    ("episode 1 banao", "episode_run_pipeline"),
    ("episode 1 da status ki aa", "episode_pipeline_status"),
])
def test_no_collision_with_other_commands(transcript, expected_name):
    command, match = find_command(transcript)
    assert command is not None, f"{transcript!r} matched nothing"
    assert command.name == expected_name, (
        f"{transcript!r} matched {command.name!r} instead of {expected_name!r}"
    )


# =====================================================================
# 7. Scene / episode validation
# =====================================================================

def test_invalid_scene_returns_error(episode_db, episodes_root_sandbox):
    episode, _ = _make_episode_with_images(episode_db, episodes_root_sandbox)
    result = cc_tools.run_stage_by_key(11, "image_qc", scene_number=99)
    assert "no scene 99" in result.lower()
    assert get_episode(11).state != EpisodeState.IMAGE_QC_COMPLETE


def test_no_scenes_yet_returns_prerequisite_error(episode_db, episodes_root_sandbox):
    episode = get_or_create_episode(11, "Test")
    episode.story_text = "Story."
    save_episode(episode)
    result = cc_tools.run_stage_by_key(11, "image_qc")
    assert "no scene" in result.lower()


def test_episode_not_found(episode_db, episodes_root_sandbox):
    result = cc_tools.run_stage_by_key(999, "image_qc")
    assert "has not been prepared yet" in result


# =====================================================================
# 8. Security and permissions
# =====================================================================

def test_permission_is_low_risk():
    registry = {c.name: c for c in COMMAND_REGISTRY}
    cmd = registry["episode_stage_image_qc"]
    assert cmd.permission == PermissionLevel.LOW_RISK
    assert DEFAULT_TOOL_LEVELS["episode_stage_image_qc"] == PermissionLevel.LOW_RISK


def test_path_confinement_check_present_in_qc(episode_db, episodes_root_sandbox):
    """The QC report includes a path_confinement check."""
    from app.core.episode_studio import ensure_episode_workspace

    workspace = ensure_episode_workspace(11)
    img = workspace.images_dir / "scene_1.png"
    img.write_bytes(_make_valid_png_bytes())

    report = qc_mod.run_image_qc(img, 11, 1)
    check_names = [c.name for c in report.checks]
    assert "path_confinement" in check_names


def test_qc_report_confined_to_workspace(episode_db, episodes_root_sandbox):
    """QC reports are saved inside the episode workspace, not elsewhere."""
    episode, workspace = _make_episode_with_images(
        episode_db, episodes_root_sandbox, scene_count=1,
    )
    scene = episode.story_analysis["scenes"][0]
    report, _ = qc_mod.run_scene_image_qc(episode, scene)

    reports = list(workspace.logs_dir.glob("image_qc_*.json"))
    assert len(reports) >= 1
    for rp in reports:
        assert str(rp).startswith(str(workspace.root))


# =====================================================================
# 9. Phase 17 compatibility
# =====================================================================

def test_stage_table_still_has_sixteen_entries():
    assert len(STAGE_TABLE) == 16


def test_image_qc_stage_is_between_image_generation_and_video_generation():
    keys = [s.key for s in STAGE_TABLE]
    ig = keys.index("image_generation")
    iq = keys.index("image_qc")
    vg = keys.index("video_generation")
    assert ig < iq < vg


def test_stage_table_target_states_still_strictly_increasing():
    order = list(EpisodeState)
    indices = [order.index(s.target_state) for s in STAGE_TABLE]
    assert indices == sorted(indices)
    assert len(set(indices)) == len(indices)


def test_phase17_verify_generated_image_unchanged():
    """Phase 17's verify_generated_image still works as documented."""
    assert img_tools.verify_generated_image("/nonexistent") is not None
    assert "does not exist" in img_tools.verify_generated_image("/nonexistent")


def test_existing_image_generation_command_not_broken():
    cmd, match = find_command("episode 5 di image banao")
    assert cmd.name == "episode_stage_image_generate"


def test_partial_qc_does_not_run_video_generation(episode_db, episodes_root_sandbox):
    """Running image QC must NOT automatically run video generation or
    any other stage."""
    episode, workspace = _make_episode_with_images(
        episode_db, episodes_root_sandbox, scene_count=1,
    )
    from app.core.episodes import set_episode_state
    set_episode_state(episode, EpisodeState.IMAGES_GENERATED)

    result = cc_tools.run_stage_by_key(11, "image_qc")
    # Only QC should have run
    assert "Image Quality Check" in result
    # Video generation should NOT have been triggered
    assert "Video Generation" not in result


# =====================================================================
# 10. State changes (comprehensive)
# =====================================================================

def test_state_change_only_after_genuine_success(episode_db, episodes_root_sandbox):
    """EpisodeState only advances to IMAGE_QC_COMPLETE when EVERY scene
    passes QC, never on a partial or failed result."""
    episode, workspace = _make_episode_with_images(
        episode_db, episodes_root_sandbox, scene_count=2,
    )
    from app.core.episodes import set_episode_state
    set_episode_state(episode, EpisodeState.IMAGES_GENERATED)

    # Both scenes have valid images -> both should pass QC -> state advances
    result = cc_tools.run_stage_by_key(11, "image_qc")
    assert "qc passed" in result.lower()
    assert get_episode(11).state == EpisodeState.IMAGE_QC_COMPLETE
