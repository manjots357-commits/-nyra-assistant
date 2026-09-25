"""
Phase 23: Publishing Center for the CYBER SINGH EPISODES workflow.

Unifies YouTube (app.youtube.tools) and the 4 social platforms
(app.social.tools) behind ONE per-platform capability/status interface
and ONE publish-request dispatcher -- reuses those EXISTING provider
boundaries entirely; does NOT reimplement or duplicate them, and does
NOT integrate any real platform API/OAuth client. No real credential
scheme is implemented for any platform in this build -- every platform
reports PROVIDER_NOT_CONFIGURED, exactly as it already did before this
phase (Phase 9/10). Never uses browser automation to bypass a
platform's real authentication or restrictions.

Publishing is CONFIRM_REQUIRED (app/security/permissions.py:
"episode_publish_platform_request"), gated by the EXISTING, unmodified
Phase 12 confirmation mechanism (app/security/confirmation.py) -- see
app/command_center/tools.py for the actual voice wiring and
app/publishing/approval.py for the Phase 23 security amendment's
exact-match approval validator ("Approve Episode <N> <platform>
publish"). Deleting published content stays HIGH_RISK + CONFIRM_REQUIRED
and unwired, exactly like every other bulk/irreversible action in this
project (delete_file, git_push, youtube_delete, social_delete, ...) --
this phase does not wire a delete-approval path.

Never logs secrets, OAuth tokens, passwords, or private credentials --
nothing here ever reads or constructs one; every provider call below
delegates entirely to the existing Null* providers, which never touch
a credential (they only ever check whether one is *configured*).
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from app.core.logging_setup import get_logger
from app.core.providers import ProviderResult

if TYPE_CHECKING:
    from app.core.episodes import Episode

logger = get_logger("publishing.tools")

# YouTube plus the 4 social platforms app.social.tools already defines.
# "x" is accepted as an input alias for "twitter" (see normalize_platform())
# -- one canonical key internally, same as app.social.tools's own
# "X/Twitter is addressed internally as twitter" convention.
PUBLISH_PLATFORMS: tuple[str, ...] = ("youtube", "instagram", "facebook", "linkedin", "twitter")


class PublishingError(Exception):
    """A publishing operation was given invalid input. Caught by
    app/ai/orchestrator.py's generic error handler exactly like every
    other *Error type in this project -- never a crash, never silent."""


def normalize_platform(platform: str) -> str:
    key = (platform or "").strip().lower()
    if key == "x":
        key = "twitter"
    return key


def is_supported_platform(platform: str) -> bool:
    return normalize_platform(platform) in PUBLISH_PLATFORMS


def get_platform_capability(platform: str) -> dict:
    """
    Real, live capability/status info for one platform -- reuses the
    EXISTING provider boundaries' own is_configured() checks; never
    fakes "configured". Never raises.
    """
    key = normalize_platform(platform)
    if key == "youtube":
        from app.youtube.tools import get_youtube_provider

        provider = get_youtube_provider()
        return {"platform": "youtube", "supported": True, "configured": provider.is_configured()}
    if key in PUBLISH_PLATFORMS:
        from app.social.tools import get_social_provider

        provider = get_social_provider(key)
        return {"platform": key, "supported": True, "configured": provider.is_configured()}
    return {"platform": key or platform, "supported": False, "configured": False}


def get_all_platform_capabilities() -> "list[dict]":
    return [get_platform_capability(p) for p in PUBLISH_PLATFORMS]


def validate_upload_package(episode: "Episode", platform: str) -> "list[str]":
    """
    Real, reused validation -- never invents new criteria. YouTube
    reuses app.youtube.tools.validate_episode_for_youtube(); social
    platforms reuse app.social.tools.validate_post_assets() against
    that platform's own already-prepared draft post. Returns a list of
    human-readable missing-requirement messages; empty means the
    package is valid for that platform.
    """
    key = normalize_platform(platform)
    if key == "youtube":
        from app.youtube.tools import validate_episode_for_youtube

        return validate_episode_for_youtube(episode)
    if key in PUBLISH_PLATFORMS:
        from app.social.tools import validate_post_assets

        post = episode.social_posts.get(key)
        if post is None:
            return [f"no draft post exists yet for {key} -- prepare social posts first"]
        return validate_post_assets(post)
    return [f'"{platform}" is not a supported publishing platform. Supported: {", ".join(PUBLISH_PLATFORMS)}.']


def request_platform_publish(episode: "Episode", platform: str) -> ProviderResult:
    """
    The ONE dispatcher that actually attempts a publish for a given
    platform -- reuses app.youtube.tools.request_youtube_upload() /
    app.social.tools.request_social_publish() completely unchanged;
    never a second implementation, never a fabricated result. Only ever
    reached through app/command_center/tools.py's
    voice_request_platform_publish(), itself only reachable after a
    real confirmed "episode <N> nu <platform> publish karo"
    (CONFIRM_REQUIRED, app/security/confirmation.py) -- see that
    module's docstring for the full gate.
    """
    key = normalize_platform(platform)
    if key == "youtube":
        from app.youtube.tools import request_youtube_upload

        return request_youtube_upload(episode, visibility=episode.visibility or "private")
    if key in PUBLISH_PLATFORMS:
        from app.social.tools import request_social_publish

        return request_social_publish(episode, key)
    return ProviderResult(status="ERROR", message=f'"{platform}" is not a supported publishing platform.')
