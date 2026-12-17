"""
Phase 25: CYBER SINGH COMMAND CENTER -- orchestration layer.

USER TEXT/VOICE -> app/ai/commands.py's Command Center entries
                 -> functions in this module
                 -> app/command_center/stages.py's STAGE_TABLE
                 -> the EXISTING stage tool/provider (app.story.tools,
                    app.youtube.tools, app.social.tools, app.core.davinci)
                 -> verified result (StageResult)
                 -> app.core.episodes.set_episode_state() -- ONLY on
                    real StageResult.ok -- never otherwise
                 -> spoken report

This module is an ORCHESTRATOR, not a new capability provider: every
stage runner below either (a) calls an existing, real function from an
existing module unchanged, or (b) performs a purely LOCAL, read-only
verification of data an existing module already produced (e.g. "does
this episode's story_analysis already contain scenes"). Nothing here
reimplements episode/state storage (app.core.episodes.Episode/
EpisodeState is reused exactly as-is), a provider boundary
(app.core.providers.ProviderResult's vocabulary is honored end to end),
or the confirmation gate (app.security.confirmation.py /
app.ai.orchestrator.execute_command() are untouched and still the only
way any CONFIRM_REQUIRED/HIGH_RISK action can ever run).

SECURITY BOUNDARY (see tests/test_phase25.py's/tests/test_phase23.py's
dedicated source-scan tests): _RUNNERS below intentionally has NO entry
for "publish" or "published" -- run_stage_by_key() and run_pipeline()
both additionally check `stage.requires_confirmation` and refuse before
ever consulting _RUNNERS, so a publish/delete-shaped action can be
reached in exactly TWO places in this whole module:
voice_publish_request() (wired ONLY to the CONFIRM_REQUIRED
"episode_publish_request" Command, YouTube-only, Phase 25) and
voice_request_platform_publish() (wired ONLY to the CONFIRM_REQUIRED
"episode_publish_platform_request" Command, any supported platform,
Phase 23) -- both gated by app.ai.orchestrator.execute_command()'s
existing confirmation branch exactly like every other protected action
in this project. Neither run_pipeline() nor run_stage_by_key() calls
request_youtube_upload(), request_youtube_publish(),
request_youtube_delete(), request_social_publish(),
request_social_delete(), or app.publishing.tools.request_platform_publish()
-- only those two voice_* functions do.

voice_approve_platform_publish() (Phase 23's "Approve Episode <N>
<platform> publish", the security amendment) is a THIRD function that
can resolve a pending publish, but it never calls a publish/delete
function directly at all -- it only ever forwards to the EXISTING
app.ai.orchestrator.resolve_pending_confirmation(), the same function a
real spoken "yes" already uses, and only after
app.publishing.approval.pending_matches_publish_request() confirms an
exact episode+platform+action match against the real pending
confirmation. See that function's own docstring for the full rule.

"This image"/"is image ton video banao" resolution: per explicit
project decision, an image/scene reference is only ever acted on when
BOTH an episode number and a scene number are present, unambiguously,
in the SAME utterance (see resolve_image_to_video_reference() below).
There is no cross-utterance conversation memory anywhere in this voice
pipeline (app/ai/orchestrator.py's CommandContext is rebuilt fresh per
call) to safely infer "this image" from anything said earlier -- a bare
reference ALWAYS fails closed with a clarifying question. Nothing here
ever guesses.
"""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from app.command_center.stages import Stage, StageResult, get_stage, resolve_next_stage
from app.core.episodes import EpisodeState
from app.core.logging_setup import get_logger

if TYPE_CHECKING:
    from app.core.episodes import Episode

logger = get_logger("command_center.tools")

# Safety cap on how many stages a single run_pipeline() call may
# attempt -- strictly larger than len(STAGE_TABLE) so a legitimate full
# run can never be cut short, purely a defensive bound against an
# unforeseen infinite loop (state can only move forward, so this should
# never actually be hit).
_MAX_PIPELINE_STEPS = 32


class CommandCenterError(Exception):
    """A Command Center operation was given invalid input (unknown
    episode/stage/scene). Caught by app/ai/orchestrator.py's generic
    error handler exactly like every other *Error type in this
    project -- never a crash, never silent."""


# --------------------------- stage runners ---------------------------
# Every runner takes an Episode and an optional scene_number, and
# returns a StageResult. NEVER call app.core.episodes.set_episode_state()
# from inside a runner -- that happens in exactly one place, _run_stage()
# below, and ONLY when the runner's own result.status == "SUCCESS".
# "publish"/"published" are deliberately NOT included here -- see the
# module docstring. Every runner accepts scene_number (most ignore it)
# so _run_stage() can call any of them uniformly -- Phase 17 is the
# first stage whose real unit of work is a single scene rather than the
# whole episode.

def _run_story_stage(episode: "Episode", scene_number: "int | None" = None) -> StageResult:
    if not (episode.story_text or "").strip():
        return StageResult(status="BLOCKED", message="No story text has been provided yet for this episode.")
    return StageResult(status="SUCCESS", message="Story text is present.")


def _run_ai_analysis_stage(episode: "Episode", scene_number: "int | None" = None) -> StageResult:
    from app.story.tools import request_story_analysis

    result = request_story_analysis(episode)
    return StageResult(status=result.status, message=result.message, data=result.data)


def _run_scenes_stage(episode: "Episode", scene_number: "int | None" = None) -> StageResult:
    scenes = (episode.story_analysis or {}).get("scenes") or []
    if not scenes:
        return StageResult(status="BLOCKED", message="No scene breakdown exists yet -- run the story analysis first.")
    return StageResult(
        status="SUCCESS", message=f"Scene breakdown confirmed: {len(scenes)} scene(s).",
        data={"scene_count": len(scenes)},
    )


def _run_image_prompts_stage(episode: "Episode", scene_number: "int | None" = None) -> StageResult:
    scenes = (episode.story_analysis or {}).get("scenes") or []
    if not scenes:
        return StageResult(status="BLOCKED", message="No scenes exist yet -- run the story analysis first.")
    missing = [s.get("scene_number") for s in scenes if not (s.get("image_prompt") or "").strip()]
    if missing:
        return StageResult(
            status="BLOCKED",
            message="Image prompts are missing for scene(s): " + ", ".join(str(m) for m in missing) + ".",
        )
    return StageResult(
        status="SUCCESS", message=f"Image prompts confirmed for {len(scenes)} scene(s).",
        data={"scene_count": len(scenes)},
    )


def _run_image_generation_stage(episode: "Episode", scene_number: "int | None" = None) -> StageResult:
    """
    Phase 17: real image generation via app.image.tools.generate_scene_image().
    A bare "episode <N> di image banao" (scene_number=None) generates
    every scene that doesn't have a verified image yet, stopping and
    reporting honestly at the first one that doesn't succeed -- it never
    claims partial progress is complete. A scene-scoped request
    ("episode <N> Scene <M> di image banao") generates ONLY that scene.
    The whole episode's EpisodeState only advances to IMAGES_GENERATED
    once every scene genuinely has a verified image (see
    StageResult.advance_state and _run_stage() below) -- a single
    scene's real, verified success is still reported and persisted, just
    not as "the whole stage is done".
    """
    scenes = (episode.story_analysis or {}).get("scenes") or []
    if not scenes:
        return StageResult(status="BLOCKED", message="No scenes exist yet -- run the story analysis first.")

    if scene_number is not None:
        targets = [s for s in scenes if s.get("scene_number") == scene_number]
        if not targets:  # pragma: no cover - validate_scene() already guards this upstream
            return StageResult(status="ERROR", message=f"Scene {scene_number} not found.")
    else:
        targets = [s for s in scenes if not s.get("generated_image_path")]
        if not targets:
            return StageResult(status="SUCCESS", message="Every scene already has a generated image.", advance_state=True)

    from app.image.tools import generate_scene_image

    generated_now = []
    for scene in targets:
        result = generate_scene_image(episode, scene)
        if result.status != "SUCCESS":
            return StageResult(
                status=result.status,
                message=f"Scene {scene.get('scene_number')}: {result.message}",
                data=result.data,
                advance_state=False,
            )
        generated_now.append(scene.get("scene_number"))

    all_done = all(s.get("generated_image_path") for s in scenes)
    return StageResult(
        status="SUCCESS",
        message=f"Image(s) generated and verified: scene(s) {generated_now}.",
        data={"scenes_generated": generated_now, "all_scenes_done": all_done},
        advance_state=all_done,
    )


def _run_image_qc_stage(episode: "Episode", scene_number: "int | None" = None) -> StageResult:
    """
    Phase 18: real image quality control via app.image.qc.run_scene_image_qc().
    A bare "episode <N> da image QC karo" (scene_number=None) checks
    every scene that has a generated image, stopping and reporting
    honestly at the first one that doesn't pass -- it never claims
    partial QC is complete.  A scene-scoped request checks ONLY that
    scene.  The whole episode's EpisodeState only advances to
    IMAGE_QC_COMPLETE once every scene genuinely has a generated image
    AND every one of those images passes QC (see
    StageResult.advance_state and _run_stage() below).
    """
    scenes = (episode.story_analysis or {}).get("scenes") or []
    if not scenes:
        return StageResult(status="BLOCKED", message="No scenes exist yet -- run the story analysis first.")

    if scene_number is not None:
        targets = [s for s in scenes if s.get("scene_number") == scene_number]
        if not targets:  # pragma: no cover - validate_scene() already guards this upstream
            return StageResult(status="ERROR", message=f"Scene {scene_number} not found.")
    else:
        targets = [s for s in scenes if s.get("generated_image_path")]
        if not targets:
            return StageResult(
                status="BLOCKED",
                message="No scenes have generated images yet -- run image generation first.",
            )

    from app.image.qc import run_scene_image_qc

    passed_now = []
    for scene in targets:
        report, summary = run_scene_image_qc(episode, scene)
        if not report.passed:
            return StageResult(
                status="ERROR",
                message=f"Scene {scene.get('scene_number')}: {summary}",
                data={"scene_number": scene.get("scene_number")},
                advance_state=False,
            )
        passed_now.append(scene.get("scene_number"))

    # Only advance when EVERY scene has a generated image AND all passed QC
    all_have_images = all(s.get("generated_image_path") for s in scenes)
    all_with_images = [s for s in scenes if s.get("generated_image_path")]
    all_qc_passed = all(s.get("image_qc_status") == "QC_PASSED" for s in all_with_images)
    all_done = all_have_images and all_qc_passed

    return StageResult(
        status="SUCCESS",
        message=f"Image QC passed for scene(s) {passed_now}."
        + (" All scenes verified." if all_done else ""),
        data={"scenes_passed": passed_now, "all_scenes_done": all_done},
        advance_state=all_done,
    )


def _run_video_generation_stage(episode: "Episode", scene_number: "int | None" = None) -> StageResult:
    """
    Phase 19: real video generation via app.video.tools.generate_scene_video().
    A bare "episode <N> di video banao" (scene_number=None) generates
    video for every scene that has a QC-verified image.  A scene-scoped
    request generates video ONLY for that scene.  The whole episode's
    EpisodeState only advances to VIDEOS_GENERATED once every scene in
    the breakdown genuinely has a generated, verified video file.
    """
    scenes = (episode.story_analysis or {}).get("scenes") or []
    if not scenes:
        return StageResult(status="BLOCKED", message="Phase 19: No scenes exist yet -- run the story analysis first.")

    if scene_number is not None:
        targets = [s for s in scenes if s.get("scene_number") == scene_number]
        if not targets:
            return StageResult(status="ERROR", message=f"Scene {scene_number} not found.")
        target_scene = targets[0]
        # Require a successfully QC'd source image
        if not target_scene.get("generated_image_path"):
            return StageResult(
                status="BLOCKED",
                message=f"Phase 19: Scene {scene_number} has no generated image -- run image generation first.",
            )
        if target_scene.get("image_qc_status") != "QC_PASSED":
            return StageResult(
                status="BLOCKED",
                message=f"Phase 19: Scene {scene_number} image has not passed Quality Control (status: {target_scene.get('image_qc_status') or 'unverified'}) -- run image QC first.",
            )
    else:
        # Check all scenes that have QC-passed images
        targets = [
            s for s in scenes
            if s.get("image_qc_status") == "QC_PASSED" and s.get("generated_image_path")
        ]
        if not targets:
            return StageResult(
                status="BLOCKED",
                message="Phase 19: No scenes have QC-verified images yet -- run image generation and image QC first.",
            )

    from app.video.tools import generate_scene_video

    generated_now = []
    for scene in targets:
        result = generate_scene_video(episode, scene)
        if result.status != "SUCCESS":
            return StageResult(
                status=result.status,
                message=f"Phase 19: Scene {scene.get('scene_number')}: {result.message}",
                data={"scene_number": scene.get("scene_number"), **(result.data or {})},
                advance_state=False,
            )
        generated_now.append(scene.get("scene_number"))

    all_have_videos = (
        len(scenes) > 0 and
        all(
            s.get("video_status") == "VIDEO_GENERATED" and
            s.get("generated_video_path") and
            Path(s["generated_video_path"]).is_file()
            for s in scenes
        )
    )

    return StageResult(
        status="SUCCESS",
        message=f"Video generated for scene(s) {generated_now}."
        + (" All scenes complete." if all_have_videos else ""),
        data={"scenes_generated": generated_now, "all_scenes_done": all_have_videos},
        advance_state=all_have_videos,
    )


def _run_video_qc_stage(episode: "Episode", scene_number: "int | None" = None) -> StageResult:
    """
    Phase 20: real video QC via app.video.qc.run_scene_video_qc().
    A bare "episode <N> da video QC karo" (scene_number=None) runs QC on
    every scene that has a generated video. A scene-scoped request
    ("episode <N> Scene <M> di video QC karo") checks ONLY that scene.
    The whole episode's EpisodeState only advances to VIDEO_QC_COMPLETE
    once every scene in the breakdown genuinely has a generated video
    AND every one of those videos passes deterministic QC (see
    StageResult.advance_state and _run_stage() below).
    """
    scenes = (episode.story_analysis or {}).get("scenes") or []
    if not scenes:
        return StageResult(status="BLOCKED", message="No scenes exist yet -- run the story analysis first.")

    if scene_number is not None:
        targets = [s for s in scenes if s.get("scene_number") == scene_number]
        if not targets:  # pragma: no cover - validate_scene() already guards this upstream
            return StageResult(status="ERROR", message=f"Scene {scene_number} not found.")
    else:
        targets = [s for s in scenes if s.get("generated_video_path")]
        if not targets:
            return StageResult(
                status="BLOCKED",
                message="No scenes have generated videos yet -- run video generation first.",
            )

    from app.video.qc import run_scene_video_qc

    passed_now = []
    for scene in targets:
        report, summary = run_scene_video_qc(episode, scene)
        if not report.passed:
            return StageResult(
                status="ERROR",
                message=f"Scene {scene.get('scene_number')}: {summary}",
                data={"scene_number": scene.get("scene_number")},
                advance_state=False,
            )
        passed_now.append(scene.get("scene_number"))

    # Only advance when EVERY scene has a generated video AND all passed QC
    all_have_videos = len(scenes) > 0 and all(s.get("generated_video_path") for s in scenes)
    all_with_videos = [s for s in scenes if s.get("generated_video_path")]
    all_qc_passed = len(all_with_videos) > 0 and all(s.get("video_qc_status") == "QC_PASSED" for s in all_with_videos)
    all_done = all_have_videos and all_qc_passed

    return StageResult(
        status="SUCCESS",
        message=f"Video QC passed for scene(s) {passed_now}."
        + (" All scenes verified." if all_done else ""),
        data={"scenes_passed": passed_now, "all_scenes_done": all_done},
        advance_state=all_done,
    )


def _metadata_fully_complete(episode: "Episode") -> bool:
    """True once every standard metadata field is genuinely populated --
    the one condition under which the "metadata" stage may advance the
    whole episode to CAPTION_READY. Shared by both the stage-table path
    (_run_metadata_stage) and the field-specific voice path
    (run_metadata_fields) so the two can never disagree."""
    return bool(
        (episode.title or "").strip()
        and (episode.description or "").strip()
        and (episode.caption or "").strip()
        and episode.hashtags
    )


def _run_thumbnail_stage(episode: "Episode", scene_number: "int | None" = None) -> StageResult:
    """
    Phase 22: real thumbnail generation via
    app.thumbnail.tools.generate_episode_thumbnail() -- reuses Phase
    17's exact image-generation provider boundary. Never
    regenerates/overwrites an existing valid thumbnail (see that
    module's docstring); reports it as preserved instead.
    """
    from app.thumbnail.tools import generate_episode_thumbnail

    result = generate_episode_thumbnail(episode)
    return StageResult(status=result.status, message=result.message, data=result.data)


def _run_metadata_stage(episode: "Episode", scene_number: "int | None" = None) -> StageResult:
    """
    Phase 22: real, deterministic metadata generation via
    app.metadata.tools.generate_episode_metadata() -- title,
    description, caption, and hashtags, all in one pass (this is what
    "episode <N> da complete metadata banao" and the automatic
    full-pipeline run both use). The whole episode's EpisodeState only
    advances to CAPTION_READY once every standard field is genuinely
    populated (see _metadata_fully_complete() and
    StageResult.advance_state) -- an already-set field is preserved,
    never overwritten, and still counts toward completeness.
    """
    from app.metadata.tools import ALL_METADATA_FIELDS, generate_episode_metadata

    result = generate_episode_metadata(episode, ALL_METADATA_FIELDS)
    if result.status != "SUCCESS":
        return StageResult(status=result.status, message=result.message, data=result.data, advance_state=False)

    return StageResult(
        status="SUCCESS", message=result.message, data=result.data,
        advance_state=_metadata_fully_complete(episode),
    )


def _run_davinci_stage(episode: "Episode", scene_number: "int | None" = None) -> StageResult:
    from app.davinci.tools import build_timeline_plan, execute_timeline_automation

    plan = build_timeline_plan(episode.episode_number, scene_number=scene_number)
    return execute_timeline_automation(episode.episode_number, plan)


def _run_approval_stage(episode: "Episode", scene_number: "int | None" = None) -> StageResult:
    from app.youtube.tools import check_episode_youtube_status, validate_episode_for_youtube

    status = check_episode_youtube_status(episode)  # mutates episode.youtube_status only, in memory
    if status in ("READY_TO_UPLOAD", "UPLOAD_PENDING", "UPLOADED", "PUBLISHED"):
        return StageResult(status="SUCCESS", message="Episode is ready for approval.", data={"youtube_status": status})
    problems = validate_episode_for_youtube(episode)
    return StageResult(
        status="BLOCKED", message="Not ready for approval: " + "; ".join(problems),
        data={"youtube_status": status},
    )


def _not_implemented_runner(hint: str):
    def _runner(episode: "Episode", scene_number: "int | None" = None) -> StageResult:
        return StageResult(status="NOT_IMPLEMENTED", message=f"Not implemented yet -- {hint}.")
    return _runner


# Complete internal dispatch table -- every stage EXCEPT "publish" and
# "published" (see module docstring for why those two are deliberately
# absent). Built once at import time; each not-implemented stage gets
# its own fixed closure so its message names the right stage.
_RUNNERS = {
    "story": _run_story_stage,
    "ai_analysis": _run_ai_analysis_stage,
    "scenes": _run_scenes_stage,
    "image_prompts": _run_image_prompts_stage,
    "image_generation": _run_image_generation_stage,
    "image_qc": _run_image_qc_stage,
    "video_generation": _run_video_generation_stage,
    "video_qc": _run_video_qc_stage,
    "davinci": _run_davinci_stage,
    "sound_color": _not_implemented_runner("Phase 21"),
    "thumbnail": _run_thumbnail_stage,
    "metadata": _run_metadata_stage,
    "export": _not_implemented_runner("Phase 21/25 (no export capability exists yet)"),
    "approval": _run_approval_stage,
}


def _run_stage(episode: "Episode", stage: Stage, scene_number: "int | None" = None) -> StageResult:
    """
    The ONE place a stage's runner is ever invoked and the ONE place
    app.core.episodes.set_episode_state()/save_episode() is ever called
    from this module -- and only when result.ok is True. Refuses
    outright (no dispatch at all) for a requires_confirmation stage;
    see the module docstring.

    A genuine SUCCESS always persists (save_episode()) -- a runner may
    have mutated real data (e.g. Phase 17 recording a scene's
    generated_image_path) even when result.advance_state is False,
    and that must never be silently lost. The whole episode's
    EpisodeState only advances to stage.target_state when the SUCCESS
    also has advance_state=True (the default for every stage except a
    partial per-scene Phase 17 result) AND it isn't already there.
    """
    if stage.requires_confirmation:
        return StageResult(
            status="CONFIRM_REQUIRED",
            message=f'"{stage.label}" requires confirmation -- say "publish episode <N>" to proceed.',
        )
    if not stage.implemented:
        return StageResult(status="NOT_IMPLEMENTED", message=f"{stage.label} is not implemented yet -- {stage.hint}.")

    runner = _RUNNERS.get(stage.key)
    if runner is None:  # pragma: no cover - defensive, should be unreachable given the table above
        return StageResult(status="NOT_IMPLEMENTED", message=f"{stage.label} has no runner wired.")

    try:
        result = runner(episode, scene_number)
    except Exception as exc:  # pragma: no cover - safety net for the unexpected
        logger.exception("Stage %r failed for episode %s", stage.key, episode.episode_number)
        return StageResult(status="ERROR", message=f"{stage.label} failed: {exc}")

    if result.ok:
        from app.core.episodes import save_episode, set_episode_state

        if result.advance_state and episode.state != stage.target_state:
            set_episode_state(episode, stage.target_state)
        else:
            save_episode(episode)
    return result


# --------------------------- episode/scene resolution ---------------------------

def _get_episode_or_none(episode_number: int) -> "Episode | None":
    from app.core.episodes import get_episode

    return get_episode(episode_number)


def validate_scene(episode: "Episode", scene_number: int) -> "str | None":
    """Returns an error message if `scene_number` isn't a real scene on
    `episode`'s story analysis, else None. Never mutates anything."""
    scenes = (episode.story_analysis or {}).get("scenes") or []
    if not scenes:
        return f"Episode {episode.episode_number} has no scene breakdown yet -- run the story analysis first."
    numbers = sorted({s.get("scene_number") for s in scenes if s.get("scene_number") is not None})
    if scene_number not in numbers:
        return f"Episode {episode.episode_number} has no scene {scene_number} (found scenes: {numbers})."
    return None


# --------------------------- public dispatch ---------------------------

def run_stage_by_key(episode_number: int, stage_key: str, scene_number: "int | None" = None) -> str:
    """
    Runs exactly ONE named stage for one episode -- what every partial
    Command Center voice command ("Episode 5 di image banao", "Episode
    5 da video QC karo", ...) ultimately calls. Never runs any stage
    other than the one requested.
    """
    stage = get_stage(stage_key)
    if stage is None:  # pragma: no cover - defensive, all real callers pass a known key
        raise CommandCenterError(f"Unknown production stage {stage_key!r}.")

    episode = _get_episode_or_none(episode_number)
    if episode is None:
        return f"Episode {episode_number} has not been prepared yet."

    if scene_number is not None:
        problem = validate_scene(episode, scene_number)
        if problem:
            return problem

    result = _run_stage(episode, stage, scene_number)
    return f"Episode {episode_number} -- {stage.label}: {result.message}"


def run_pipeline(episode_number: int) -> str:
    """
    "Cyber Singh Episode <N> bana" -- runs every currently-available
    stage in order starting from wherever this episode's EpisodeState
    already is, stopping the instant it hits an unimplemented stage, a
    real error, a confirmation-required boundary, or nothing left to
    do. Resumable by construction: calling this again later re-reads
    the (already-persisted) current state via resolve_next_stage() and
    continues from there -- it never restarts from the beginning.
    """
    from app.core.episodes import get_or_create_episode

    episode = get_or_create_episode(episode_number)
    steps: list[str] = []

    for _ in range(_MAX_PIPELINE_STEPS):
        stage = resolve_next_stage(episode)
        if stage is None:
            if episode.state == EpisodeState.PUBLISHED:
                steps.append("Episode is fully complete and published.")
            elif episode.state == EpisodeState.FAILED:
                steps.append("Episode is in a FAILED state -- needs manual attention before resuming.")
            else:
                steps.append("Nothing further to do.")
            break

        if stage.requires_confirmation:
            steps.append(
                f'Ready for "{stage.label}" -- say "publish episode {episode_number}" to proceed '
                "(requires your explicit confirmation)."
            )
            break

        result = _run_stage(episode, stage)
        if result.ok:
            steps.append(f"{stage.label}: done.")
            continue
        steps.append(f"{stage.label}: {result.message}")
        break
    else:  # pragma: no cover - defensive, should be unreachable (state only moves forward)
        steps.append("Stopped after reaching the maximum number of pipeline steps for one request.")

    return f"Episode {episode_number} -- " + " ".join(steps)


def pipeline_status_text(episode_number: int) -> str:
    """
    "Episode <N> da status ki aa" -- a richer, stage-oriented status
    than the existing "check episode <N>" command (app/ai/orchestrator.py's
    _episode_status_text(), unchanged and untouched by this phase):
    current state, completed stages, current/next stage, why it's
    blocked (if it is), and whether approval/confirmation is the
    current gate. Strictly read-only -- never runs a stage, never
    mutates the episode.
    """
    from app.command_center.stages import STAGE_TABLE, completed_stages

    episode = _get_episode_or_none(episode_number)
    if episode is None:
        return f"Episode {episode_number} has not been prepared yet."

    state_label = episode.state.value.replace("_", " ").lower()
    done = completed_stages(episode)
    done_labels = ", ".join(s.label for s in done) if done else "none yet"

    next_stage = resolve_next_stage(episode)
    if next_stage is None:
        if episode.state == EpisodeState.PUBLISHED:
            tail = "All stages complete -- episode is published."
        elif episode.state == EpisodeState.FAILED:
            tail = "Episode is in a FAILED state and needs manual attention."
        else:
            tail = "Nothing further to do."
        return (
            f"Episode {episode_number} status: state is {state_label}; "
            f"completed stages: {done_labels}. {tail}"
        )

    approval_required = bool(next_stage.requires_confirmation)
    if not (episode.story_text or "").strip():
        reason = "no story text has been provided yet"
    elif not next_stage.implemented:
        reason = f"not implemented yet -- {next_stage.hint}"
    elif approval_required:
        reason = "requires your explicit confirmation to proceed"
    else:
        reason = "ready to attempt"

    return (
        f"Episode {episode_number} status: state is {state_label}; "
        f"completed stages: {done_labels}; "
        f"next stage: {next_stage.label} ({reason}); "
        f"approval required: {'yes' if approval_required else 'no'}."
    )


def _parse_requested_metadata_fields(fields_text: str) -> "set[str]":
    """Fixed, closed keyword scan over the already-matched `fields`
    capture group text (see app/ai/commands.py's episode_stage_metadata
    pattern) -- never a second, separate regex, and never derived from
    unconstrained voice input (the Command's own pattern already
    guaranteed only these known words could appear here)."""
    text = (fields_text or "").lower()
    if "metadata" in text:
        return {"title", "description", "caption", "hashtags"}
    requested = set()
    if "title" in text:
        requested.add("title")
    if "description" in text:
        requested.add("description")
    if "caption" in text:
        requested.add("caption")
    if "hashtag" in text:
        requested.add("hashtags")
    return requested or {"title", "description", "caption", "hashtags"}


def run_metadata_fields(episode_number: int, fields_text: str) -> str:
    """
    "Episode <N> da title banao" / "di caption banao" / "de hashtags
    banao" / "da title te caption banao" / "di YouTube description te
    hashtags banao" / "da complete metadata banao" -- generates ONLY
    the fields named in `fields_text`. Bypasses the uniform per-scene
    stage-runner contract entirely (metadata fields aren't scenes,
    exactly like "this image" bypasses it) but calls the SAME
    underlying app.metadata.tools.generate_episode_metadata() the full
    "metadata" stage uses -- no duplicate logic. Advances EpisodeState
    to CAPTION_READY only once every standard field is genuinely
    populated, exactly mirroring _run_stage()'s own rule (see
    _metadata_fully_complete()).
    """
    from app.metadata.tools import generate_episode_metadata

    episode = _get_episode_or_none(episode_number)
    if episode is None:
        return f"Episode {episode_number} has not been prepared yet."

    fields = _parse_requested_metadata_fields(fields_text)
    result = generate_episode_metadata(episode, fields)
    if result.status != "SUCCESS":
        return f"Episode {episode_number} metadata: {result.message}"

    from app.core.episodes import EpisodeState as _EpisodeState
    from app.core.episodes import save_episode, set_episode_state

    if _metadata_fully_complete(episode) and episode.state != _EpisodeState.CAPTION_READY:
        set_episode_state(episode, _EpisodeState.CAPTION_READY)
    else:
        save_episode(episode)

    return result.message


def resolve_image_to_video_reference(
    episode_number: "int | None", scene_number: "int | None"
) -> "tuple[Episode | None, int | None, str | None]":
    """
    Fail-closed resolution for "this image"/"is image ton video banao".
    Only proceeds when BOTH an episode number and a scene number were
    captured, unambiguously, from the SAME utterance, or resolved from
    the active session context. Returns (episode, scene_number, error_message);
    exactly one of (episode-with-scene) or error_message is meaningful.
    """
    if episode_number is None:
        return None, None, "Which episode and scene's image would you like to use? Please say the episode and scene number."

    episode = _get_episode_or_none(episode_number)
    if episode is None:
        return None, None, f"Episode {episode_number} has not been prepared yet."

    if scene_number is None:
        return episode, None, f"Which scene of episode {episode_number} would you like to use? Please say the scene number."

    problem = validate_scene(episode, scene_number)
    if problem:
        return episode, None, problem

    return episode, scene_number, None


# --------------------------- voice-facing wrappers ---------------------------
# Thin wrappers -- what app/ai/orchestrator.py's default_context() wires
# into CommandContext. Every one of these is either SAFE (status) or
# LOW_RISK (stage dispatch, pipeline run) EXCEPT voice_publish_request,
# which is the sole entry point wired to the CONFIRM_REQUIRED
# "episode_publish_request" Command -- see the module docstring.

def voice_run_pipeline(episode_number: int) -> str:
    return run_pipeline(episode_number)


def voice_run_stage(episode_number: int, stage_key: str, scene_number: "int | None" = None) -> str:
    return run_stage_by_key(episode_number, stage_key, scene_number)


def voice_pipeline_status(episode_number: int) -> str:
    return pipeline_status_text(episode_number)


def voice_generate_metadata_fields(episode_number: int, fields_text: str) -> str:
    return run_metadata_fields(episode_number, fields_text)


def voice_image_to_video(episode_number: "int | None", scene_number: "int | None") -> str:
    episode, scene, error = resolve_image_to_video_reference(episode_number, scene_number)
    if error:
        return error
    try:
        from app.knowledge.session import get_session_context
        get_session_context().set_active_scene(episode.episode_number, scene)
    except Exception:
        pass
    return run_stage_by_key(episode.episode_number, "video_generation", scene_number=scene)


def voice_publish_request(episode_number: int) -> str:
    """
    The ONLY function in this module that ever calls a real
    publish/upload action. Wired ONLY to the CONFIRM_REQUIRED
    "episode_publish_request" Command in app/ai/commands.py --
    app.ai.orchestrator.execute_command() intercepts that command BEFORE
    this function is ever called, requiring a real spoken "yes" first
    (app/security/confirmation.py). This function re-validates
    readiness for real at the moment of action (the same pattern
    app.youtube.tools.request_youtube_upload() already uses) rather
    than trusting whatever was true when confirmation was requested --
    never auto-confirms, never publishes merely because the episode was
    previously prepared.
    """
    from app.core.episodes import EpisodeState as _EpisodeState
    from app.core.episodes import set_episode_state
    from app.youtube.tools import request_youtube_upload

    episode = _get_episode_or_none(episode_number)
    if episode is None:
        return f"Episode {episode_number} has not been prepared yet."

    result = request_youtube_upload(episode)
    if result.ok:  # pragma: no cover - only reachable with a real, configured provider, which does not exist in this build
        set_episode_state(episode, _EpisodeState.UPLOAD_PENDING)
        return f"Episode {episode_number} publish requested: {result.message}"
    return f"Episode {episode_number} publish: {result.message}"


def voice_request_platform_publish(episode_number: int, platform: str) -> str:
    """
    Phase 23: the multi-platform sibling of voice_publish_request()
    above -- wired ONLY to the CONFIRM_REQUIRED
    "episode_publish_platform_request" Command in app/ai/commands.py,
    gated by the exact same, unmodified Phase 12 confirmation mechanism
    (a real spoken "yes", or a matching "Approve Episode <N> <platform>
    publish" -- see voice_approve_platform_publish() below). Dispatches
    to app.publishing.tools.request_platform_publish(), which itself
    only ever calls the EXISTING app.youtube.tools.request_youtube_upload()
    / app.social.tools.request_social_publish() -- never a new
    implementation, never a fabricated result. voice_publish_request()
    itself is left completely unchanged by this phase.
    """
    from app.core.episodes import EpisodeState as _EpisodeState
    from app.core.episodes import set_episode_state
    from app.publishing.tools import request_platform_publish

    episode = _get_episode_or_none(episode_number)
    if episode is None:
        return f"Episode {episode_number} has not been prepared yet."

    result = request_platform_publish(episode, platform)
    if result.ok:  # pragma: no cover - only reachable with a real, configured provider, which does not exist in this build
        set_episode_state(episode, _EpisodeState.UPLOAD_PENDING)
        return f"Episode {episode_number} publish to {platform} requested: {result.message}"
    return f"Episode {episode_number} publish to {platform}: {result.message}"


def voice_approve_platform_publish(episode_number: int, platform: "str | None" = None) -> str:
    """
    Phase 23 CRITICAL SECURITY AMENDMENT: "Approve Episode <N>
    <platform> publish". See app/publishing/approval.py's module
    docstring for the full rule this implements -- in short: this
    function NEVER creates, infers, or bypasses a confirmation. It only
    reads the CURRENTLY pending confirmation
    (app.security.confirmation.get_confirmation_store().get(), a
    read-only lookup against the EXISTING, unmodified store -- no
    parallel confirmation state of any kind) and, ONLY if
    app.publishing.approval.pending_matches_publish_request() confirms
    it is a real, still-valid PendingConfirmation for this EXACT episode
    number and platform's publish action, forwards to the EXISTING,
    unmodified app.ai.orchestrator.resolve_pending_confirmation(confirmed=True)
    -- the same function a real spoken "yes" already uses. Any mismatch
    (wrong episode, wrong platform, wrong action, nothing pending, or an
    expired pending confirmation) refuses safely and returns without
    calling resolve_pending_confirmation at all: no publish, no
    approval, no EpisodeState change, no new confirmation is ever
    created by this function.

    Phase 24: `platform=None` handles the bare "Episode <N> nu approve
    karo" phrasing -- see pending_matches_publish_request()'s docstring
    for why accepting no platform here stays exact-match safe (the
    confirmation store never holds more than one pending confirmation
    at a time, so there is no real platform to disambiguate).
    """
    from app.publishing.approval import pending_matches_publish_request
    from app.security.confirmation import get_confirmation_store

    pending = get_confirmation_store().get()
    if not pending_matches_publish_request(pending, episode_number, platform):
        if platform:
            return f"No pending publish request for Episode {episode_number} on {platform}."
        return f"No pending publish request for Episode {episode_number}."

    from app.ai.orchestrator import resolve_pending_confirmation

    result = resolve_pending_confirmation(confirmed=True, expected_id=pending.id)
    return result.response if result.ok else result.error


def voice_cancel_platform_publish(episode_number: int, platform: "str | None" = None) -> str:
    """
    Phase 24: "Cancel Episode <N> <platform> publish" /
    "Episode <N> <platform> publish cancel karo". The cancellation
    sibling of voice_approve_platform_publish() above -- reuses the
    EXACT same exact-match validator
    (app.publishing.approval.pending_matches_publish_request()) so a
    cancel can never be misapplied to a different episode/platform's
    pending request, then forwards to the EXISTING, unmodified
    app.ai.orchestrator.resolve_pending_confirmation(confirmed=False) --
    the same function a real spoken "no" already uses. This NEVER
    publishes, NEVER marks the episode PUBLISHED, and NEVER treats
    cancellation as approval: confirmed=False is passed explicitly and
    unconditionally whenever a match is found. Any mismatch (wrong
    episode, wrong platform, nothing pending, or an expired pending
    confirmation) refuses safely without touching the confirmation store
    at all.
    """
    from app.publishing.approval import pending_matches_publish_request
    from app.security.confirmation import get_confirmation_store

    pending = get_confirmation_store().get()
    if not pending_matches_publish_request(pending, episode_number, platform):
        if platform:
            return f"No pending publish request for Episode {episode_number} on {platform}."
        return f"No pending publish request for Episode {episode_number}."

    from app.ai.orchestrator import resolve_pending_confirmation

    result = resolve_pending_confirmation(confirmed=False, expected_id=pending.id)
    return result.response if result.ok else result.error


def voice_approval_preview(episode_number: int, platform: "str | None" = None) -> str:
    """
    Phase 24: "Episode <N> approval dikhao" / "Episode <N> publish
    approval status" / "Episode <N> <platform> approval status" --
    read-only, reuses app.approval.tools.build_approval_preview()
    unchanged. Never approves, never cancels, never creates or consumes
    a PendingConfirmation.
    """
    from app.approval.tools import build_approval_preview

    return build_approval_preview(episode_number, platform)


def voice_set_episode_visibility(episode_number: int, visibility: str) -> str:
    """
    Phase 24: "Episode <N> di visibility <private|unlisted|public>
    karo" -- LOW_RISK, local-only field write. Reuses
    app.approval.tools.set_episode_visibility() unchanged. Never
    publishes anything; the actual publish action stays gated by the
    EXISTING CONFIRM_REQUIRED "episode_publish_platform_request" /
    "episode_publish_request" commands regardless of visibility.
    """
    from app.approval.tools import set_episode_visibility

    return set_episode_visibility(episode_number, visibility)
