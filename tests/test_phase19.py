"""
Phase 19 tests: Video Generation (app/video/tools.py) -- motion prompt
construction, video container sniffing and validation, provider abstraction
(NullVideoGenerator / mocked VideoGenerator), source image QC gating,
Episode Studio output placement, Command Center integration (the
`video_generation` stage), and voice commands.

Uses a temporary SQLite database (tmp_path) and temporary files (never real API
credentials, never real AI video provider calls, never touching DaVinci Resolve).
"""
from __future__ import annotations

import dataclasses
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.ai.commands import COMMAND_REGISTRY  # noqa: E402
from app.ai.orchestrator import find_command  # noqa: E402
import app.command_center.tools as cc_tools  # noqa: E402
from app.command_center.stages import STAGE_TABLE, get_stage  # noqa: E402
from app.core.config import settings  # noqa: E402
import app.core.database as database_mod  # noqa: E402
from app.core.episodes import (  # noqa: E402
    EpisodeState,
    get_episode,
    get_or_create_episode,
    save_episode,
    set_episode_state,
)
from app.core.providers import ProviderResult  # noqa: E402
from app.security.permissions import DEFAULT_TOOL_LEVELS, PermissionLevel  # noqa: E402
import app.video.tools as vid_tools  # noqa: E402


# =====================================================================
# Fixtures & Mock Video Generators
# =====================================================================

@pytest.fixture
def episode_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_cyber_ai.db"
    monkeypatch.setattr(database_mod, "DB_PATH", db_path)
    database_mod.init_db()
    return db_path


@pytest.fixture
def episodes_root_sandbox(tmp_path, monkeypatch):
    """Points episodes_root() at a temporary directory."""
    import app.core.episode_studio as studio_mod

    root = tmp_path / "episodes_root"
    fake_settings = dataclasses.replace(settings, episodes_root=str(root))
    monkeypatch.setattr(studio_mod, "settings", fake_settings)
    return root


@pytest.fixture(autouse=True)
def _no_real_notifications(monkeypatch):
    import app.notifications.tools as notifications_mod
    monkeypatch.setattr(notifications_mod, "notify", lambda event, detail="": True)


@pytest.fixture(autouse=True)
def _reset_video_provider():
    """Ensure tests run with NullVideoGenerator unless explicitly mocked."""
    vid_tools.set_video_provider(vid_tools.NullVideoGenerator())
    yield
    vid_tools.set_video_provider(vid_tools.NullVideoGenerator())


def _make_valid_mp4_bytes(timescale: int = 1000, duration: int = 5000) -> bytes:
    """
    Constructs a structurally valid MP4 byte sequence with an ftyp box,
    a moov->mvhd box with valid timescale/duration, and mdat payload.
    Total size > 1024 bytes to satisfy minimum video size requirements.
    """
    ftyp_data = b"isom\x00\x00\x02\x00isomiso2mp41"
    ftyp = struct.pack(">I", len(ftyp_data) + 8) + b"ftyp" + ftyp_data

    mvhd_data = (
        b"\x00\x00\x00\x00"  # version 0
        + b"\x00" * 8        # creation/modification time
        + struct.pack(">II", timescale, duration)
        + b"\x00" * 80       # matrix, reserved, next_track_id
    )
    mvhd = struct.pack(">I", len(mvhd_data) + 8) + b"mvhd" + mvhd_data
    moov = struct.pack(">I", len(mvhd) + 8) + b"moov" + mvhd
    mdat_payload = b"\x00" * 1024
    mdat = struct.pack(">I", len(mdat_payload) + 8) + b"mdat" + mdat_payload
    return ftyp + moov + mdat


def _make_valid_webm_bytes() -> bytes:
    """Minimal WebM header bytes padded past 1024 bytes."""
    header = b"\x1a\x45\xdf\xa3" + b"\x00" * 1050
    return header


def _make_valid_avi_bytes() -> bytes:
    """Minimal AVI RIFF header bytes padded past 1024 bytes."""
    header = b"RIFF" + struct.pack("<I", 1200) + b"AVI " + b"\x00" * 1100
    return header


class _MockSuccessfulVideoGenerator(vid_tools.VideoGenerator):
    """Mock provider that writes a valid MP4 file and reports SUCCESS."""
    def __init__(self, duration_seconds: float = 5.0):
        self.duration_seconds = duration_seconds
        self.calls = []

    def is_configured(self) -> bool:
        return True

    def generate_video(
        self,
        prompt: str,
        image_path: Path,
        output_path: Path,
        duration_seconds: float = 5.0,
    ) -> ProviderResult:
        self.calls.append({
            "prompt": prompt,
            "image_path": image_path,
            "output_path": output_path,
            "duration": duration_seconds,
        })
        output_path.parent.mkdir(parents=True, exist_ok=True)
        ms = int(duration_seconds * 1000)
        output_path.write_bytes(_make_valid_mp4_bytes(timescale=1000, duration=ms))
        return ProviderResult(
            status="SUCCESS",
            message=f"Mock video generated ({duration_seconds}s).",
            data={"output_path": str(output_path)},
        )


class _MockFailingVideoGenerator(vid_tools.VideoGenerator):
    """Mock provider that reports failure without writing files."""
    def __init__(self, error_message: str = "Provider API timeout"):
        self.error_message = error_message

    def is_configured(self) -> bool:
        return True

    def generate_video(
        self,
        prompt: str,
        image_path: Path,
        output_path: Path,
        duration_seconds: float = 5.0,
    ) -> ProviderResult:
        return ProviderResult(status="ERROR", message=self.error_message)


def _setup_episode_with_qc_images(
    episode_db,
    episodes_root_sandbox,
    episode_number: int = 11,
    scene_count: int = 2,
    qc_passed: bool = True,
    create_image_files: bool = True,
) -> tuple:
    """Helper to set up an episode with story analysis and images in the workspace."""
    from app.core.episode_studio import ensure_episode_workspace

    episode = get_or_create_episode(episode_number, f"Episode {episode_number}")
    episode.story_text = "Cyber Singh defends the digital frontier."
    set_episode_state(episode, EpisodeState.IMAGE_QC_COMPLETE)

    workspace = ensure_episode_workspace(episode_number)
    scenes = []

    # Make a simple PNG header for test images
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 2000

    for i in range(1, scene_count + 1):
        img_file = workspace.images_dir / f"scene_{i}.png"
        if create_image_files:
            img_file.write_bytes(png_bytes)

        scene = {
            "scene_number": i,
            "description": f"Cyber Singh charges into battle in scene {i}.",
            "visual_direction": "Epic wide shot with dynamic lighting.",
            "image_prompt": f"Heroic Cyber Singh standing tall, scene {i}",
            "video_prompt": f"Camera tracks forward smoothly as Cyber Singh activates shield, scene {i}",
            "estimated_duration_seconds": 4.5,
            "generated_image_path": str(img_file) if create_image_files else "",
            "image_status": "IMAGE_GENERATED" if create_image_files else "",
            "image_qc_status": "QC_PASSED" if qc_passed else "QC_FAILED",
        }
        scenes.append(scene)

    episode.story_analysis = {"scenes": scenes}
    save_episode(episode)
    return get_episode(episode_number), workspace


# =====================================================================
# 1. Format Sniffing & Duration Parsing
# =====================================================================

def test_sniff_format_mp4():
    data = b"\x00\x00\x00\x18ftypisom" + b"\x00" * 32
    assert vid_tools._sniff_video_format(data) == "MP4"


def test_sniff_format_webm():
    data = b"\x1a\x45\xdf\xa3" + b"\x00" * 32
    assert vid_tools._sniff_video_format(data) == "WEBM"


def test_sniff_format_avi():
    data = b"RIFF\x00\x04\x00\x00AVI " + b"\x00" * 32
    assert vid_tools._sniff_video_format(data) == "AVI"


def test_sniff_format_unknown():
    assert vid_tools._sniff_video_format(b"NOT A VIDEO") is None
    assert vid_tools._sniff_video_format(b"") is None


def test_parse_mp4_duration_valid():
    data = _make_valid_mp4_bytes(timescale=1000, duration=4500)
    duration = vid_tools.parse_mp4_duration(data)
    assert duration == 4.5


def test_parse_mp4_duration_truncated():
    assert vid_tools.parse_mp4_duration(b"") is None
    assert vid_tools.parse_mp4_duration(b"short") is None


# =====================================================================
# 2. Output Video Verification
# =====================================================================

def test_verify_generated_video_success(tmp_path):
    video = tmp_path / "scene_1.mp4"
    video.write_bytes(_make_valid_mp4_bytes())
    assert vid_tools.verify_generated_video(video) is None


def test_verify_generated_video_missing(tmp_path):
    problem = vid_tools.verify_generated_video(tmp_path / "nonexistent.mp4")
    assert problem is not None
    assert "does not exist" in problem


def test_verify_generated_video_zero_byte(tmp_path):
    video = tmp_path / "scene_1.mp4"
    video.write_bytes(b"")
    problem = vid_tools.verify_generated_video(video)
    assert problem is not None
    assert "empty (0 bytes)" in problem


def test_verify_generated_video_below_minimum_size(tmp_path):
    video = tmp_path / "scene_1.mp4"
    video.write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\x00" * 64)  # ~88 bytes
    problem = vid_tools.verify_generated_video(video)
    assert problem is not None
    assert "below minimum" in problem


def test_verify_generated_video_placeholder_detected(tmp_path):
    video = tmp_path / "scene_1.mp4"
    # Over 1024 bytes but has HTML/placeholder header
    video.write_bytes(b"<html>error: could not generate video</html>" + b"\x00" * 1024)
    problem = vid_tools.verify_generated_video(video)
    assert problem is not None
    assert "placeholder detected" in problem


def test_verify_generated_video_unrecognized_format(tmp_path):
    video = tmp_path / "scene_1.mp4"
    video.write_bytes(b"RANDOM_JUNK_DATA" * 100)
    problem = vid_tools.verify_generated_video(video)
    assert problem is not None
    assert "not have a recognized video signature" in problem


def test_verify_generated_video_path_confinement(episode_db, episodes_root_sandbox, tmp_path):
    outside_video = tmp_path / "scene_1.mp4"
    outside_video.write_bytes(_make_valid_mp4_bytes())
    problem = vid_tools.verify_generated_video(outside_video, expected_episode=11)
    assert problem is not None
    assert "not confined inside episode 11" in problem


def test_verify_generated_video_scene_mismatch(tmp_path):
    video = tmp_path / "scene_2.mp4"
    video.write_bytes(_make_valid_mp4_bytes())
    problem = vid_tools.verify_generated_video(video, expected_scene=1)
    assert problem is not None
    assert "does not match expected scene" in problem


# =====================================================================
# 3. Source Image QC Gating
# =====================================================================

def test_validate_source_image_no_image_path(episode_db):
    episode = get_or_create_episode(1, "Test")
    scene = {"scene_number": 1}
    problem = vid_tools.validate_source_image_for_video(episode, scene)
    assert problem is not None
    assert "no generated image" in problem


def test_validate_source_image_qc_not_passed(episode_db, tmp_path):
    episode = get_or_create_episode(1, "Test")
    img = tmp_path / "scene_1.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 2000)
    scene = {"scene_number": 1, "generated_image_path": str(img), "image_qc_status": "QC_FAILED"}
    problem = vid_tools.validate_source_image_for_video(episode, scene)
    assert problem is not None
    assert "not passed Quality Control" in problem


def test_validate_source_image_missing_file_on_disk(episode_db):
    episode = get_or_create_episode(1, "Test")
    scene = {"scene_number": 1, "generated_image_path": "/missing/file.png", "image_qc_status": "QC_PASSED"}
    problem = vid_tools.validate_source_image_for_video(episode, scene)
    assert problem is not None
    assert "missing on disk" in problem


def test_validate_source_image_valid(episode_db, tmp_path):
    episode = get_or_create_episode(1, "Test")
    img = tmp_path / "scene_1.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 2000)
    scene = {"scene_number": 1, "generated_image_path": str(img), "image_qc_status": "QC_PASSED"}
    problem = vid_tools.validate_source_image_for_video(episode, scene)
    assert problem is None


# =====================================================================
# 4. Motion Prompt Construction
# =====================================================================

def test_build_scene_motion_prompt_uses_scene_data(episode_db):
    episode = get_or_create_episode(11, "Battle for Cyber City")
    scene = {
        "scene_number": 1,
        "description": "Cyber Singh enters the breach.",
        "visual_direction": "Volumetric fog, blue cyber glow.",
        "video_prompt": "Slow tracking shot from low angle as cape flows in wind.",
        "estimated_duration_seconds": 6.0,
    }
    prompt = vid_tools.build_scene_motion_prompt(episode, scene)
    assert "Cyber Singh" in prompt
    assert "Cyber Singh enters the breach" in prompt
    assert "Slow tracking shot" in prompt
    assert "6.0 seconds" in prompt
    assert "Battle for Cyber City" in prompt


def test_build_scene_motion_prompt_empty_when_no_content(episode_db):
    episode = get_or_create_episode(11, "")
    scene = {"scene_number": 1}
    assert vid_tools.build_scene_motion_prompt(episode, scene) == ""


# =====================================================================
# 5. Provider Behavior & NullVideoGenerator
# =====================================================================

def test_null_provider_unconfigured(monkeypatch):
    fake = dataclasses.replace(settings, video_provider="", video_api_key="")
    monkeypatch.setattr(vid_tools, "settings", fake)
    provider = vid_tools.NullVideoGenerator()
    assert not provider.is_configured()

    res = provider.generate_video("prompt", Path("dummy.png"), Path("dummy.mp4"))
    assert res.status == "PROVIDER_NOT_CONFIGURED"
    assert "not configured" in res.message


def test_null_provider_configured_not_implemented(monkeypatch):
    fake = dataclasses.replace(settings, video_provider="runway", video_api_key="secret-key")
    monkeypatch.setattr(vid_tools, "settings", fake)
    provider = vid_tools.NullVideoGenerator()
    assert provider.is_configured()

    res = provider.generate_video("prompt", Path("dummy.png"), Path("dummy.mp4"))
    assert res.status == "NOT_IMPLEMENTED"
    assert "runway" in res.message


def test_null_provider_never_writes_file(tmp_path):
    provider = vid_tools.NullVideoGenerator()
    dest = tmp_path / "out.mp4"
    provider.generate_video("prompt", Path("dummy.png"), dest)
    assert not dest.exists()


# =====================================================================
# 6. Scene Video Generation & Output Validation
# =====================================================================

def test_generate_scene_video_success(episode_db, episodes_root_sandbox):
    episode, workspace = _setup_episode_with_qc_images(episode_db, episodes_root_sandbox)
    scene = episode.story_analysis["scenes"][0]

    mock_gen = _MockSuccessfulVideoGenerator(duration_seconds=4.5)
    vid_tools.set_video_provider(mock_gen)

    result = vid_tools.generate_scene_video(episode, scene)
    assert result.status == "SUCCESS"
    assert "Video generated and verified" in result.message
    assert scene.get("video_status") == "VIDEO_GENERATED"
    assert scene.get("generated_video_path") is not None
    assert Path(scene["generated_video_path"]).is_file()


def test_generate_scene_video_provider_failure(episode_db, episodes_root_sandbox):
    episode, workspace = _setup_episode_with_qc_images(episode_db, episodes_root_sandbox)
    scene = episode.story_analysis["scenes"][0]

    vid_tools.set_video_provider(_MockFailingVideoGenerator("CUDA Out of Memory"))
    result = vid_tools.generate_scene_video(episode, scene)
    assert result.status == "ERROR"
    assert "CUDA Out of Memory" in result.message
    assert scene.get("video_status") is None


def test_generate_scene_video_corrupt_output_fails(episode_db, episodes_root_sandbox):
    episode, workspace = _setup_episode_with_qc_images(episode_db, episodes_root_sandbox)
    scene = episode.story_analysis["scenes"][0]

    class _CorruptVideoGenerator(vid_tools.VideoGenerator):
        def is_configured(self):
            return True
        def generate_video(self, prompt, image_path, output_path, duration_seconds=5.0):
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(b"INVALID_CORRUPT_BYTES")
            return ProviderResult(status="SUCCESS", message="Fake success")

    vid_tools.set_video_provider(_CorruptVideoGenerator())
    result = vid_tools.generate_scene_video(episode, scene)
    assert result.status == "ERROR"
    assert "failed verification" in result.message
    assert scene.get("video_status") is None


# =====================================================================
# 7. Command Center Integration (Stage Table & Runner)
# =====================================================================

def test_video_generation_stage_is_implemented():
    stage = get_stage("video_generation")
    assert stage is not None
    assert stage.implemented is True
    assert stage.target_state == EpisodeState.VIDEOS_GENERATED


def test_stage_runner_no_scenes(episode_db):
    episode = get_or_create_episode(1, "Test")
    res = cc_tools.run_stage_by_key(1, "video_generation")
    assert "No scenes exist yet" in res


def test_stage_runner_single_scene_success_does_not_advance_whole_episode(
    episode_db, episodes_root_sandbox
):
    episode, workspace = _setup_episode_with_qc_images(
        episode_db, episodes_root_sandbox, scene_count=2
    )
    vid_tools.set_video_provider(_MockSuccessfulVideoGenerator())

    result = cc_tools.run_stage_by_key(11, "video_generation", scene_number=1)
    assert "Video generated for scene(s) [1]" in result

    # State should remain IMAGE_QC_COMPLETE because scene 2 is not yet generated
    refreshed = get_episode(11)
    assert refreshed.state == EpisodeState.IMAGE_QC_COMPLETE


def test_stage_runner_all_scenes_success_advances_to_videos_generated(
    episode_db, episodes_root_sandbox
):
    episode, workspace = _setup_episode_with_qc_images(
        episode_db, episodes_root_sandbox, scene_count=2
    )
    vid_tools.set_video_provider(_MockSuccessfulVideoGenerator())

    result = cc_tools.run_stage_by_key(11, "video_generation")
    assert "All scenes complete" in result

    refreshed = get_episode(11)
    assert refreshed.state == EpisodeState.VIDEOS_GENERATED


def test_stage_runner_stops_on_provider_not_configured(episode_db, episodes_root_sandbox):
    episode, workspace = _setup_episode_with_qc_images(episode_db, episodes_root_sandbox)
    # Default NullVideoGenerator is unconfigured
    result = cc_tools.run_stage_by_key(11, "video_generation")
    assert "provider is not configured" in result.lower()

    refreshed = get_episode(11)
    assert refreshed.state == EpisodeState.IMAGE_QC_COMPLETE


def test_stage_runner_invalid_scene_number(episode_db, episodes_root_sandbox):
    episode, workspace = _setup_episode_with_qc_images(episode_db, episodes_root_sandbox)
    result = cc_tools.run_stage_by_key(11, "video_generation", scene_number=999)
    assert "no scene 999" in result.lower()


# =====================================================================
# 8. Command Matching & Phrasings
# =====================================================================

@pytest.mark.parametrize(
    "phrase,expected_cmd,expected_ep,expected_scene",
    [
        ("Cyber, Episode 11 di Scene 1 ton video banao.", "episode_scene_image_to_video", 11, 1),
        ("Episode 11 di Scene 1 ton video banao.", "episode_scene_image_to_video", 11, 1),
        ("Episode 11 Scene 1 video banao.", "episode_stage_video_generate", 11, 1),
        ("Episode 11 di Scene 1 di video banao.", "episode_stage_video_generate", 11, 1),
        ("Episode 11 di video banao.", "episode_stage_video_generate", 11, None),
        ("Episode 11 video banao.", "episode_stage_video_generate", 11, None),
        ("episode 1 di video banao", "episode_stage_video_generate", 1, None),
        ("episode 1 scene 2 di image ton video banao", "episode_scene_image_to_video", 1, 2),
    ],
)
def test_video_commands_matching(phrase, expected_cmd, expected_ep, expected_scene):
    cmd, match = find_command(phrase)
    assert cmd is not None, f"Failed to match phrase: {phrase}"
    assert cmd.name == expected_cmd
    groups = match.groupdict()
    assert int(groups["episode"]) == expected_ep
    if expected_scene is not None:
        assert int(groups["scene"]) == expected_scene
    else:
        assert groups.get("scene") is None


def test_ambiguous_image_to_video_fails_closed():
    cmd, _ = find_command("Is image ton video banao")
    assert cmd.name == "episode_image_to_video_ambiguous"

    res = cc_tools.voice_image_to_video(None, None)
    assert "Which episode" in res


def test_image_to_video_missing_scene_fails_closed(episode_db):
    episode = get_or_create_episode(11, "Test")
    res = cc_tools.voice_image_to_video(11, None)
    assert "Which scene" in res


# =====================================================================
# 9. Pipeline Orchestration ("Episode 11 bana")
# =====================================================================

def test_pipeline_stops_at_video_generation_when_unconfigured(
    episode_db, episodes_root_sandbox
):
    episode, workspace = _setup_episode_with_qc_images(
        episode_db, episodes_root_sandbox, episode_number=11
    )
    # Episode is at IMAGE_QC_COMPLETE -> next stage is video_generation
    result = cc_tools.run_pipeline(11)
    assert "Video Generation" in result
    assert "provider is not configured" in result.lower()

    refreshed = get_episode(11)
    assert refreshed.state == EpisodeState.IMAGE_QC_COMPLETE


def test_pipeline_advances_through_video_generation_when_successful(
    episode_db, episodes_root_sandbox
):
    episode, workspace = _setup_episode_with_qc_images(
        episode_db, episodes_root_sandbox, episode_number=11
    )
    vid_tools.set_video_provider(_MockSuccessfulVideoGenerator())

    result = cc_tools.run_pipeline(11)
    assert "Video Generation: done." in result

    refreshed = get_episode(11)
    # Advanced to VIDEOS_GENERATED and then stopped at video_qc (Phase 20)
    assert refreshed.state == EpisodeState.VIDEOS_GENERATED


# =====================================================================
# 10. Security & Invariant Guarantees
# =====================================================================

def test_video_generation_permission_is_low_risk():
    registry = {c.name: c for c in COMMAND_REGISTRY}
    assert registry["episode_stage_video_generate"].permission == PermissionLevel.LOW_RISK
    assert registry["episode_scene_image_to_video"].permission == PermissionLevel.LOW_RISK
    assert DEFAULT_TOOL_LEVELS["episode_stage_video_generate"] == PermissionLevel.LOW_RISK
    assert DEFAULT_TOOL_LEVELS["episode_scene_image_to_video"] == PermissionLevel.LOW_RISK


def test_video_generation_never_touches_davinci(episode_db, episodes_root_sandbox):
    episode, workspace = _setup_episode_with_qc_images(episode_db, episodes_root_sandbox)
    vid_tools.set_video_provider(_MockSuccessfulVideoGenerator())

    # Run direct video command
    result = cc_tools.run_stage_by_key(11, "video_generation")
    assert "Video generated" in result
    # DaVinci stage must NOT have been called or reached
    assert "DaVinci" not in result
    assert get_episode(11).state == EpisodeState.VIDEOS_GENERATED


def test_stage_runner_unprepared_episode(episode_db):
    result = cc_tools.run_stage_by_key(999, "video_generation")
    assert "has not been prepared yet" in result


def test_verify_generated_video_duration_metadata(tmp_path):
    video = tmp_path / "scene_1.mp4"
    video.write_bytes(_make_valid_mp4_bytes(timescale=1000, duration=3500))
    meta = vid_tools.parse_video_metadata(video)
    assert meta["is_valid"] is True
    assert meta["format"] == "MP4"
    assert meta["duration_seconds"] == 3.5
    assert meta["size_bytes"] > 1024


def test_image_to_video_qualified_invokes_video_generation(
    episode_db, episodes_root_sandbox
):
    episode, workspace = _setup_episode_with_qc_images(
        episode_db, episodes_root_sandbox, scene_count=1
    )
    vid_tools.set_video_provider(_MockSuccessfulVideoGenerator())

    res = cc_tools.voice_image_to_video(11, 1)
    assert "Video generated" in res
    refreshed = get_episode(11)
    assert refreshed.state == EpisodeState.VIDEOS_GENERATED


def test_state_not_advanced_on_provider_failure(episode_db, episodes_root_sandbox):
    episode, workspace = _setup_episode_with_qc_images(episode_db, episodes_root_sandbox)
    vid_tools.set_video_provider(_MockFailingVideoGenerator("Render process died"))

    result = cc_tools.run_stage_by_key(11, "video_generation")
    assert "Render process died" in result
    refreshed = get_episode(11)
    assert refreshed.state == EpisodeState.IMAGE_QC_COMPLETE


def test_partial_command_only_runs_video_generation(episode_db, episodes_root_sandbox):
    episode, workspace = _setup_episode_with_qc_images(episode_db, episodes_root_sandbox)
    vid_tools.set_video_provider(_MockSuccessfulVideoGenerator())

    # Directly run video generation stage for scene 1
    result = cc_tools.run_stage_by_key(11, "video_generation", scene_number=1)
    assert "Video generated" in result

    # Verify that later stages (thumbnail, metadata, davinci, publish) were NOT run
    refreshed = get_episode(11)
    assert refreshed.thumbnail_path == ""
    assert refreshed.youtube_status == "NOT_READY"


@pytest.mark.parametrize(
    "other_phrase,expected_cmd",
    [
        ("episode 1 di image banao", "episode_stage_image_generate"),
        ("episode 1 di image prompt banao", "episode_stage_image_prompts"),
        ("episode 1 da image qc karo", "episode_stage_image_qc"),
        ("episode 1 da video qc karo", "episode_stage_video_qc"),
        ("episode 1 nu davinci ch edit karo", "episode_stage_davinci"),
        ("episode 1 da thumbnail banao", "episode_stage_thumbnail"),
        ("episode 1 da status ki aa", "episode_pipeline_status"),
        ("check episode 1", "episode_status"),
    ],
)
def test_phase19_no_collision_with_other_commands(other_phrase, expected_cmd):
    cmd, match = find_command(other_phrase)
    assert cmd is not None
    assert cmd.name == expected_cmd


def test_phase17_phase18_pipeline_chain(episode_db, episodes_root_sandbox):
    """
    Verifies that an episode with images that have NOT passed QC is blocked
    from video generation until QC genuinely passes.
    """
    episode, workspace = _setup_episode_with_qc_images(
        episode_db, episodes_root_sandbox, qc_passed=False
    )
    result = cc_tools.run_stage_by_key(11, "video_generation")
    assert "No scenes have QC-verified images" in result or "not passed Quality Control" in result
    assert get_episode(11).state == EpisodeState.IMAGE_QC_COMPLETE

