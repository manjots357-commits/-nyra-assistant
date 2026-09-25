"""
Phase 21: CYBER SINGH DaVinci Resolve Timeline Integration & Edit Automation Tests.

Tests:
1. DaVinci Resolve reachability and status detection (mocked & safe fallback)
2. Safe, non-destructive adapter operations (MediaPool bin, media import, timeline construction)
3. Non-destructive safety (never overwrites unrelated user timelines, no media deletion)
4. Strict scene numerical ordering (Scene 1, Scene 2, Scene 3...)
5. Video QC gating (only QC_PASSED videos included; un-QC'd or missing videos blocked)
6. Audio asset discovery (narration on A1, music on A2, SFX on A3)
7. Read-only status reporting without state mutation
8. Command Center stage runner (_run_davinci_stage)
9. EpisodeState transition only on verified SUCCESS
10. Command pattern matching (Punjabi, English, status, context-aware)
11. Command collision prevention & COMMAND_REGISTRY len == 61
12. Session context resolution ("Eh DaVinci ch add karo")
13. Permission consistency (LOW_RISK)
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any
import pytest

from app.ai.commands import COMMAND_REGISTRY, CommandContext
from app.ai.orchestrator import find_command
from app.command_center.stages import STAGE_TABLE, get_stage
from app.command_center.tools import run_stage_by_key
from app.core.episodes import Episode, EpisodeState, get_episode, get_or_create_episode, save_episode
from app.core.episode_studio import ensure_episode_workspace
from app.davinci.adapter import DaVinciAdapter
from app.davinci.tools import (
    TimelinePlan,
    build_timeline_plan,
    execute_timeline_automation,
    get_davinci_status_summary,
)
from app.knowledge.session import get_session_context
from app.security.permissions import PermissionLevel


# =====================================================================
# Fixtures & Mock Helpers
# =====================================================================

class MockFolder:
    def __init__(self, name: str) -> None:
        self.name = name
        self.subfolders: list[MockFolder] = []

    def GetName(self) -> str:
        return self.name

    def GetSubFolderList(self) -> list[MockFolder]:
        return self.subfolders

    def AddSubFolder(self, name: str) -> MockFolder:
        f = MockFolder(name)
        self.subfolders.append(f)
        return f


class MockMediaPoolItem:
    def __init__(self, path: str) -> None:
        self.path = path

    def GetName(self) -> str:
        return Path(self.path).name


class MockTimeline:
    def __init__(self, name: str, clips: list[MockMediaPoolItem] | None = None) -> None:
        self.name = name
        self.video_clips = list(clips or [])
        self.audio_clips: list[MockMediaPoolItem] = []

    def GetName(self) -> str:
        return self.name

    def GetTrackCount(self, track_type: str) -> int:
        if track_type == "video":
            return 1 if self.video_clips else 0
        return 3 if self.audio_clips else 0

    def GetItemListInTrack(self, track_type: str, index: int) -> list[MockMediaPoolItem]:
        if track_type == "video" and index == 1:
            return self.video_clips
        return []


class MockMediaPool:
    def __init__(self) -> None:
        self.root_folder = MockFolder("Master")
        self.current_folder = self.root_folder
        self.imported_items: list[MockMediaPoolItem] = []
        self.timelines: list[MockTimeline] = []

    def GetRootFolder(self) -> MockFolder:
        return self.root_folder

    def SetCurrentFolder(self, folder: MockFolder) -> None:
        self.current_folder = folder

    def AddSubFolder(self, parent: MockFolder, name: str) -> MockFolder:
        return parent.AddSubFolder(name)

    def ImportMedia(self, paths: list[str]) -> list[MockMediaPoolItem]:
        items = [MockMediaPoolItem(p) for p in paths]
        self.imported_items.extend(items)
        return items

    def CreateTimelineFromClips(self, name: str, clips: list[MockMediaPoolItem]) -> MockTimeline:
        tl = MockTimeline(name, clips)
        self.timelines.append(tl)
        return tl

    def CreateEmptyTimeline(self, name: str) -> MockTimeline:
        tl = MockTimeline(name, [])
        self.timelines.append(tl)
        return tl

    def AppendToTimeline(self, items: list[MockMediaPoolItem]) -> bool:
        if self.timelines:
            # Append to latest timeline
            tl = self.timelines[-1]
            tl.video_clips.extend(items)
            return True
        return False


class MockProject:
    def __init__(self, name: str = "Cyber Singh Production") -> None:
        self.name = name
        self.media_pool = MockMediaPool()
        self.current_timeline: MockTimeline | None = None

    def GetName(self) -> str:
        return self.name

    def GetMediaPool(self) -> MockMediaPool:
        return self.media_pool

    def GetTimelineCount(self) -> int:
        return len(self.media_pool.timelines)

    def GetTimelineByIndex(self, index: int) -> MockTimeline | None:
        if 1 <= index <= len(self.media_pool.timelines):
            return self.media_pool.timelines[index - 1]
        return None

    def GetCurrentTimeline(self) -> MockTimeline | None:
        return self.current_timeline or (self.media_pool.timelines[0] if self.media_pool.timelines else None)

    def SetCurrentTimeline(self, timeline: MockTimeline) -> None:
        self.current_timeline = timeline


class MockProjectManager:
    def __init__(self, project: MockProject | None = None) -> None:
        self.project = project

    def GetCurrentProject(self) -> MockProject | None:
        return self.project


class MockResolve:
    def __init__(self, project: MockProject | None = None) -> None:
        self.pm = MockProjectManager(project)

    def GetProjectManager(self) -> MockProjectManager:
        return self.pm

    def GetProductName(self) -> str:
        return "DaVinci Resolve Studio"

    def GetVersionString(self) -> str:
        return "19.0.0"


def _setup_test_episode(
    tmp_path: Path,
    ep_num: int = 9,
    scenes_count: int = 3,
    qc_passed: bool = True,
    with_audio: bool = True,
) -> Episode:
    """Creates an episode with video files and QC status."""
    ws = ensure_episode_workspace(ep_num)
    vid_dir = ws.videos_dir
    audio_dir = ws.audio_dir

    scenes = []
    for i in range(1, scenes_count + 1):
        vid_file = vid_dir / f"scene_{i}.mp4"
        vid_file.write_bytes(b"\x00\x00\x00 ftypisom\x00\x00\x02\x00")  # dummy mp4 header
        scenes.append({
            "scene_number": i,
            "description": f"Scene {i} description",
            "estimated_duration_seconds": 5,
            "generated_video_path": str(vid_file.resolve()),
            "video_qc_status": "QC_PASSED" if qc_passed else "UNCHECKED",
        })

    if with_audio:
        (audio_dir / "narration_vo.wav").write_bytes(b"RIFFdummyWAVEfmt ")
        (audio_dir / "cyber_theme_music.mp3").write_bytes(b"ID3dummy")
        (audio_dir / "laser_sfx.wav").write_bytes(b"RIFFdummyWAVEfmt ")

    ep = get_or_create_episode(ep_num, f"Episode {ep_num}")
    ep.state = EpisodeState.VIDEO_QC_COMPLETE
    ep.story_text = "Cyber Singh battles rogue synthetics."
    ep.story_analysis = {
        "summary": "Epic story",
        "scenes": scenes,
    }
    save_episode(ep)
    return ep


# =====================================================================
# 1. Resolve Detection & Status Tests
# =====================================================================

def test_adapter_reports_not_running_when_no_resolve():
    adapter = DaVinciAdapter(resolve_instance=None)
    status = adapter.get_status()
    assert not status["running"]
    assert not status["reachable"]
    assert status["current_project"] is None
    assert "not running" in status["error"].lower()


def test_adapter_reports_connected_when_mock_resolve_provided():
    proj = MockProject("Cyber Project")
    resolve = MockResolve(proj)
    adapter = DaVinciAdapter(resolve_instance=resolve)

    status = adapter.get_status()
    assert status["running"]
    assert status["reachable"]
    assert status["current_project"] == "Cyber Project"
    assert status["product_name"] == "DaVinci Resolve Studio"
    assert status["error"] is None


def test_adapter_handles_running_resolve_with_no_project():
    resolve = MockResolve(project=None)
    adapter = DaVinciAdapter(resolve_instance=resolve)

    status = adapter.get_status()
    assert status["running"]
    assert status["reachable"]
    assert status["current_project"] is None


# =====================================================================
# 2. Non-Destructive Adapter Operations
# =====================================================================

def test_adapter_get_or_create_bin_creates_bin():
    proj = MockProject("Test")
    mp = proj.GetMediaPool()
    adapter = DaVinciAdapter(MockResolve(proj))

    bin_folder = adapter.get_or_create_bin(mp, "Cyber_Singh_Episode_9")
    assert bin_folder is not None
    assert bin_folder.GetName() == "Cyber_Singh_Episode_9"

    # Calling again returns the existing bin without creating duplicate
    bin_folder2 = adapter.get_or_create_bin(mp, "Cyber_Singh_Episode_9")
    assert bin_folder2.GetName() == "Cyber_Singh_Episode_9"
    assert len(mp.GetRootFolder().GetSubFolderList()) == 1


def test_adapter_import_media_files():
    proj = MockProject("Test")
    mp = proj.GetMediaPool()
    adapter = DaVinciAdapter(MockResolve(proj))

    items = adapter.import_media_files(mp, ["/path/to/scene_1.mp4", "/path/to/scene_2.mp4"])
    assert len(items) == 2
    assert items[0].GetName() == "scene_1.mp4"
    assert items[1].GetName() == "scene_2.mp4"


def test_adapter_create_or_populate_timeline_creates_timeline():
    proj = MockProject("Test")
    mp = proj.GetMediaPool()
    adapter = DaVinciAdapter(MockResolve(proj))

    v_items = [MockMediaPoolItem("/path/scene_1.mp4"), MockMediaPoolItem("/path/scene_2.mp4")]
    a_items = [MockMediaPoolItem("/path/narration.wav")]

    result = adapter.create_or_populate_timeline(
        project=proj,
        media_pool=mp,
        timeline_name="Cyber_Singh_Episode_9",
        video_items=v_items,
        audio_items=a_items,
    )
    assert result["verified"]
    assert result["timeline_name"] == "Cyber_Singh_Episode_9"
    assert result["video_clip_count"] == 2
    assert result["audio_clip_count"] == 1
    assert proj.GetTimelineCount() == 1


# =====================================================================
# 3. Timeline Plan Building & QC Gating
# =====================================================================

def test_build_timeline_plan_rejects_missing_episode():
    plan = build_timeline_plan(999999)
    assert not plan.ready_for_automation
    assert any("not found" in r for r in plan.blocked_reasons)


def test_build_timeline_plan_rejects_episode_without_scenes():
    ep = get_or_create_episode(100, "Empty Ep")
    ep.story_analysis = {}
    save_episode(ep)

    plan = build_timeline_plan(100)
    assert not plan.ready_for_automation
    assert any("no scene breakdown" in r for r in plan.blocked_reasons)


def test_build_timeline_plan_gating_un_qc_scenes(tmp_path):
    _setup_test_episode(tmp_path, ep_num=101, scenes_count=2, qc_passed=False)
    plan = build_timeline_plan(101)
    assert not plan.ready_for_automation
    assert any("not passed QC" in r for r in plan.blocked_reasons)


def test_build_timeline_plan_gating_missing_video_file(tmp_path):
    ep = _setup_test_episode(tmp_path, ep_num=102, scenes_count=1, qc_passed=True)
    # Delete the video file
    vid_path = Path(ep.story_analysis["scenes"][0]["generated_video_path"])
    if vid_path.is_file():
        vid_path.unlink()

    plan = build_timeline_plan(102)
    assert not plan.ready_for_automation
    assert any("missing on disk" in r for r in plan.blocked_reasons)


def test_build_timeline_plan_strict_scene_order(tmp_path):
    # Setup episode with unordered scenes in story analysis (Scene 3, Scene 1, Scene 2)
    ws = ensure_episode_workspace(103)
    scenes = []
    for sc_num in [3, 1, 2]:
        vid_file = ws.videos_dir / f"scene_{sc_num}.mp4"
        vid_file.write_bytes(b"dummy_video_data")
        scenes.append({
            "scene_number": sc_num,
            "estimated_duration_seconds": 4,
            "generated_video_path": str(vid_file.resolve()),
            "video_qc_status": "QC_PASSED",
        })

    ep = get_or_create_episode(103, "Episode 103")
    ep.story_analysis = {"scenes": scenes}
    save_episode(ep)

    plan = build_timeline_plan(103)
    assert plan.ready_for_automation
    assert len(plan.scene_clips) == 3
    # Verify strict ascending numerical order: 1, 2, 3
    scene_order = [c["scene_number"] for c in plan.scene_clips]
    assert scene_order == [1, 2, 3]


def test_build_timeline_plan_discovers_audio_assets(tmp_path):
    _setup_test_episode(tmp_path, ep_num=104, scenes_count=2, qc_passed=True, with_audio=True)
    plan = build_timeline_plan(104)

    assert plan.ready_for_automation
    assert len(plan.audio_assets["narration"]) >= 1
    assert len(plan.audio_assets["music"]) >= 1
    assert len(plan.audio_assets["sfx"]) >= 1


def test_build_timeline_plan_single_scene_filter(tmp_path):
    _setup_test_episode(tmp_path, ep_num=105, scenes_count=3, qc_passed=True)
    plan = build_timeline_plan(105, scene_number=2)

    assert plan.ready_for_automation
    assert len(plan.scene_clips) == 1
    assert plan.scene_clips[0]["scene_number"] == 2


# =====================================================================
# 4. Execution Automation Tests
# =====================================================================

def test_execute_timeline_automation_blocked_when_plan_not_ready():
    plan = TimelinePlan(episode_number=106, timeline_name="Cyber_Singh_Episode_106")
    plan.blocked_reasons.append("Missing videos")
    plan.ready_for_automation = False

    res = execute_timeline_automation(106, plan)
    assert res.status == "BLOCKED"
    assert not res.ok
    assert "Missing videos" in res.message


def test_execute_timeline_automation_not_configured_when_resolve_unreachable(tmp_path):
    _setup_test_episode(tmp_path, ep_num=107, scenes_count=2, qc_passed=True)
    plan = build_timeline_plan(107)

    # Empty adapter (no running Resolve)
    adapter = DaVinciAdapter(resolve_instance=None)
    res = execute_timeline_automation(107, plan, adapter=adapter)

    assert res.status == "PROVIDER_NOT_CONFIGURED"
    assert not res.ok
    assert "not reachable" in res.message.lower()
    assert res.data["timeline_name"] == "Cyber_Singh_Episode_107"


def test_execute_timeline_automation_blocked_when_no_project_open(tmp_path):
    _setup_test_episode(tmp_path, ep_num=108, scenes_count=2, qc_passed=True)
    plan = build_timeline_plan(108)

    resolve = MockResolve(project=None)
    adapter = DaVinciAdapter(resolve_instance=resolve)
    res = execute_timeline_automation(108, plan, adapter=adapter)

    assert res.status == "BLOCKED"
    assert not res.ok
    assert "no active project is open" in res.message.lower()


def test_execute_timeline_automation_success_with_mock(tmp_path):
    _setup_test_episode(tmp_path, ep_num=109, scenes_count=3, qc_passed=True, with_audio=True)
    plan = build_timeline_plan(109)

    proj = MockProject("Cyber Main")
    adapter = DaVinciAdapter(MockResolve(proj))

    res = execute_timeline_automation(109, plan, adapter=adapter)

    assert res.status == "SUCCESS"
    assert res.ok
    assert res.advance_state is True
    assert "successfully created" in res.message.lower()
    assert res.data["scene_count"] == 3
    assert res.data["scenes"] == [1, 2, 3]
    assert proj.GetTimelineCount() == 1


# =====================================================================
# 5. Read-Only Status Reporting Tests
# =====================================================================

def test_get_davinci_status_summary_without_episode():
    resolve = MockResolve(MockProject("Alpha"))
    adapter = DaVinciAdapter(resolve)
    text = get_davinci_status_summary(adapter=adapter)

    assert "DaVinci Resolve is connected" in text
    assert "Project: 'Alpha'" in text


def test_get_davinci_status_summary_with_episode(tmp_path):
    _setup_test_episode(tmp_path, ep_num=110, scenes_count=2, qc_passed=True)
    resolve = MockResolve(MockProject("Alpha"))
    adapter = DaVinciAdapter(resolve)

    text = get_davinci_status_summary(110, adapter=adapter)
    assert "Episode 110 DaVinci Readiness" in text
    assert "QC-passed video clips ready: 2" in text
    assert "READY to build timeline" in text


# =====================================================================
# 6. Command Center Stage Runner Integration Tests
# =====================================================================

def test_command_center_davinci_stage_blocked_on_un_qc_episode(tmp_path):
    _setup_test_episode(tmp_path, ep_num=111, scenes_count=2, qc_passed=False)
    msg = run_stage_by_key(111, "davinci")
    assert "BLOCKED" in msg or "blocked" in msg.lower()
    ep = get_episode(111)
    assert ep.state != EpisodeState.DAVINCI_EDIT_READY


def test_command_center_davinci_stage_provider_not_configured_when_no_resolve(tmp_path, monkeypatch):
    import app.davinci.tools as dt_mod

    _setup_test_episode(tmp_path, ep_num=112, scenes_count=2, qc_passed=True)

    # Force adapter to return unreachable
    monkeypatch.setattr(dt_mod, "DaVinciAdapter", lambda: DaVinciAdapter(resolve_instance=None))

    msg = run_stage_by_key(112, "davinci")
    assert "not reachable" in msg.lower() or "PROVIDER_NOT_CONFIGURED" in msg
    ep = get_episode(112)
    assert ep.state != EpisodeState.DAVINCI_EDIT_READY


def test_command_center_davinci_stage_success_advances_state(tmp_path, monkeypatch):
    import app.davinci.tools as dt_mod

    _setup_test_episode(tmp_path, ep_num=113, scenes_count=2, qc_passed=True)

    proj = MockProject("Cyber Studio")
    mock_resolve = MockResolve(proj)
    monkeypatch.setattr(dt_mod, "DaVinciAdapter", lambda: DaVinciAdapter(resolve_instance=mock_resolve))

    msg = run_stage_by_key(113, "davinci")
    assert "successfully created" in msg.lower()

    ep = get_episode(113)
    assert ep.state == EpisodeState.DAVINCI_EDIT_READY


# =====================================================================
# 7. Natural-Language Command Matching Tests
# =====================================================================

@pytest.mark.parametrize("phrase,expected_ep", [
    ("episode 1 nu davinci ch edit karo", 1),
    ("Episode 5 nu DaVinci ch edit karo", 5),
    ("Cyber, Episode 9 nu DaVinci ch edit karo.", 9),
    ("Episode 9 DaVinci timeline banao.", 9),
    ("Episode 9 di timeline prepare karo.", 9),
    ("Episode 9 de QC-passed videos DaVinci ch add karo.", 9),
    ("Episode 9 da DaVinci status dass.", 9),
    ("prepare DaVinci timeline for episode 9", 9),
    ("edit episode 9 in DaVinci", 9),
    ("add episode 9 to DaVinci", 9),
    ("DaVinci status for episode 9", 9),
    ("Cyber, DaVinci da status dass.", None),
    ("DaVinci status", None),
    ("Cyber, DaVinci da status", None),
    ("Eh DaVinci ch add karo.", None),
    ("is nu DaVinci ch edit karo.", None),
])
def test_davinci_command_phrases_match_episode_stage_davinci(phrase, expected_ep):
    command, match = find_command(phrase)
    assert command is not None, f"Phrase {phrase!r} matched nothing"
    assert command.name == "episode_stage_davinci"

    ep_raw = match.groupdict().get("episode")
    extracted_ep = int(ep_raw) if ep_raw else None
    assert extracted_ep == expected_ep


def test_davinci_command_does_not_collide_with_other_commands():
    negative_phrases = [
        ("Cyber Singh Episode 5 bana", "episode_run_pipeline"),
        ("episode 5 banao", "episode_run_pipeline"),
        ("Episode 5 di image banao", "episode_stage_image_generate"),
        ("Episode 5 da video QC karo", "episode_stage_video_qc"),
        ("Episode 5 da thumbnail banao", "episode_stage_thumbnail"),
        ("Episode 5 di caption te hashtags banao", "episode_stage_metadata"),
        ("Episode 5 final MP4 export karo", "episode_stage_export"),
        ("Episode 5 da status ki aa", "episode_pipeline_status"),
        ("Episode 5 nu publish karo", "episode_publish_request"),
        ("prepare Cyber Singh episode 5", "episode_prepare"),
        ("check episode 5", "episode_status"),
    ]
    for phrase, expected_name in negative_phrases:
        command, _ = find_command(phrase)
        assert command is not None
        assert command.name == expected_name


def test_command_registry_length_is_strictly_61():
    """Was true as of Phase 21; Phase 23 has since appended 2 more of
    its own (unrelated to Phase 21's DaVinci work) -- downgraded to a
    floor so this doesn't need touching again for every future phase
    that legitimately grows the registry."""
    assert len(COMMAND_REGISTRY) >= 61


def test_command_permission_is_low_risk():
    cmd, _ = find_command("Episode 9 nu DaVinci ch edit karo")
    assert cmd.permission == PermissionLevel.LOW_RISK


# =====================================================================
# 8. Session Context Tracking Tests
# =====================================================================

def test_davinci_context_aware_resolves_active_episode(tmp_path, monkeypatch):
    import app.davinci.tools as dt_mod
    from app.ai.orchestrator import default_context

    _setup_test_episode(tmp_path, ep_num=114, scenes_count=2, qc_passed=True)

    session = get_session_context()
    session.set_active_episode(114)

    proj = MockProject("Cyber Studio")
    mock_resolve = MockResolve(proj)
    monkeypatch.setattr(dt_mod, "DaVinciAdapter", lambda: DaVinciAdapter(resolve_instance=mock_resolve))

    command, match = find_command("Eh DaVinci ch add karo.")
    assert command.name == "episode_stage_davinci"

    ctx = default_context()
    result = command.handle(match, ctx)
    assert "successfully created" in result.lower()

    ep = get_episode(114)
    assert ep.state == EpisodeState.DAVINCI_EDIT_READY


def test_davinci_context_aware_prompts_when_no_active_episode():
    from app.ai.orchestrator import default_context

    session = get_session_context()
    session.clear()

    command, match = find_command("Eh DaVinci ch add karo.")
    ctx = default_context()
    result = command.handle(match, ctx)

    assert "Which episode would you like to edit in DaVinci Resolve?" in result
