"""
Phase 10: social media workflow module for the CYBER SINGH EPISODES
workflow.

Same split as app/youtube/tools.py:

- SAFE / LOCAL: draft creation, caption preparation, per-platform
  metadata, and asset validation for an episode
  (app/core/episodes.py::Episode) -- no network call, no credentials.
  This is what the voice commands in app/ai/commands.py actually run.
- AUTHENTICATED: a clean provider boundary (SocialProvider) per
  platform. See NullSocialProvider below -- it NEVER fakes a publish,
  and NEVER uses browser automation to bypass a platform's real
  authentication or restrictions (app/browser/tools.py's automated
  browser is read-only navigation by design; it has no click/type/
  form-submit capability to even attempt that with). No platform's real
  credential scheme is implemented in this build -- every platform
  reports PROVIDER_NOT_CONFIGURED.

request_social_publish()/request_social_delete() are CONFIRM_REQUIRED
(publish) and HIGH_RISK+CONFIRM_REQUIRED (delete) in
app/security/permissions.py and are NEVER wired to a voice command --
no Command in app/ai/commands.py's registry references them, exactly
like Phase 7's delete_file and Phase 8's git_add/git_commit/git_push.
"""
from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING

from app.core.logging_setup import get_logger
from app.core.providers import ProviderResult

if TYPE_CHECKING:
    from app.core.episodes import Episode

logger = get_logger("social.tools")


class SocialPostState(str, Enum):
    DRAFT = "DRAFT"
    READY_TO_PUBLISH = "READY_TO_PUBLISH"
    PUBLISHED = "PUBLISHED"
    FAILED = "FAILED"


# The initial platform set from the spec. "X/Twitter" is addressed
# internally as "twitter" -- one canonical key, same platform.
PLATFORMS: tuple[str, ...] = ("instagram", "facebook", "linkedin", "twitter")


def validate_platform(platform: str) -> str:
    key = (platform or "").strip().lower()
    if key not in PLATFORMS:
        raise ValueError(
            f'"{platform}" is not a supported platform. Supported: {", ".join(PLATFORMS)}.'
        )
    return key


def validate_post_assets(post: dict) -> list[str]:
    """Returns a list of human-readable missing-requirement messages
    for one platform's draft post dict; an empty list means it's ready
    to publish (pending your explicit approval -- see the module
    docstring)."""
    problems: list[str] = []
    if not (post.get("caption") or "").strip():
        problems.append("caption is missing")
    video_path = post.get("video_path") or ""
    if not video_path or not Path(video_path).is_file():
        problems.append("video file is missing")
    # Thumbnails aren't required by every platform, so a missing one is
    # not a blocking problem -- just noted for the caller's awareness.
    return problems


def create_draft_post(episode: "Episode", platform: str, caption: str | None = None) -> dict:
    """
    Creates or updates `episode.social_posts[platform]` as a DRAFT,
    populated from the episode's caption/hashtags/assets unless an
    explicit `caption` override is given. Does not save the episode --
    callers save after any other changes.
    """
    key = validate_platform(platform)
    post = dict(episode.social_posts.get(key, {}))
    post["platform"] = key
    post["episode_id"] = episode.episode_id
    post["caption"] = caption if caption is not None else (post.get("caption") or episode.caption)
    post["hashtags"] = list(episode.hashtags)
    post["video_path"] = episode.video_path
    post["thumbnail_path"] = episode.thumbnail_path
    post["state"] = SocialPostState.DRAFT.value
    post["missing"] = []
    episode.social_posts[key] = post
    return post


def prepare_social_posts(episode: "Episode", platforms: list[str] | None = None) -> dict[str, dict]:
    """
    Creates/refreshes a draft post for each of `platforms` (default:
    every platform in PLATFORMS), validates its assets, and promotes it
    to READY_TO_PUBLISH when nothing is missing -- still just a local
    draft, never published. Does not save the episode -- callers save
    after any other changes.
    """
    target_platforms = platforms if platforms is not None else list(PLATFORMS)
    results: dict[str, dict] = {}
    for platform in target_platforms:
        post = create_draft_post(episode, platform)
        problems = validate_post_assets(post)
        post["missing"] = problems
        post["state"] = (
            SocialPostState.READY_TO_PUBLISH.value if not problems else SocialPostState.DRAFT.value
        )
        results[platform] = post
    return results


# --------------------------- provider boundary ---------------------------

class SocialProvider:
    """The full method surface a real per-platform adapter would
    implement. Only get_social_provider()'s returned instance is ever
    used elsewhere in the app."""

    def is_configured(self) -> bool:
        raise NotImplementedError

    def publish(self, post: dict) -> ProviderResult:
        raise NotImplementedError

    def delete(self, post_id: str) -> ProviderResult:
        raise NotImplementedError


class NullSocialProvider(SocialProvider):
    """
    The only provider implementation that exists right now, for every
    platform. Never fakes a publish, and never falls back to browser
    automation to work around the lack of one -- see the module
    docstring. No platform-specific OAuth/API credential scheme is
    defined in this build; adding a real adapter for a platform means
    implementing this interface for it, with that platform's own
    documented API and credential handling.
    """

    def __init__(self, platform: str):
        self.platform = platform

    def is_configured(self) -> bool:
        return False

    def publish(self, post: dict) -> ProviderResult:
        return ProviderResult(
            status="PROVIDER_NOT_CONFIGURED",
            message=(
                f"{self.platform.title()} is not connected -- no publishing "
                "provider is configured for this platform in this build."
            ),
        )

    def delete(self, post_id: str) -> ProviderResult:
        return ProviderResult(
            status="PROVIDER_NOT_CONFIGURED",
            message=(
                f"{self.platform.title()} is not connected -- no publishing "
                "provider is configured for this platform in this build."
            ),
        )


def get_social_provider(platform: str) -> SocialProvider:
    key = validate_platform(platform)
    return NullSocialProvider(key)


# --------------------- CONFIRM_REQUIRED / HIGH_RISK, unwired ---------------------
# Neither function below is referenced by any Command in
# app/ai/commands.py's registry -- see the module docstring.

def request_social_publish(episode: "Episode", platform: str) -> ProviderResult:
    """CONFIRM_REQUIRED (app/security/permissions.py: "social_publish").
    Not wired to any voice command."""
    key = validate_platform(platform)
    post = episode.social_posts.get(key)
    if post is None:
        return ProviderResult(status="ERROR", message=f"No draft post exists for {key}.")
    problems = validate_post_assets(post)
    if problems:
        return ProviderResult(
            status="ERROR", message=f"Post for {key} is not ready: " + "; ".join(problems)
        )
    return get_social_provider(key).publish(post)


def request_social_delete(platform: str, post_id: str) -> ProviderResult:
    """HIGH_RISK + CONFIRM_REQUIRED (app/security/permissions.py:
    "social_delete"). Not wired to any voice command, and stays that
    way until Phase 12's confirmation UI exists."""
    return get_social_provider(platform).delete(post_id)


# --------------------------- voice-facing wrapper ---------------------------

def voice_prepare_social_posts(episode_number: int) -> str:
    from app.core.episodes import get_episode, save_episode

    episode = get_episode(episode_number)
    if episode is None:
        return f"Episode {episode_number} has not been prepared yet."
    results = prepare_social_posts(episode)
    save_episode(episode)
    summary = ", ".join(f"{p} {r['state'].lower()}" for p, r in sorted(results.items()))
    return f"Social posts prepared for episode {episode_number}: {summary}."
