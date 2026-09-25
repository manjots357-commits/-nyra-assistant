"""
Shared episode workflow state model for the CYBER SINGH EPISODES
production pipeline -- the foundation both app/youtube/tools.py and
app/social/tools.py build on (Phase 9/10).

The full pipeline this models:

    Episode Story -> AI analyzes story -> Scene breakdown ->
    Image prompts -> Generate images -> Image quality check ->
    Generate videos -> Video quality check -> DaVinci Resolve edit ->
    Sound + Color -> Thumbnail -> Caption + metadata -> Export MP4 ->
    Ready to Upload -> YouTube / Social publishing

Only the STATE MODEL and local persistence live here. The actual AI
analysis, image/video generation, quality checks, and DaVinci editing
are NOT implemented by this module (see app/core/providers.py and each
future phase's own provider boundary) -- this module only tracks where
an episode currently stands in that pipeline, one EpisodeState at a
time, and stores/retrieves that record. Nothing here talks to YouTube,
a social platform, or an external service of any kind.

One SQLite row per episode (see app/core/database.py's `episodes`
table), the whole Episode record kept as one JSON blob rather than a
wide column list, so the workflow can grow new fields later without a
schema migration.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum

from app.core.database import get_connection
from app.core.logging_setup import get_logger

logger = get_logger("core.episodes")


class EpisodeError(Exception):
    """An episode-workflow operation was given invalid input (e.g. an
    unrecognized state name). Never raised for "not ready yet" --
    that's a normal, reportable condition (see validate_* functions in
    app/youtube/tools.py and app/social/tools.py), not an error."""


class EpisodeState(str, Enum):
    STORY_RECEIVED = "STORY_RECEIVED"
    ANALYZING = "ANALYZING"
    ANALYSIS_COMPLETE = "ANALYSIS_COMPLETE"
    SCENE_BREAKDOWN_COMPLETE = "SCENE_BREAKDOWN_COMPLETE"
    IMAGE_PROMPTS_READY = "IMAGE_PROMPTS_READY"
    IMAGES_GENERATED = "IMAGES_GENERATED"
    IMAGE_QC_COMPLETE = "IMAGE_QC_COMPLETE"
    VIDEOS_GENERATED = "VIDEOS_GENERATED"
    VIDEO_QC_COMPLETE = "VIDEO_QC_COMPLETE"
    DAVINCI_EDIT_READY = "DAVINCI_EDIT_READY"
    SOUND_COLOR_COMPLETE = "SOUND_COLOR_COMPLETE"
    THUMBNAIL_READY = "THUMBNAIL_READY"
    CAPTION_READY = "CAPTION_READY"
    EXPORT_COMPLETE = "EXPORT_COMPLETE"
    READY_TO_UPLOAD = "READY_TO_UPLOAD"
    UPLOAD_PENDING = "UPLOAD_PENDING"
    UPLOADED = "UPLOADED"
    PUBLISHED = "PUBLISHED"
    FAILED = "FAILED"


# Which EpisodeState transitions fire an automatic local desktop
# notification (see app/notifications/tools.py), and which named event
# each one maps to. Deliberately covers only unambiguous forward
# progress -- FAILED is intentionally NOT auto-mapped here, since
# "failed" doesn't say what failed; a future real upload/generation
# provider should call notifications.tools.notify() directly with a
# specific, accurate event instead of relying on a generic mapping.
STATE_NOTIFICATION_EVENTS: dict[EpisodeState, str] = {
    EpisodeState.ANALYSIS_COMPLETE: "episode_analysis_complete",
    EpisodeState.SCENE_BREAKDOWN_COMPLETE: "scene_breakdown_complete",
    EpisodeState.IMAGE_PROMPTS_READY: "image_prompts_ready",
    EpisodeState.IMAGES_GENERATED: "images_generated",
    EpisodeState.IMAGE_QC_COMPLETE: "image_qc_complete",
    EpisodeState.VIDEOS_GENERATED: "videos_generated",
    EpisodeState.VIDEO_QC_COMPLETE: "video_qc_complete",
    EpisodeState.DAVINCI_EDIT_READY: "davinci_edit_ready",
    EpisodeState.SOUND_COLOR_COMPLETE: "sound_color_complete",
    EpisodeState.THUMBNAIL_READY: "thumbnail_ready",
    EpisodeState.CAPTION_READY: "caption_ready",
    EpisodeState.EXPORT_COMPLETE: "mp4_export_complete",
    EpisodeState.READY_TO_UPLOAD: "episode_ready_to_upload",
    EpisodeState.UPLOAD_PENDING: "upload_started",
    EpisodeState.UPLOADED: "upload_completed",
}


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Episode:
    """
    The full production record for one Cyber Singh episode. Every
    field the spec's episode package requires is here; `social_posts`
    and `youtube_status` are populated by app/social/tools.py and
    app/youtube/tools.py respectively, not by this module.
    """
    episode_id: str
    episode_number: int
    episode_name: str = ""
    state: EpisodeState = EpisodeState.STORY_RECEIVED
    story_text: str = ""
    video_path: str = ""
    thumbnail_path: str = ""
    title: str = ""
    description: str = ""
    caption: str = ""
    hashtags: list = field(default_factory=list)
    tags: list = field(default_factory=list)
    platform_metadata: dict = field(default_factory=dict)
    # "NOT_READY" | "READY_TO_UPLOAD" | "UPLOAD_PENDING" | "UPLOADED" |
    # "PUBLISHED" | "FAILED" -- see app/youtube/tools.py::YouTubeReadinessStatus.
    youtube_status: str = "NOT_READY"
    # platform -> {"caption", "hashtags", "video_path", "thumbnail_path",
    # "state", "missing"} -- see app/social/tools.py.
    social_posts: dict = field(default_factory=dict)
    # "private" | "unlisted" | "public" -- the visibility to use when this
    # episode is actually published. Defaults to the safest option; only
    # changed by an explicit, separate voice command (Phase 24). See
    # app/approval/tools.py.
    visibility: str = "private"
    # {} until a real AI provider has actually analyzed the story; then
    # StoryAnalysis.to_dict() -- summary, characters, locations, scenes
    # (each with description/narration/visual_direction/image_prompt/
    # video_prompt/estimated_duration_seconds). See app/story/tools.py.
    # Never populated with fabricated content -- only ever written after
    # a real provider call returns SUCCESS.
    story_analysis: dict = field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        d["state"] = self.state.value if isinstance(self.state, EpisodeState) else self.state
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Episode":
        d = dict(d)
        state = d.get("state", EpisodeState.STORY_RECEIVED.value)
        d["state"] = state if isinstance(state, EpisodeState) else EpisodeState(state)
        return cls(**d)


def _episode_id(episode_number: int) -> str:
    return f"episode-{int(episode_number)}"


def get_episode(episode_number: int) -> Episode | None:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT data_json FROM episodes WHERE episode_id = ?",
            (_episode_id(episode_number),),
        ).fetchone()
    if row is None:
        return None
    return Episode.from_dict(json.loads(row["data_json"]))


def list_episodes() -> list[Episode]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT data_json FROM episodes ORDER BY episode_id"
        ).fetchall()
    return [Episode.from_dict(json.loads(r["data_json"])) for r in rows]


def save_episode(episode: Episode) -> Episode:
    episode.updated_at = _utcnow()
    if not episode.created_at:
        episode.created_at = episode.updated_at
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO episodes (episode_id, data_json, created_at, updated_at) "
            "VALUES (?, ?, ?, ?) "
            "ON CONFLICT(episode_id) DO UPDATE SET "
            "data_json = excluded.data_json, updated_at = excluded.updated_at",
            (
                episode.episode_id,
                json.dumps(episode.to_dict()),
                episode.created_at,
                episode.updated_at,
            ),
        )
    return episode


def get_or_create_episode(episode_number: int, episode_name: str = "") -> Episode:
    existing = get_episode(episode_number)
    if existing is not None:
        return existing
    now = _utcnow()
    episode = Episode(
        episode_id=_episode_id(episode_number),
        episode_number=int(episode_number),
        episode_name=episode_name,
        created_at=now,
        updated_at=now,
    )
    save_episode(episode)
    logger.info("Created new episode record: %s", episode.episode_id)
    return episode


def set_episode_state(
    episode: Episode, new_state: "EpisodeState | str", notify: bool = True
) -> Episode:
    """
    Advance `episode` to `new_state`, persist it, and (by default) fire
    the matching local desktop notification if one is mapped in
    STATE_NOTIFICATION_EVENTS -- never raises on the notification step
    (app.notifications.tools.notify() already never raises; this is
    belt-and-suspenders so a notification problem can NEVER stop the
    state save that actually matters).

    Raises EpisodeError if `new_state` isn't a real EpisodeState value.
    """
    if isinstance(new_state, EpisodeState):
        state = new_state
    else:
        try:
            state = EpisodeState(new_state)
        except ValueError:
            raise EpisodeError(f"{new_state!r} is not a valid episode state.") from None

    episode.state = state
    save_episode(episode)
    logger.info("Episode %s -> %s", episode.episode_id, state.value)

    if notify:
        event = STATE_NOTIFICATION_EVENTS.get(state)
        if event:
            try:
                from app.notifications.tools import notify as send_notification

                send_notification(event, f"{episode.episode_name or episode.episode_id}")
            except Exception as exc:  # pragma: no cover - defensive, must never break state save
                logger.warning("Notification for state %s failed: %s", state.value, exc)

    return episode


# --------------------------- voice-facing wrapper ---------------------------
# Thin SAFE wrapper -- what app/ai/orchestrator.py's default_context()
# wires into CommandContext for "prepare Cyber Singh episode <N>". Only
# ensures a local episode record exists; touches nothing external.

def voice_prepare_episode(episode_number: int) -> str:
    episode = get_or_create_episode(episode_number)
    state_label = episode.state.value.replace("_", " ").title()
    return f'Episode {episode_number} is set up. Current state: {state_label}.'
