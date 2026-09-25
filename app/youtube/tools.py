"""
Phase 9: YouTube module for the CYBER SINGH EPISODES workflow.

Two layers, split the same way every other tools module in this
project is:

- SAFE / LOCAL: asset/metadata validation and readiness reporting for
  an episode (app/core/episodes.py::Episode) -- no network call, no
  credentials, nothing external touched. This is what the voice
  commands in app/ai/commands.py actually run.
- AUTHENTICATED: a clean provider boundary (YouTubeProvider) for the
  real YouTube Data API. See NullYouTubeProvider below -- it NEVER
  fakes an upload, NEVER claims YouTube is connected, and NEVER
  attempts browser-based publishing. If real OAuth credentials
  (YOUTUBE_CLIENT_ID/SECRET/REFRESH_TOKEN in .env) aren't all set, or
  even if they are, every write action returns a PROVIDER_NOT_CONFIGURED
  / NOT_IMPLEMENTED ProviderResult -- this build does not include a
  real YouTube Data API client (that needs the
  google-api-python-client / google-auth-oauthlib packages and a real,
  tested OAuth flow, neither of which exist here yet).

request_youtube_upload()/request_youtube_delete() are CONFIRM_REQUIRED
(upload) and HIGH_RISK+CONFIRM_REQUIRED (delete) in
app/security/permissions.py and are NEVER wired to a voice command --
no Command in app/ai/commands.py's registry references them, exactly
like Phase 7's delete_file and Phase 8's git_add/git_commit/git_push.
They exist so the provider boundary is real and testable, and so a
future Phase 12 confirmation UI has something to call.
"""
from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING

from app.core.config import settings
from app.core.logging_setup import get_logger
from app.core.providers import ProviderResult

if TYPE_CHECKING:
    from app.core.episodes import Episode

logger = get_logger("youtube.tools")


class YouTubeReadinessStatus(str, Enum):
    NOT_READY = "NOT_READY"
    READY_TO_UPLOAD = "READY_TO_UPLOAD"
    UPLOAD_PENDING = "UPLOAD_PENDING"
    UPLOADED = "UPLOADED"
    PUBLISHED = "PUBLISHED"
    FAILED = "FAILED"


# Once an episode has reached one of these, revalidating its assets
# must never regress the stored status back to NOT_READY/READY_TO_UPLOAD
# -- an already-uploaded episode stays "uploaded" even if, say, the
# thumbnail file is later moved.
_ADVANCED_STATUSES = {
    YouTubeReadinessStatus.UPLOAD_PENDING.value,
    YouTubeReadinessStatus.UPLOADED.value,
    YouTubeReadinessStatus.PUBLISHED.value,
}


def validate_episode_for_youtube(episode: "Episode") -> list[str]:
    """Returns a list of human-readable missing-requirement messages;
    an empty list means the episode has everything YouTube needs."""
    problems: list[str] = []
    if not episode.video_path or not Path(episode.video_path).is_file():
        problems.append("final MP4 video file is missing")
    if not episode.thumbnail_path or not Path(episode.thumbnail_path).is_file():
        problems.append("thumbnail image is missing")
    if not (episode.title or "").strip():
        problems.append("title is missing")
    if not (episode.description or "").strip() and not (episode.caption or "").strip():
        problems.append("description/caption is missing")
    return problems


def check_episode_youtube_status(episode: "Episode") -> str:
    """Computes (and persists onto `episode.youtube_status`) the
    episode's current YouTube readiness, without regressing an
    already-advanced status -- see _ADVANCED_STATUSES above. Does not
    save the episode itself; callers save after any other changes."""
    if episode.youtube_status in _ADVANCED_STATUSES:
        return episode.youtube_status
    problems = validate_episode_for_youtube(episode)
    status = (
        YouTubeReadinessStatus.READY_TO_UPLOAD.value
        if not problems
        else YouTubeReadinessStatus.NOT_READY.value
    )
    episode.youtube_status = status
    return status


def prepare_youtube_metadata(episode: "Episode") -> dict:
    """Builds the title/description/tags/thumbnail a real upload would
    use -- never sent anywhere, never published, just assembled from
    what the episode package already has."""
    return {
        "title": episode.title,
        "description": episode.description or episode.caption,
        "tags": list(episode.tags),
        "hashtags": list(episode.hashtags),
        "thumbnail_path": episode.thumbnail_path,
        "video_path": episode.video_path,
    }


# --------------------------- provider boundary ---------------------------

class YouTubeProvider:
    """
    The full method surface a real YouTube Data API adapter would
    implement. Only get_youtube_provider()'s returned instance is ever
    used elsewhere in the app -- callers never reference a concrete
    provider class directly, so a real adapter can be dropped in later
    with no changes anywhere else.
    """

    def is_configured(self) -> bool:
        raise NotImplementedError

    def upload_video(self, episode: "Episode", visibility: str = "private") -> ProviderResult:
        raise NotImplementedError

    def set_title(self, video_id: str, title: str) -> ProviderResult:
        raise NotImplementedError

    def set_description(self, video_id: str, description: str) -> ProviderResult:
        raise NotImplementedError

    def upload_thumbnail(self, video_id: str, thumbnail_path: str) -> ProviderResult:
        raise NotImplementedError

    def set_visibility(self, video_id: str, visibility: str) -> ProviderResult:
        raise NotImplementedError

    def publish(self, video_id: str) -> ProviderResult:
        raise NotImplementedError

    def delete_video(self, video_id: str) -> ProviderResult:
        raise NotImplementedError


class NullYouTubeProvider(YouTubeProvider):
    """
    The only provider implementation that exists right now. Never
    fakes success -- every write action reports exactly why it can't
    run: either no credentials are configured at all, or (credentials
    aside) a real YouTube Data API client isn't implemented in this
    build yet. See the module docstring for what a real adapter needs.
    """

    def is_configured(self) -> bool:
        return bool(
            settings.youtube_client_id
            and settings.youtube_client_secret
            and settings.youtube_refresh_token
        )

    def _result(self) -> ProviderResult:
        if not self.is_configured():
            return ProviderResult(
                status="PROVIDER_NOT_CONFIGURED",
                message=(
                    "YouTube is not connected. Set YOUTUBE_CLIENT_ID, "
                    "YOUTUBE_CLIENT_SECRET, and YOUTUBE_REFRESH_TOKEN in "
                    ".env to connect a YouTube account."
                ),
            )
        return ProviderResult(
            status="NOT_IMPLEMENTED",
            message=(
                "YouTube credentials are configured, but a real YouTube "
                "Data API client is not implemented in this build yet -- "
                "no upload/publish/delete was attempted."
            ),
        )

    def upload_video(self, episode: "Episode", visibility: str = "private") -> ProviderResult:
        return self._result()

    def set_title(self, video_id: str, title: str) -> ProviderResult:
        return self._result()

    def set_description(self, video_id: str, description: str) -> ProviderResult:
        return self._result()

    def upload_thumbnail(self, video_id: str, thumbnail_path: str) -> ProviderResult:
        return self._result()

    def set_visibility(self, video_id: str, visibility: str) -> ProviderResult:
        return self._result()

    def publish(self, video_id: str) -> ProviderResult:
        return self._result()

    def delete_video(self, video_id: str) -> ProviderResult:
        return self._result()


def get_youtube_provider() -> YouTubeProvider:
    return NullYouTubeProvider()


# --------------------- CONFIRM_REQUIRED / HIGH_RISK, unwired ---------------------
# Neither function below is referenced by any Command in
# app/ai/commands.py's registry -- see the module docstring.

def request_youtube_upload(episode: "Episode", visibility: str = "private") -> ProviderResult:
    """CONFIRM_REQUIRED (app/security/permissions.py: "youtube_upload").
    Not wired to any voice command."""
    problems = validate_episode_for_youtube(episode)
    if problems:
        return ProviderResult(
            status="ERROR",
            message="Episode is not ready to upload: " + "; ".join(problems),
        )
    provider = get_youtube_provider()
    return provider.upload_video(episode, visibility=visibility)


def request_youtube_publish(video_id: str) -> ProviderResult:
    """CONFIRM_REQUIRED (app/security/permissions.py: "youtube_publish").
    Not wired to any voice command."""
    return get_youtube_provider().publish(video_id)


def request_youtube_delete(video_id: str) -> ProviderResult:
    """HIGH_RISK + CONFIRM_REQUIRED (app/security/permissions.py:
    "youtube_delete"). Not wired to any voice command, and stays that
    way until Phase 12's confirmation UI exists."""
    return get_youtube_provider().delete_video(video_id)


# --------------------------- voice-facing wrappers ---------------------------
# Thin SAFE wrappers -- what app/ai/orchestrator.py's default_context()
# wires into CommandContext. Both only read/update local episode state;
# neither ever calls request_youtube_upload/publish/delete above.

def voice_check_youtube_ready(episode_number: int) -> str:
    from app.core.episodes import get_episode, save_episode

    episode = get_episode(episode_number)
    if episode is None:
        return f"Episode {episode_number} has not been prepared yet."
    status = check_episode_youtube_status(episode)
    save_episode(episode)
    if status == YouTubeReadinessStatus.READY_TO_UPLOAD.value:
        return f"Episode {episode_number} is ready to upload to YouTube."
    if status in _ADVANCED_STATUSES:
        return f"Episode {episode_number} is already {status.replace('_', ' ').lower()}."
    problems = validate_episode_for_youtube(episode)
    return f"Episode {episode_number} is not ready to upload: {'; '.join(problems)}."


def voice_prepare_youtube_upload(episode_number: int) -> str:
    from app.core.episodes import get_episode, save_episode

    episode = get_episode(episode_number)
    if episode is None:
        return f"Episode {episode_number} has not been prepared yet."
    problems = validate_episode_for_youtube(episode)
    if problems:
        return f"Cannot prepare YouTube upload for episode {episode_number}: {'; '.join(problems)}."
    metadata = prepare_youtube_metadata(episode)
    if episode.youtube_status not in _ADVANCED_STATUSES:
        episode.youtube_status = YouTubeReadinessStatus.READY_TO_UPLOAD.value
    save_episode(episode)
    return (
        f'YouTube metadata prepared for episode {episode_number}: title "{metadata["title"]}". '
        "It's ready to upload -- actually publishing requires confirmation, "
        "which isn't wired up yet."
    )
