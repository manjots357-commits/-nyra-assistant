"""
DaVinci Resolve Edit Automation Tools (Phase 21).

Provides:
- Media validation and edit plan construction (TimelinePlan)
- Strict scene numerical ordering (Scene 1, Scene 2, ...)
- Audio asset discovery (narration, music, SFX)
- Automated, non-destructive timeline construction via DaVinciAdapter
- Read-only status reporting and verification
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from app.command_center.stages import StageResult
from app.core.episode_studio import ensure_episode_workspace
from app.core.episodes import get_episode
from app.core.logging_setup import get_logger
from app.davinci.adapter import DaVinciAdapter

logger = get_logger("davinci.tools")

AUDIO_EXTENSIONS = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg"}


@dataclass
class TimelinePlan:
    episode_number: int
    timeline_name: str
    scene_clips: list[dict[str, Any]] = field(default_factory=list)
    audio_assets: dict[str, list[str]] = field(
        default_factory=lambda: {"narration": [], "music": [], "sfx": []}
    )
    ready_for_automation: bool = False
    blocked_reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _discover_audio_assets(episode_number: int) -> dict[str, list[str]]:
    """
    Discovers available audio assets for the episode:
    1. Episode Studio workspace audio/ directory
    2. Separates into narration (Track A1), music (Track A2), and SFX (Track A3).
    """
    audio_assets: dict[str, list[str]] = {"narration": [], "music": [], "sfx": []}

    workspace = ensure_episode_workspace(episode_number)
    audio_dir = workspace.audio_dir

    if audio_dir.is_dir():
        for file_path in sorted(audio_dir.iterdir()):
            if file_path.is_file() and file_path.suffix.lower() in AUDIO_EXTENSIONS:
                name_lower = file_path.stem.lower()
                path_str = str(file_path.resolve())

                if any(w in name_lower for w in ("narration", "dialogue", "voice", "vo", "speech")):
                    audio_assets["narration"].append(path_str)
                elif any(w in name_lower for w in ("music", "bgm", "background", "theme", "score", "song")):
                    audio_assets["music"].append(path_str)
                elif any(w in name_lower for w in ("sfx", "sound", "effect", "foley", "blast", "whoosh")):
                    audio_assets["sfx"].append(path_str)
                else:
                    # Default uncategorized audio to narration/dialogue track
                    audio_assets["narration"].append(path_str)

    return audio_assets


def build_timeline_plan(episode_number: int, scene_number: int | None = None) -> TimelinePlan:
    """
    Constructs an edit plan for an episode:
    - Validates episode existence and scene breakdown.
    - Inspects video QC status: ONLY scenes with video_qc_status == 'QC_PASSED'
      and valid existing video files are accepted.
    - Enforces strict sequential order by scene number (Scene 1, Scene 2, ...).
    - Discovers available audio assets.
    """
    timeline_name = f"Cyber_Singh_Episode_{int(episode_number)}"
    plan = TimelinePlan(episode_number=int(episode_number), timeline_name=timeline_name)

    episode = get_episode(episode_number)
    if episode is None:
        plan.blocked_reasons.append(f"Episode {episode_number} was not found in the database.")
        return plan

    story_analysis = episode.story_analysis or {}
    scenes = story_analysis.get("scenes", [])
    if not scenes:
        plan.blocked_reasons.append(
            f"Episode {episode_number} has no scene breakdown. Run scene breakdown and video generation first."
        )
        return plan

    target_scenes = scenes
    if scene_number is not None:
        target_scenes = [s for s in scenes if int(s.get("scene_number", -1)) == int(scene_number)]
        if not target_scenes:
            plan.blocked_reasons.append(
                f"Scene {scene_number} was not found in Episode {episode_number}'s breakdown."
            )
            return plan

    valid_clips: list[dict[str, Any]] = []

    for scene in target_scenes:
        sc_num = scene.get("scene_number")
        vid_path_str = scene.get("generated_video_path", "")
        qc_status = scene.get("video_qc_status", "")

        if not vid_path_str:
            plan.blocked_reasons.append(f"Scene {sc_num} has no generated video.")
            continue

        vid_path = Path(vid_path_str)
        if not vid_path.is_file():
            plan.blocked_reasons.append(
                f"Scene {sc_num} video file is missing on disk ({vid_path_str})."
            )
            continue

        if qc_status != "QC_PASSED":
            plan.blocked_reasons.append(
                f"Scene {sc_num} video has not passed QC (status: {qc_status or 'UNCHECKED'})."
            )
            continue

        valid_clips.append(
            {
                "scene_number": sc_num,
                "video_path": str(vid_path.resolve()),
                "duration": scene.get("estimated_duration_seconds", 0),
                "qc_status": qc_status,
            }
        )

    # Enforce strict scene numerical ordering: Scene 1, Scene 2, Scene 3...
    valid_clips.sort(key=lambda c: int(c["scene_number"]))
    plan.scene_clips = valid_clips

    # Audio assets discovery
    audio_assets = _discover_audio_assets(episode_number)
    plan.audio_assets = audio_assets

    total_audio_count = sum(len(files) for files in audio_assets.values())
    if total_audio_count == 0:
        plan.warnings.append(
            f"No audio files found in Episode {episode_number} audio workspace; timeline will be video-only."
        )

    if not plan.blocked_reasons and len(plan.scene_clips) > 0:
        plan.ready_for_automation = True

    return plan


def execute_timeline_automation(
    episode_number: int,
    plan: TimelinePlan,
    adapter: DaVinciAdapter | None = None,
) -> StageResult:
    """
    Safely automates timeline creation in DaVinci Resolve based on the TimelinePlan:
    - Never overwrites unrelated user timelines.
    - Honest fail-closed reporting when Resolve is unavailable.
    - Creates dedicated bin and imports media in order.
    - Appends audio to corresponding tracks.
    """
    if not plan.ready_for_automation:
        reasons = "; ".join(plan.blocked_reasons)
        return StageResult(
            status="BLOCKED",
            message=f"DaVinci timeline preparation blocked for Episode {episode_number}: {reasons}",
            data=plan.to_dict(),
            advance_state=False,
        )

    davinci = adapter or DaVinciAdapter()
    status = davinci.get_status()

    if not status.get("reachable"):
        err = status.get("error") or "Resolve is not running or scripting API is disabled."
        return StageResult(
            status="PROVIDER_NOT_CONFIGURED",
            message=(
                f"DaVinci Resolve is not reachable ({err}). "
                f"Edit plan prepared for Episode {episode_number} with {len(plan.scene_clips)} scene video clips."
            ),
            data=plan.to_dict(),
            advance_state=False,
        )

    project = davinci.get_current_project()
    if project is None:
        return StageResult(
            status="BLOCKED",
            message="Connected to DaVinci Resolve, but no active project is open. Please open or create a project in DaVinci Resolve.",
            data=plan.to_dict(),
            advance_state=False,
        )

    media_pool = project.GetMediaPool() if hasattr(project, "GetMediaPool") else None
    if not media_pool:
        return StageResult(
            status="ERROR",
            message="Connected to Resolve project, but MediaPool is unavailable.",
            data=plan.to_dict(),
            advance_state=False,
        )

    try:
        # Create or select dedicated episode bin
        bin_name = f"Cyber_Singh_Episode_{episode_number}"
        target_bin = davinci.get_or_create_bin(media_pool, bin_name)

        # Import video clips strictly in scene order
        video_paths = [clip["video_path"] for clip in plan.scene_clips]
        video_items = davinci.import_media_files(media_pool, video_paths, target_bin=target_bin)

        # Import audio clips
        audio_paths: list[str] = []
        for key in ("narration", "music", "sfx"):
            audio_paths.extend(plan.audio_assets.get(key, []))

        audio_items = (
            davinci.import_media_files(media_pool, audio_paths, target_bin=target_bin)
            if audio_paths
            else []
        )

        # Create or populate timeline
        tl_res = davinci.create_or_populate_timeline(
            project=project,
            media_pool=media_pool,
            timeline_name=plan.timeline_name,
            video_items=video_items,
            audio_items=audio_items,
        )

        if not tl_res.get("verified"):
            return StageResult(
                status="ERROR",
                message=f"Created timeline '{plan.timeline_name}', but timeline verification failed.",
                data=tl_res,
                advance_state=False,
            )

        scenes_str = ", ".join(str(c["scene_number"]) for c in plan.scene_clips)
        msg = (
            f"DaVinci Resolve timeline '{plan.timeline_name}' successfully created in project "
            f"'{status.get('current_project')}' with {len(plan.scene_clips)} scene video clips in order "
            f"(scenes: {scenes_str}) and {len(audio_paths)} audio tracks."
        )

        return StageResult(
            status="SUCCESS",
            message=msg,
            data={
                "timeline_name": plan.timeline_name,
                "scene_count": len(plan.scene_clips),
                "audio_count": len(audio_paths),
                "scenes": [c["scene_number"] for c in plan.scene_clips],
                "project": status.get("current_project"),
            },
            advance_state=True,
        )

    except Exception as exc:
        logger.exception("Error executing DaVinci timeline automation for episode %s: %s", episode_number, exc)
        return StageResult(
            status="ERROR",
            message=f"DaVinci timeline automation failed: {exc}",
            data=plan.to_dict(),
            advance_state=False,
        )


def get_davinci_status_summary(
    episode_number: int | None = None,
    adapter: DaVinciAdapter | None = None,
) -> str:
    """
    Returns a comprehensive, read-only status report for voice/chat:
    - DaVinci Resolve process and scripting API status
    - Active project and current timeline
    - If episode_number is specified, reports episode timeline readiness and QC status.
    """
    davinci = adapter or DaVinciAdapter()
    status = davinci.get_status()

    lines = []
    if status.get("reachable"):
        proj = status.get("current_project") or "None (No project open)"
        tl = status.get("current_timeline") or "None"
        lines.append(f"DaVinci Resolve is connected (Project: '{proj}', Timeline: '{tl}').")
    else:
        lines.append(f"DaVinci Resolve is NOT connected: {status.get('error')}")

    if episode_number is not None:
        plan = build_timeline_plan(episode_number)
        lines.append(f"Episode {episode_number} DaVinci Readiness:")
        lines.append(f"  - Timeline name: {plan.timeline_name}")
        lines.append(f"  - QC-passed video clips ready: {len(plan.scene_clips)}")
        if plan.scene_clips:
            sc_list = ", ".join(f"Scene {c['scene_number']}" for c in plan.scene_clips)
            lines.append(f"  - Ready scenes: {sc_list}")

        audio_counts = {k: len(v) for k, v in plan.audio_assets.items()}
        lines.append(
            f"  - Audio assets: Narration: {audio_counts['narration']}, Music: {audio_counts['music']}, SFX: {audio_counts['sfx']}"
        )

        if plan.ready_for_automation:
            lines.append("  - Status: READY to build timeline in DaVinci Resolve.")
        else:
            lines.append(f"  - Status: BLOCKED ({'; '.join(plan.blocked_reasons)})")

    return "\n".join(lines)
