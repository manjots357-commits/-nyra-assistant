"""
Phase 25: CYBER SINGH COMMAND CENTER -- the authoritative production
stage table.

This module is deliberately pure and dependency-light: it only imports
app.core.episodes (for EpisodeState -- the ONE existing state machine
this whole package reads and drives; nothing here defines a second one)
and has NO knowledge of app.story/app.youtube/app.social/app.core.davinci
-- those are wired in app/command_center/tools.py instead, exactly the
same layering reason app/ai/orchestrator.py's _episode_status_text()
lives outside app/core/episodes.py (see that module's own docstring).

The 16-stage production pipeline this table represents (per the Phase
25 spec):

    1. Story                 9. DaVinci Edit
    2. AI Analysis           10. Edit / Sound / Color
    3. Script / Scenes       11. Thumbnail
    4. Image Prompts         12. Title / Caption / Hashtags
    5. Image Generation      13. Final MP4 Export
    6. Image Quality Check   14. Approval
    7. Video Generation      15. YouTube / Social Publish
    8. Video Quality Check   16. Published

Every stage's `target_state` is one of app.core.episodes.EpisodeState's
EXISTING 19 values -- no new state is invented anywhere in this
package. `implemented=True` means "a real function exists in this
codebase for this stage" (wired in tools.py's _RUNNERS), NOT "this
stage will currently succeed" -- e.g. "ai_analysis" is implemented
(app.story.tools.request_story_analysis is real and callable) but will
report PROVIDER_NOT_CONFIGURED/NOT_IMPLEMENTED until a real AI provider
is configured, exactly as Phase 16 already documents. `implemented=False`
stages (image/video generation and QC, sound/color, thumbnail,
metadata, export, "published") have NO backing module at all yet --
Phases 17-22, 25 -- and are reported as such, never faked.

`requires_confirmation=True` (currently just "publish" and "published")
marks stages whose real action is CONFIRM_REQUIRED/HIGH_RISK in
app/security/permissions.py -- app/command_center/tools.py's
run_pipeline()/run_stage_by_key() both refuse to dispatch these through
the ordinary stage-runner path (see that module's module docstring and
its security-boundary tests) -- the ONLY way to actually attempt one is
the separate, real CONFIRM_REQUIRED "episode_publish_request" Command,
gated by the existing app/security/confirmation.py mechanism exactly
like every other protected action in this project.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.core.episodes import EpisodeState

# The fixed, honest result vocabulary every stage runner in
# app/command_center/tools.py reports through -- a superset of
# app.core.providers.ProviderResult's own PROVIDER_STATUSES (every
# provider-backed stage's ProviderResult passes straight through
# unchanged) plus BLOCKED, for the very common "a real capability
# exists but a required precondition/input is missing right now" case
# a multi-stage pipeline needs that a single provider boundary doesn't.
STAGE_STATUSES = (
    "SUCCESS",
    "NOT_IMPLEMENTED",
    "PROVIDER_NOT_CONFIGURED",
    "BLOCKED",
    "CONFIRM_REQUIRED",
    "ERROR",
)


@dataclass
class StageResult:
    status: str
    message: str
    data: dict = field(default_factory=dict)
    # Whether a genuine SUCCESS should advance the whole episode's
    # EpisodeState to this stage's target_state. Defaults to True,
    # preserving every Phase 25 stage's original all-or-nothing
    # behavior unchanged. A stage whose real unit of work is smaller
    # than "the whole episode" (Phase 17's per-scene image generation,
    # and any future per-scene stage) sets this to False on an
    # individual SUCCESS that hasn't yet completed every scene, so
    # app/command_center/tools.py::_run_stage() still persists the real
    # progress made but does not claim the overall stage is done until
    # it genuinely is.
    advance_state: bool = True

    def __post_init__(self) -> None:
        if self.status not in STAGE_STATUSES:
            raise ValueError(
                f"Unknown stage status {self.status!r}; must be one of {STAGE_STATUSES}."
            )

    @property
    def ok(self) -> bool:
        return self.status == "SUCCESS"


@dataclass
class Stage:
    key: str
    order: int
    label: str
    target_state: EpisodeState
    implemented: bool
    requires_confirmation: bool = False
    hint: str = ""  # only meaningful when implemented=False -- e.g. "Phase 17"


# One entry per pipeline stage, in strict pipeline order. target_state
# values are strictly increasing in EpisodeState's own declared order
# (see _state_index() below) -- this table only ever SELECTS which
# already-declared state to aim for next, never invents one.
STAGE_TABLE: tuple[Stage, ...] = (
    Stage("story", 1, "Story", EpisodeState.STORY_RECEIVED, implemented=True),
    Stage("ai_analysis", 2, "AI Analysis", EpisodeState.ANALYSIS_COMPLETE, implemented=True),
    Stage("scenes", 3, "Script / Scenes", EpisodeState.SCENE_BREAKDOWN_COMPLETE, implemented=True),
    Stage("image_prompts", 4, "Image Prompts", EpisodeState.IMAGE_PROMPTS_READY, implemented=True),
    # Real (Phase 17): app.image.tools.generate_scene_image(). A single
    # scene's genuine SUCCESS does not by itself advance the whole
    # episode to IMAGES_GENERATED -- see StageResult.advance_state and
    # app/command_center/tools.py's runner for this stage.
    Stage("image_generation", 5, "Image Generation", EpisodeState.IMAGES_GENERATED, implemented=True),
    # Real (Phase 18): app.image.qc.run_scene_image_qc(). A single
    # scene's genuine SUCCESS does not by itself advance the whole
    # episode to IMAGE_QC_COMPLETE -- see StageResult.advance_state and
    # app/command_center/tools.py's runner for this stage.
    Stage("image_qc", 6, "Image Quality Check", EpisodeState.IMAGE_QC_COMPLETE, implemented=True),
    # Real (Phase 19): app.video.tools.generate_scene_video(). A single
    # scene's genuine SUCCESS does not by itself advance the whole
    # episode to VIDEOS_GENERATED -- see StageResult.advance_state and
    # app/command_center/tools.py's runner for this stage.
    Stage("video_generation", 7, "Video Generation", EpisodeState.VIDEOS_GENERATED, implemented=True),
    # Real (Phase 20): app.video.qc.run_scene_video_qc(). A single
    # scene's genuine SUCCESS does not by itself advance the whole
    # episode to VIDEO_QC_COMPLETE -- see StageResult.advance_state and
    # app/command_center/tools.py's runner for this stage.
    Stage("video_qc", 8, "Video Quality Check", EpisodeState.VIDEO_QC_COMPLETE, implemented=True),
    # Real, read-only Resolve-connection check (app/core/davinci.py) --
    # NEVER claims an edit was performed; a human finishes the actual
    # edit in Resolve itself (see that module's own docstring).
    Stage("davinci", 9, "DaVinci Edit", EpisodeState.DAVINCI_EDIT_READY, implemented=True),
    Stage("sound_color", 10, "Edit / Sound / Color", EpisodeState.SOUND_COLOR_COMPLETE, implemented=False, hint="Phase 21"),
    # Real (Phase 22): app.thumbnail.tools.generate_episode_thumbnail(),
    # reusing Phase 17's exact image-generation provider boundary. Never
    # regenerates/overwrites an existing valid thumbnail -- see that
    # module's docstring.
    Stage("thumbnail", 11, "Thumbnail", EpisodeState.THUMBNAIL_READY, implemented=True),
    # Real (Phase 22): app.metadata.tools.generate_episode_metadata() --
    # deterministic, template-based composition from real story data, no
    # AI provider needed. A single field's genuine SUCCESS does not by
    # itself advance the whole episode to CAPTION_READY -- see
    # StageResult.advance_state and app/command_center/tools.py's runner
    # for this stage.
    Stage("metadata", 12, "Title / Caption / Hashtags", EpisodeState.CAPTION_READY, implemented=True),
    Stage("export", 13, "Final MP4 Export", EpisodeState.EXPORT_COMPLETE, implemented=False, hint="Phase 21/25 (no export capability exists yet)"),
    # Real local validation, reusing app.youtube.tools's existing
    # readiness check -- no new logic, just composed here.
    Stage("approval", 14, "Approval", EpisodeState.READY_TO_UPLOAD, implemented=True),
    # CONFIRM_REQUIRED: real (app.youtube.tools.request_youtube_upload),
    # but only ever reachable through the separate, gated
    # "episode_publish_request" Command -- never through the ordinary
    # stage-runner path. See tools.py's module docstring.
    Stage("publish", 15, "YouTube / Social Publish", EpisodeState.UPLOAD_PENDING, implemented=True, requires_confirmation=True),
    Stage(
        "published", 16, "Published", EpisodeState.PUBLISHED,
        implemented=False, requires_confirmation=True,
        hint="no upload has ever completed in this build (no real YouTube/social provider exists)",
    ),
)

_STAGE_BY_KEY: dict[str, Stage] = {s.key: s for s in STAGE_TABLE}
_STATE_ORDER: list[EpisodeState] = list(EpisodeState)


def get_stage(key: str) -> "Stage | None":
    return _STAGE_BY_KEY.get(key)


def _state_index(state: EpisodeState) -> int:
    return _STATE_ORDER.index(state)


def resolve_next_stage(episode) -> "Stage | None":
    """
    Pure function: given an Episode (app.core.episodes.Episode), return
    the next Stage it needs, or None if there is nothing further to do
    (PUBLISHED -- fully done -- or FAILED -- terminal, needs human
    intervention, never auto-resumed).

    Uses EpisodeState's own declared order as the ordinal ruler (via
    _state_index()) rather than a separately hand-maintained number, so
    this can never drift out of sync with the enum itself.
    """
    if episode.state == EpisodeState.FAILED:
        return None
    if not (episode.story_text or "").strip():
        return STAGE_TABLE[0]

    current_index = _state_index(episode.state)
    for stage in STAGE_TABLE:
        if _state_index(stage.target_state) > current_index:
            return stage
    return None


def completed_stages(episode) -> list[Stage]:
    """Every stage strictly before the next required one -- by
    construction of resolve_next_stage()'s linear scan, all of these
    have already had their target_state reached."""
    next_stage = resolve_next_stage(episode)
    if next_stage is None:
        if episode.state == EpisodeState.FAILED:
            return []
        return list(STAGE_TABLE)
    return [s for s in STAGE_TABLE if s.order < next_stage.order]
