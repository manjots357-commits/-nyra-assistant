"""
Phase 20 tests: Video Quality Control (app/video/qc.py) -- deterministic
local QC checks on generated scene videos, Command Center integration (the
``video_qc`` stage), and the widened ``episode_stage_video_qc`` voice command.

Uses throwaway SQLite database and temporary episode workspaces in tmp_path.
Every test function name is prefixed with test_phase20_ to prevent any
duplicate test function name collision with other phases.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from app.ai.commands import COMMAND_REGISTRY, normalize
from app.ai.orchestrator import execute_command, find_command
import app.command_center.tools as cc_tools
from app.command_center.stages import STAGE_TABLE, get_stage
from app.core.config import settings
import app.core.database as database_mod
from app.core.episodes import (
    EpisodeState,
    get_episode,
    get_or_create_episode,
    save_episode,
)
import app.video.qc as qc_mod
from app.security.permissions import PermissionLevel


# =====================================================================
# Fixtures & Test Video Builders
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


def _make_valid_mp4_bytes(
    width: int = 1280,
    height: int = 720,
    duration_s: float = 5.0,
    timescale: int = 600,
    fps: int = 30,
) -> bytes:
    """Build a valid minimal MP4 file with moov/mvhd/trak/tkhd/mdia/hdlr/stts/mdat."""
    ftyp_data = b"isom\x00\x00\x02\x00isommp41"
    ftyp = struct.pack(">I", 8 + len(ftyp_data)) + b"ftyp" + ftyp_data

    dur_ticks = int(duration_s * timescale)
    mvhd_payload = b"\x00\x00\x00\x00" + b"\x00" * 8 + struct.pack(">II", timescale, dur_ticks) + b"\x00" * 80
    mvhd = struct.pack(">I", 8 + len(mvhd_payload)) + b"mvhd" + mvhd_payload

    tkhd_payload = b"\x00\x00\x00\x00" + b"\x00" * 72 + struct.pack(">II", width << 16, height << 16)
    tkhd = struct.pack(">I", 8 + len(tkhd_payload)) + b"tkhd" + tkhd_payload

    mdhd_payload = b"\x00\x00\x00\x00" + b"\x00" * 8 + struct.pack(">II", timescale, dur_ticks) + b"\x00" * 4
    mdhd = struct.pack(">I", 8 + len(mdhd_payload)) + b"mdhd" + mdhd_payload

    hdlr_payload = b"\x00\x00\x00\x00\x00\x00\x00\x00" + b"vide" + b"\x00" * 12
    hdlr = struct.pack(">I", 8 + len(hdlr_payload)) + b"hdlr" + hdlr_payload

    vmhd_payload = b"\x00\x00\x00\x01\x00\x00\x00\x00"
    vmhd = struct.pack(">I", 8 + len(vmhd_payload)) + b"vmhd" + vmhd_payload

    sample_delta = int(timescale / fps)
    stts_payload = b"\x00\x00\x00\x00\x00\x00\x00\x01" + struct.pack(">II", int(duration_s * fps), sample_delta)
    stts = struct.pack(">I", 8 + len(stts_payload)) + b"stts" + stts_payload

    stbl = struct.pack(">I", 8 + len(stts)) + b"stbl" + stts
    minf = struct.pack(">I", 8 + len(vmhd) + len(stbl)) + b"minf" + vmhd + stbl
    mdia = struct.pack(">I", 8 + len(mdhd) + len(hdlr) + len(minf)) + b"mdia" + mdhd + hdlr + minf
    trak = struct.pack(">I", 8 + len(tkhd) + len(mdia)) + b"trak" + tkhd + mdia
    moov = struct.pack(">I", 8 + len(mvhd) + len(trak)) + b"moov" + mvhd + trak

    dummy_data = b"\x00" * 2048
    mdat = struct.pack(">I", 8 + len(dummy_data)) + b"mdat" + dummy_data

    result = ftyp + moov + mdat
    assert len(result) > 1024
    return result


def _make_valid_avi_bytes(
    width: int = 1280,
    height: int = 720,
    duration_s: float = 4.0,
    fps: int = 25,
) -> bytes:
    """Build a minimal valid AVI with avih and vids stream header."""
    usec_per_frame = int(1_000_000 / fps)
    total_frames = int(duration_s * fps)
    avih_data = struct.pack(
        "<IIIIIIIIIIIIII",
        usec_per_frame, 0, 0, 0, total_frames, 0, 1, 0,
        width, height, 0, 0, 0, 0,
    )
    avih = b"avih" + struct.pack("<I", len(avih_data)) + avih_data
    strh_data = b"vids" + b"DUMY" + b"\x00" * 48
    strh = b"strh" + struct.pack("<I", len(strh_data)) + strh_data
    strl = b"LIST" + struct.pack("<I", 4 + len(strh)) + b"strl" + strh
    hdrl = b"LIST" + struct.pack("<I", 4 + len(avih) + len(strl)) + b"hdrl" + avih + strl
    dummy_movi = b"LIST" + struct.pack("<I", 4 + 1500) + b"movi" + (b"\x00" * 1500)
    avi_content = b"AVI " + hdrl + dummy_movi
    riff = b"RIFF" + struct.pack("<I", len(avi_content)) + avi_content
    assert len(riff) > 1024
    return riff


def _make_valid_webm_bytes() -> bytes:
    """Build a minimal WebM signature with padding."""
    return b"\x1a\x45\xdf\xa3" + b"webm" + (b"\x00" * 1500)


# =====================================================================
# 1. Low-Level Container Parsers
# =====================================================================

def test_phase20_parse_mp4_details_valid():
    raw = _make_valid_mp4_bytes(1920, 1080, duration_s=6.0, timescale=600, fps=30)
    details = qc_mod.parse_mp4_details(raw)
    assert details["has_video_track"] is True
    assert details["width"] == 1920
    assert details["height"] == 1080
    assert abs(details["duration"] - 6.0) < 0.01
    assert abs(details["fps"] - 30.0) < 0.1


def test_phase20_parse_mp4_details_version1():
    # Build MP4 with version 1 64-bit mvhd
    timescale = 1000
    duration_ticks = 8000
    mvhd_payload = b"\x01\x00\x00\x00" + b"\x00" * 16 + struct.pack(">IQ", timescale, duration_ticks) + b"\x00" * 80
    mvhd = struct.pack(">I", 8 + len(mvhd_payload)) + b"mvhd" + mvhd_payload
    moov = struct.pack(">I", 8 + len(mvhd)) + b"moov" + mvhd
    details = qc_mod.parse_mp4_details(moov)
    assert details["duration"] == 8.0


def test_phase20_parse_mp4_details_malformed():
    details = qc_mod.parse_mp4_details(b"not_an_mp4_file")
    assert details["has_video_track"] is False
    assert details["duration"] is None


def test_phase20_parse_avi_details_valid():
    raw = _make_valid_avi_bytes(1280, 720, duration_s=5.0, fps=25)
    details = qc_mod.parse_avi_details(raw)
    assert details["has_video_track"] is True
    assert details["width"] == 1280
    assert details["height"] == 720
    assert abs(details["duration"] - 5.0) < 0.05
    assert abs(details["fps"] - 25.0) < 0.1


def test_phase20_parse_avi_details_malformed():
    details = qc_mod.parse_avi_details(b"RIFF\x00\x00\x00\x00AVI ")
    assert details["duration"] is None
    assert details["has_video_track"] is False


def test_phase20_parse_webm_details_valid():
    raw = _make_valid_webm_bytes()
    details = qc_mod.parse_webm_details(raw)
    assert details["has_video_track"] is True


def test_phase20_inspect_video_file_missing(tmp_path):
    info = qc_mod.inspect_video_file(tmp_path / "missing.mp4")
    assert info["format"] is None
    assert "File read error" in info["error"]


def test_phase20_inspect_video_file_unrecognized(tmp_path):
    p = tmp_path / "text.mp4"
    p.write_bytes(b"HELLO WORLD NOT A VIDEO" * 100)
    info = qc_mod.inspect_video_file(p)
    assert info["format"] is None
    assert "Unrecognized video container" in info["error"]


# =====================================================================
# 2. Individual Deterministic Checks
# =====================================================================

def test_phase20_check_file_exists_valid(tmp_path):
    p = tmp_path / "test.mp4"
    p.write_bytes(b"data")
    chk = qc_mod._check_file_exists(p)
    assert chk.passed is True


def test_phase20_check_file_exists_missing(tmp_path):
    p = tmp_path / "absent.mp4"
    chk = qc_mod._check_file_exists(p)
    assert chk.passed is False
    assert "does not exist" in chk.detail


def test_phase20_check_file_readable_valid(tmp_path):
    p = tmp_path / "readable.mp4"
    p.write_bytes(b"data")
    assert qc_mod._check_file_readable(p).passed is True


def test_phase20_check_non_zero_size_valid(tmp_path):
    p = tmp_path / "non_zero.mp4"
    p.write_bytes(b"content")
    assert qc_mod._check_non_zero_size(p).passed is True


def test_phase20_check_non_zero_size_empty(tmp_path):
    p = tmp_path / "empty.mp4"
    p.write_bytes(b"")
    chk = qc_mod._check_non_zero_size(p)
    assert chk.passed is False
    assert "0 bytes" in chk.detail


def test_phase20_check_minimum_size_valid(tmp_path):
    p = tmp_path / "good_size.mp4"
    p.write_bytes(b"\x00" * 1500)
    assert qc_mod._check_minimum_size(p).passed is True


def test_phase20_check_minimum_size_too_small(tmp_path):
    p = tmp_path / "small.mp4"
    p.write_bytes(b"\x00" * 50)
    chk = qc_mod._check_minimum_size(p)
    assert chk.passed is False
    assert "below minimum" in chk.detail


def test_phase20_check_valid_container_all_supported():
    assert qc_mod._check_valid_container({"format": "MP4"}).passed is True
    assert qc_mod._check_valid_container({"format": "AVI"}).passed is True
    assert qc_mod._check_valid_container({"format": "WEBM"}).passed is True
    assert qc_mod._check_valid_container({"format": None}).passed is False
    assert qc_mod._check_valid_container({"format": "FLV"}).passed is False


def test_phase20_check_not_placeholder_valid(tmp_path):
    p = tmp_path / "clean.mp4"
    p.write_bytes(_make_valid_mp4_bytes())
    assert qc_mod._check_not_placeholder(p).passed is True


def test_phase20_check_not_placeholder_html(tmp_path):
    p = tmp_path / "fake.mp4"
    p.write_bytes(b"<html><body>500 Internal Server Error</body></html>" + (b"\x00" * 1024))
    chk = qc_mod._check_not_placeholder(p)
    assert chk.passed is False
    assert "placeholder detected" in chk.detail


def test_phase20_check_video_stream_present():
    assert qc_mod._check_video_stream({"has_video_track": True}).passed is True
    chk = qc_mod._check_video_stream({"has_video_track": False})
    assert chk.passed is False
    assert "No video stream" in chk.detail


def test_phase20_check_resolution():
    assert qc_mod._check_resolution({"width": 1280, "height": 720}).passed is True
    # unmetered accepted
    assert qc_mod._check_resolution({"width": None, "height": None}).passed is True
    # below min
    chk_small = qc_mod._check_resolution({"width": 120, "height": 120})
    assert chk_small.passed is False
    assert "below minimum" in chk_small.detail
    # above max
    chk_huge = qc_mod._check_resolution({"width": 20000, "height": 1080})
    assert chk_huge.passed is False
    assert "exceeds maximum" in chk_huge.detail


def test_phase20_check_duration():
    assert qc_mod._check_duration({"duration": 5.0}).passed is True
    assert qc_mod._check_duration({"duration": None}).passed is True
    chk = qc_mod._check_duration({"duration": -1.0})
    assert chk.passed is False
    assert "Invalid duration" in chk.detail


def test_phase20_check_fps():
    assert qc_mod._check_fps({"fps": 30.0}).passed is True
    assert qc_mod._check_fps({"fps": None}).passed is True
    chk = qc_mod._check_fps({"fps": 0.0})
    assert chk.passed is False
    chk2 = qc_mod._check_fps({"fps": 500.0})
    assert chk2.passed is False


def test_phase20_check_path_confinement_valid(episode_db, episodes_root_sandbox):
    from app.core.episode_studio import ensure_episode_workspace

    ws = ensure_episode_workspace(11)
    vid_file = ws.videos_dir / "scene_1.mp4"
    vid_file.write_bytes(_make_valid_mp4_bytes())
    chk = qc_mod._check_path_confinement(vid_file, 11)
    assert chk.passed is True


def test_phase20_check_path_confinement_outside(episode_db, episodes_root_sandbox, tmp_path):
    rogue_file = tmp_path / "rogue.mp4"
    rogue_file.write_bytes(_make_valid_mp4_bytes())
    chk = qc_mod._check_path_confinement(rogue_file, 11)
    assert chk.passed is False
    assert "not inside episode" in chk.detail


def test_phase20_check_scene_metadata():
    assert qc_mod._check_scene_metadata({"generated_video_path": "foo.mp4"}, 1).passed is True
    assert qc_mod._check_scene_metadata({}, 1).passed is False


def test_phase20_check_source_image_relationship(tmp_path):
    img = tmp_path / "scene_1.png"
    img.write_bytes(b"\x00" * 2000)
    # Valid
    scene = {"generated_image_path": str(img), "image_qc_status": "QC_PASSED"}
    assert qc_mod._check_source_image(scene, 1).passed is True

    # Missing path
    assert qc_mod._check_source_image({}, 1).passed is False

    # Image QC not passed
    scene_unpassed = {"generated_image_path": str(img), "image_qc_status": "PENDING"}
    chk_unpassed = qc_mod._check_source_image(scene_unpassed, 1)
    assert chk_unpassed.passed is False
    assert "has not passed Image QC" in chk_unpassed.detail

    # Image file missing on disk
    scene_missing = {"generated_image_path": str(tmp_path / "absent.png"), "image_qc_status": "QC_PASSED"}
    chk_missing = qc_mod._check_source_image(scene_missing, 1)
    assert chk_missing.passed is False
    assert "missing on disk" in chk_missing.detail


def test_phase20_check_script_duration_match():
    scene = {"estimated_duration_seconds": 5.0}
    assert qc_mod._check_script_duration_match(scene, 5.2).passed is True
    assert qc_mod._check_script_duration_match(scene, None).passed is True
    # Too short
    chk_short = qc_mod._check_script_duration_match(scene, 0.1)
    assert chk_short.passed is False
    # Excessively long
    chk_long = qc_mod._check_script_duration_match(scene, 60.0)
    assert chk_long.passed is False


def test_phase20_visual_checks_honestly_report_not_implemented():
    v1 = qc_mod._check_visual_quality()
    assert v1.passed is False
    assert v1.category == "visual"
    assert "NOT_IMPLEMENTED" in v1.detail

    v2 = qc_mod._check_character_motion_consistency()
    assert v2.passed is False
    assert v2.category == "visual"
    assert "NOT_IMPLEMENTED" in v2.detail


# =====================================================================
# 3. Full QC Execution & Integrity
# =====================================================================

def test_phase20_full_qc_valid_mp4(episode_db, episodes_root_sandbox, tmp_path):
    from app.core.episode_studio import ensure_episode_workspace

    ws = ensure_episode_workspace(11)
    vid_file = ws.videos_dir / "scene_1.mp4"
    vid_file.write_bytes(_make_valid_mp4_bytes(1920, 1080, 5.0, 600, 30))

    img_file = ws.images_dir / "scene_1.png"
    img_file.write_bytes(b"\x00" * 2000)

    scene = {
        "scene_number": 1,
        "generated_video_path": str(vid_file),
        "generated_image_path": str(img_file),
        "image_qc_status": "QC_PASSED",
        "estimated_duration_seconds": 5.0,
    }

    report = qc_mod.run_video_qc(vid_file, 11, scene_number=1, scene=scene)
    assert report.passed is True
    assert report.width == 1920
    assert report.height == 1080
    assert report.duration == 5.0
    assert report.fps == 30.0
    assert len(report.failed_checks) == 2  # exactly the 2 honest visual checks
    assert all(c.category == "visual" for c in report.failed_checks)
    assert "Video QC passed" in report.summary()


def test_phase20_full_qc_valid_avi(episode_db, episodes_root_sandbox):
    from app.core.episode_studio import ensure_episode_workspace

    ws = ensure_episode_workspace(11)
    vid_file = ws.videos_dir / "scene_2.avi"
    vid_file.write_bytes(_make_valid_avi_bytes(1280, 720, 4.0, 25))

    report = qc_mod.run_video_qc(vid_file, 11, scene_number=2)
    assert report.passed is True
    assert report.width == 1280
    assert report.height == 720
    assert abs(report.duration - 4.0) < 0.05


def test_phase20_full_qc_missing_file():
    report = qc_mod.run_video_qc("nonexistent.mp4", 11)
    assert report.passed is False
    assert len(report.checks) == 1
    assert report.checks[0].name == "file_exists"


def test_phase20_full_qc_zero_byte(episode_db, episodes_root_sandbox):
    from app.core.episode_studio import ensure_episode_workspace

    ws = ensure_episode_workspace(11)
    vid_file = ws.videos_dir / "scene_1.mp4"
    vid_file.write_bytes(b"")

    report = qc_mod.run_video_qc(vid_file, 11)
    assert report.passed is False
    assert any(c.name == "non_zero_size" and not c.passed for c in report.checks)


def test_phase20_full_qc_placeholder_fails(episode_db, episodes_root_sandbox):
    from app.core.episode_studio import ensure_episode_workspace

    ws = ensure_episode_workspace(11)
    vid_file = ws.videos_dir / "scene_1.mp4"
    vid_file.write_bytes(b"placeholder content" + (b"\x00" * 2000))

    report = qc_mod.run_video_qc(vid_file, 11)
    assert report.passed is False
    assert any(c.name == "not_placeholder" and not c.passed for c in report.checks)


def test_phase20_qc_does_not_modify_video_file(episode_db, episodes_root_sandbox):
    from app.core.episode_studio import ensure_episode_workspace

    ws = ensure_episode_workspace(11)
    vid_file = ws.videos_dir / "scene_1.mp4"
    vid_bytes = _make_valid_mp4_bytes()
    vid_file.write_bytes(vid_bytes)
    before_hash = hashlib.sha256(vid_file.read_bytes()).hexdigest()

    report = qc_mod.run_video_qc(vid_file, 11)
    after_hash = hashlib.sha256(vid_file.read_bytes()).hexdigest()
    assert before_hash == after_hash


def test_phase20_qc_report_to_dict():
    report = qc_mod.VideoQCReport(
        episode_number=11,
        scene_number=1,
        video_path="video.mp4",
        passed=True,
        checks=[qc_mod.VideoQCCheck("file_exists", True, "ok")],
        duration=5.0,
        width=1280,
        height=720,
        fps=30.0,
    )
    d = report.to_dict()
    assert d["episode_number"] == 11
    assert d["passed"] is True
    assert d["duration"] == 5.0
    assert len(d["checks"]) == 1


def test_phase20_save_qc_report_to_workspace(episode_db, episodes_root_sandbox):
    from app.core.episode_studio import ensure_episode_workspace

    ws = ensure_episode_workspace(11)
    report = qc_mod.VideoQCReport(
        episode_number=11,
        scene_number=1,
        video_path=str(ws.videos_dir / "scene_1.mp4"),
        passed=True,
    )
    saved_path = qc_mod.save_video_qc_report(report)
    assert saved_path is not None
    p = Path(saved_path)
    assert p.is_file()
    assert p.parent == ws.logs_dir
    data = json.loads(p.read_text(encoding="utf-8"))
    assert data["episode_number"] == 11


def test_phase20_save_qc_report_no_workspace(episodes_root_sandbox):
    report = qc_mod.VideoQCReport(episode_number=999, scene_number=1, video_path="v.mp4", passed=False)
    assert qc_mod.save_video_qc_report(report) is None


# =====================================================================
# 4. Command Center Stage Integration
# =====================================================================

def test_phase20_video_qc_stage_is_implemented():
    stage = get_stage("video_qc")
    assert stage is not None
    assert stage.implemented is True
    assert stage.target_state == EpisodeState.VIDEO_QC_COMPLETE


def test_phase20_run_video_qc_stage_no_scenes(episode_db, episodes_root_sandbox):
    ep = get_or_create_episode(11)
    res = cc_tools.run_stage_by_key(11, "video_qc")
    assert "No scenes exist yet" in res


def test_phase20_run_video_qc_stage_no_generated_videos(episode_db, episodes_root_sandbox):
    ep = get_or_create_episode(11)
    ep.story_analysis = {"scenes": [{"scene_number": 1, "description": "Intro"}]}
    save_episode(ep)
    res = cc_tools.run_stage_by_key(11, "video_qc")
    assert "No scenes have generated videos yet" in res


def test_phase20_run_video_qc_stage_single_scene_passes(episode_db, episodes_root_sandbox):
    from app.core.episode_studio import ensure_episode_workspace

    ep = get_or_create_episode(11)
    ep.state = EpisodeState.VIDEOS_GENERATED
    ws = ensure_episode_workspace(11)

    vid = ws.videos_dir / "scene_1.mp4"
    vid.write_bytes(_make_valid_mp4_bytes())
    img = ws.images_dir / "scene_1.png"
    img.write_bytes(b"\x00" * 2000)

    ep.story_analysis = {
        "scenes": [
            {
                "scene_number": 1,
                "generated_video_path": str(vid),
                "generated_image_path": str(img),
                "image_qc_status": "QC_PASSED",
                "estimated_duration_seconds": 5.0,
            },
            {
                "scene_number": 2,
                "description": "Scene 2 without video yet",
            },
        ]
    }
    save_episode(ep)

    res = cc_tools.run_stage_by_key(11, "video_qc", scene_number=1)
    assert "Video QC passed for scene(s) [1]" in res

    updated = get_episode(11)
    # Scene 1 got marked QC_PASSED
    assert updated.story_analysis["scenes"][0]["video_qc_status"] == "QC_PASSED"
    # State must NOT advance to VIDEO_QC_COMPLETE because scene 2 is not done
    assert updated.state == EpisodeState.VIDEOS_GENERATED


def test_phase20_run_video_qc_stage_all_scenes_pass_advances_state(episode_db, episodes_root_sandbox):
    from app.core.episode_studio import ensure_episode_workspace

    ep = get_or_create_episode(11)
    ep.state = EpisodeState.VIDEOS_GENERATED
    ws = ensure_episode_workspace(11)

    vid1 = ws.videos_dir / "scene_1.mp4"
    vid1.write_bytes(_make_valid_mp4_bytes())
    img1 = ws.images_dir / "scene_1.png"
    img1.write_bytes(b"\x00" * 2000)

    vid2 = ws.videos_dir / "scene_2.mp4"
    vid2.write_bytes(_make_valid_mp4_bytes())
    img2 = ws.images_dir / "scene_2.png"
    img2.write_bytes(b"\x00" * 2000)

    ep.story_analysis = {
        "scenes": [
            {
                "scene_number": 1,
                "generated_video_path": str(vid1),
                "generated_image_path": str(img1),
                "image_qc_status": "QC_PASSED",
                "estimated_duration_seconds": 5.0,
            },
            {
                "scene_number": 2,
                "generated_video_path": str(vid2),
                "generated_image_path": str(img2),
                "image_qc_status": "QC_PASSED",
                "estimated_duration_seconds": 5.0,
            },
        ]
    }
    save_episode(ep)

    res = cc_tools.run_stage_by_key(11, "video_qc")
    assert "Video QC passed for scene(s) [1, 2]. All scenes verified." in res

    updated = get_episode(11)
    assert updated.state == EpisodeState.VIDEO_QC_COMPLETE
    assert updated.story_analysis["scenes"][0]["video_qc_status"] == "QC_PASSED"
    assert updated.story_analysis["scenes"][1]["video_qc_status"] == "QC_PASSED"


def test_phase20_state_not_advanced_on_qc_failure(episode_db, episodes_root_sandbox):
    from app.core.episode_studio import ensure_episode_workspace

    ep = get_or_create_episode(11)
    ep.state = EpisodeState.VIDEOS_GENERATED
    ws = ensure_episode_workspace(11)

    # Empty 0-byte video fails QC
    vid = ws.videos_dir / "scene_1.mp4"
    vid.write_bytes(b"")

    ep.story_analysis = {
        "scenes": [
            {
                "scene_number": 1,
                "generated_video_path": str(vid),
            }
        ]
    }
    save_episode(ep)

    res = cc_tools.run_stage_by_key(11, "video_qc", scene_number=1)
    assert "Video QC failed" in res

    updated = get_episode(11)
    assert updated.state == EpisodeState.VIDEOS_GENERATED
    assert "video_qc_status" not in updated.story_analysis["scenes"][0]


# =====================================================================
# 5. Voice Command & Orchestration Matching
# =====================================================================

@pytest.mark.parametrize(
    "transcript,expected_episode,expected_scene",
    [
        ("Cyber, Episode 11 di Scene 1 di video QC karo.", 11, 1),
        ("Episode 11 Scene 1 video check karo.", 11, 1),
        ("Episode 11 di video quality check karo.", 11, None),
        ("Verify Episode 11 video.", 11, None),
        ("Verify Episode 11 Scene 1 video.", 11, 1),
        ("episode 1 da video qc karo", 1, None),
        ("Cyber, Episode 11 di video QC karo.", 11, None),
        ("check video quality for episode 11", 11, None),
        ("video QC for episode 11 scene 1", 11, 1),
        ("Episode 11 video check karo", 11, None),
        ("Episode 11 Scene 1 di video quality check karo", 11, 1),
        ("Episode 9 da video verify karo.", 9, None),
        ("Verify Episode 9 Scene 1 video.", 9, 1),
    ],
)
def test_phase20_command_patterns_match_and_extract(transcript, expected_episode, expected_scene):
    cmd, match = find_command(transcript)
    assert cmd is not None
    assert cmd.name == "episode_stage_video_qc"
    assert int(match.group("episode")) == expected_episode
    scene_raw = match.groupdict().get("scene")
    actual_scene = int(scene_raw) if scene_raw else None
    assert actual_scene == expected_scene


def test_phase20_ambiguous_video_qc_fails_closed_without_context():
    """'is video di qc karo' without session context must fail closed."""
    from app.knowledge.session import reset_session_context
    reset_session_context()
    cmd, match = find_command("is video di qc karo")
    assert cmd is not None
    assert cmd.name == "episode_stage_video_qc"
    res = execute_command("is video di qc karo")
    assert res.ok is True
    assert "Which episode and scene" in res.response


def test_phase20_this_video_resolves_from_session_context(episode_db, episodes_root_sandbox):
    """'Is video di QC karo' with active session context resolves unambiguously."""
    from app.knowledge.session import get_session_context, reset_session_context
    from app.core.episode_studio import ensure_episode_workspace

    reset_session_context()
    ep = get_or_create_episode(9)
    ep.state = EpisodeState.VIDEOS_GENERATED
    ws = ensure_episode_workspace(9)
    vid = ws.videos_dir / "scene_1.mp4"
    vid.write_bytes(_make_valid_mp4_bytes())
    img = ws.images_dir / "scene_1.png"
    img.write_bytes(b"\x00" * 2000)

    ep.story_analysis = {
        "scenes": [
            {
                "scene_number": 1,
                "generated_video_path": str(vid),
                "generated_image_path": str(img),
                "image_qc_status": "QC_PASSED",
                "estimated_duration_seconds": 5.0,
            }
        ]
    }
    save_episode(ep)

    # Set active scene in session context
    get_session_context().set_active_scene(9, 1, video_path=str(vid))

    cmd, match = find_command("Is video di QC karo.")
    assert cmd is not None
    assert cmd.name == "episode_stage_video_qc"

    res = execute_command("Is video di QC karo.")
    assert res.ok is True
    assert "Video QC passed" in res.response

    reset_session_context()


def test_phase20_ambiguous_multiple_videos_asks_which_scene(episode_db, episodes_root_sandbox):
    """When active episode has multiple scenes with videos and no active scene, ask which scene."""
    from app.knowledge.session import get_session_context, reset_session_context
    from app.core.episode_studio import ensure_episode_workspace

    reset_session_context()
    ep = get_or_create_episode(9)
    ws = ensure_episode_workspace(9)
    vid1 = ws.videos_dir / "scene_1.mp4"
    vid1.write_bytes(_make_valid_mp4_bytes())
    vid2 = ws.videos_dir / "scene_2.mp4"
    vid2.write_bytes(_make_valid_mp4_bytes())

    ep.story_analysis = {
        "scenes": [
            {"scene_number": 1, "generated_video_path": str(vid1)},
            {"scene_number": 2, "generated_video_path": str(vid2)},
        ]
    }
    save_episode(ep)

    get_session_context().set_active_episode(9)

    res = execute_command("Is video di QC karo.")
    assert res.ok is True
    assert "Multiple videos found for Episode 9" in res.response

    reset_session_context()


def test_phase20_no_collision_with_other_commands():
    """Verify video QC commands never misfire as generation, prompt, or Resolve."""
    cmd_gen, _ = find_command("episode 11 di video banao")
    assert cmd_gen.name == "episode_stage_video_generate"

    cmd_img_qc, _ = find_command("episode 11 di image qc karo")
    assert cmd_img_qc.name == "episode_stage_image_qc"

    cmd_davinci, _ = find_command("episode 11 nu davinci ch edit karo")
    assert cmd_davinci.name == "episode_stage_davinci"

    cmd_img2vid, _ = find_command("episode 11 di scene 1 ton video banao")
    assert cmd_img2vid.name == "episode_scene_image_to_video"


def test_phase20_command_permission_is_low_risk():
    cmd, _ = find_command("episode 11 da video qc karo")
    assert cmd.permission == PermissionLevel.LOW_RISK


def test_phase20_end_to_end_execute_command(episode_db, episodes_root_sandbox):
    from app.core.episode_studio import ensure_episode_workspace

    ep = get_or_create_episode(11)
    ep.state = EpisodeState.VIDEOS_GENERATED
    ws = ensure_episode_workspace(11)

    vid = ws.videos_dir / "scene_1.mp4"
    vid.write_bytes(_make_valid_mp4_bytes())
    img = ws.images_dir / "scene_1.png"
    img.write_bytes(b"\x00" * 2000)

    ep.story_analysis = {
        "scenes": [
            {
                "scene_number": 1,
                "generated_video_path": str(vid),
                "generated_image_path": str(img),
                "image_qc_status": "QC_PASSED",
                "estimated_duration_seconds": 5.0,
            }
        ]
    }
    save_episode(ep)

    res = execute_command("Cyber, Episode 11 di Scene 1 di video QC karo.")
    assert res.ok is True
    assert "Video QC passed" in res.response
    assert "All scenes verified" in res.response

    updated = get_episode(11)
    assert updated.state == EpisodeState.VIDEO_QC_COMPLETE
