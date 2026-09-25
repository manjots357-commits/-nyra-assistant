"""
Phase 24: CYBER SINGH APPROVAL + SAFETY SYSTEM.

This is the final explicit human-approval and safety layer INSIDE the
existing CYBER AI system -- not a new assistant, not a new Command
Center, not a second confirmation system. Every actual approve/cancel
decision in this project still goes through exactly ONE place:
app.security.confirmation.ConfirmationStore, gated by
app.ai.orchestrator.execute_command()/resolve_pending_confirmation(),
and matched exactly by app.publishing.approval.pending_matches_publish_request()
(Phase 23's exact-match validator, reused here unchanged and widened in
that same phase 24 to additionally accept platform=None for the bare
"Episode <N> nu approve karo" phrasing -- see that module's docstring).

Everything in THIS module is either:
  - read-only reporting (build_approval_preview(),
    run_pre_publish_safety_check()) -- never approves, never publishes,
    never creates or consumes a PendingConfirmation, safe to call any
    number of times with no side effects, or
  - a single LOCAL field write with no remote effect at all
    (set_episode_visibility()) -- reuses app.core.episodes.Episode /
    save_episode() exactly as every earlier phase's metadata field did
    (title, caption, hashtags, ...); does not publish anything and does
    not require confirmation, exactly like Phase 22's metadata
    generation, since the actual HIGH_RISK action stays the publish
    request itself.

STALE/EXPIRED CONFIRMATIONS: the TTL-based expiry Phase 12 already
enforces (PendingConfirmation.is_expired(), PENDING_CONFIRMATION_TTL_SECONDS)
is reused as-is and is the confirmation-identity staleness gate --
nothing here weakens or duplicates it. On top of that, this module adds
an ASSET-level staleness signal: run_pre_publish_safety_check() always
re-validates readiness live, at the moment it's called, never from a
cached/remembered result -- so if an episode's assets changed materially
after a publish was requested (thumbnail deleted, video path cleared,
...), the safety check reports NOT READY right now, regardless of what
was true earlier. The actual publish path
(app.publishing.tools.request_platform_publish() ->
app.youtube.tools.request_youtube_upload() /
app.social.tools.request_social_publish()) already re-validates the
same way at the moment of the real attempt -- this module's check is an
additional, purely informational read of the same live truth, used by
the approval preview so a human can see it before saying "Approve ...".
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from app.core.logging_setup import get_logger

if TYPE_CHECKING:
    from app.core.episodes import Episode

logger = get_logger("approval.tools")

VISIBILITY_LEVELS: tuple[str, ...] = ("private", "unlisted", "public")
DEFAULT_VISIBILITY = "private"


def _get_episode_or_none(episode_number: int) -> "Episode | None":
    from app.core.episodes import get_episode

    return get_episode(episode_number)


def normalize_visibility(visibility: str) -> str:
    return (visibility or "").strip().lower()


def is_supported_visibility(visibility: str) -> bool:
    return normalize_visibility(visibility) in VISIBILITY_LEVELS


def run_pre_publish_safety_check(episode: "Episode", platform: str) -> dict:
    """
    Read-only. Re-checks, live, every condition section 5 of the Phase
    24 spec names before a publish approval may reach a provider:
    correct episode (the caller already resolved `episode` by number),
    final MP4 exists/valid, thumbnail status, metadata complete,
    requested platform supported, provider configured, requested
    visibility, and -- via app.publishing.approval.pending_matches_publish_request(),
    called separately by the approve/cancel adapters, never here --
    exact pending-confirmation match / no stale confirmation / no
    conflicting episode context. This function never creates, resolves,
    or inspects a PendingConfirmation itself; it only reports asset and
    provider readiness so the approval preview (and any caller) can see
    it before a real "Approve ..." is spoken.

    Returns a dict: {"platform", "supported", "configured", "video_ready",
    "thumbnail_ready", "metadata_ready", "visibility", "problems", "ready"}.
    """
    from app.publishing.tools import get_platform_capability, is_supported_platform, validate_upload_package

    key = (platform or "").strip().lower()
    if key == "x":
        key = "twitter"

    if not is_supported_platform(key):
        return {
            "platform": key or platform,
            "supported": False,
            "configured": False,
            "video_ready": False,
            "thumbnail_ready": False,
            "metadata_ready": False,
            "visibility": normalize_visibility(episode.visibility) or DEFAULT_VISIBILITY,
            "problems": [f'"{platform}" is not a supported publishing platform.'],
            "ready": False,
        }

    capability = get_platform_capability(key)
    problems = validate_upload_package(episode, key)
    lowered = [p.lower() for p in problems]
    video_ready = not any("video" in p or "mp4" in p for p in lowered)
    thumbnail_ready = not any("thumbnail" in p for p in lowered)
    metadata_ready = not any(
        ("title" in p or "caption" in p or "description" in p or "draft post" in p) for p in lowered
    )
    visibility = normalize_visibility(episode.visibility) or DEFAULT_VISIBILITY

    return {
        "platform": key,
        "supported": True,
        "configured": bool(capability.get("configured")),
        "video_ready": video_ready,
        "thumbnail_ready": thumbnail_ready,
        "metadata_ready": metadata_ready,
        "visibility": visibility,
        "problems": list(problems),
        "ready": not problems,
    }


def set_episode_visibility(episode_number: int, visibility: str) -> str:
    """
    LOW_RISK, local-only: sets episode.visibility for the NEXT publish
    request of any platform (app.publishing.tools reads episode.visibility
    fresh at the moment of an actual, already-confirmed publish attempt
    -- never cached from whenever this was called). Never publishes
    anything and never touches a PendingConfirmation. Defaults stay
    "private" until this is called explicitly -- visibility is never
    silently switched to "public".
    """
    from app.core.episodes import save_episode

    episode = _get_episode_or_none(episode_number)
    if episode is None:
        return f"Episode {episode_number} has not been prepared yet."

    key = normalize_visibility(visibility)
    if not is_supported_visibility(key):
        return f'"{visibility}" is not a supported visibility. Use private, unlisted, or public.'

    episode.visibility = key
    save_episode(episode)
    return f"Episode {episode_number} visibility set to {key.upper()}."


def build_approval_preview(episode_number: int, platform: str | None = None) -> str:
    """
    Read-only. Never approves, never cancels, never creates or consumes
    a PendingConfirmation -- viewing this preview has zero side effects,
    exactly satisfying "viewing the preview must never itself approve
    anything" (Phase 24 spec section 6). Reuses
    run_pre_publish_safety_check() above and
    app.publishing.approval.pending_matches_publish_request() (read-only
    .get() against the EXISTING confirmation store) for the actual
    "REQUIRED" vs "PENDING" wording.
    """
    from app.publishing.approval import pending_matches_publish_request
    from app.publishing.tools import PUBLISH_PLATFORMS, is_supported_platform, normalize_platform
    from app.security.confirmation import get_confirmation_store

    episode = _get_episode_or_none(episode_number)
    if episode is None:
        return f"Episode {episode_number} has not been prepared yet."

    pending = get_confirmation_store().get()

    if platform is None:
        lines = [f"Episode {episode_number} approval overview:"]
        for p in PUBLISH_PLATFORMS:
            check = run_pre_publish_safety_check(episode, p)
            has_pending = pending_matches_publish_request(pending, episode_number, p)
            if has_pending:
                status = "PENDING APPROVAL"
            elif check["ready"]:
                status = "READY, APPROVAL REQUIRED"
            else:
                status = "NOT READY"
            lines.append(f"{p}: {status}")
        return " | ".join(lines)

    if not is_supported_platform(platform):
        return f'"{platform}" is not a supported publishing platform. Supported: {", ".join(PUBLISH_PLATFORMS)}.'

    key = normalize_platform(platform)
    check = run_pre_publish_safety_check(episode, key)
    has_pending = pending_matches_publish_request(pending, episode_number, key)

    label = key.title() if key != "x" else "Twitter"
    if check["ready"]:
        header = f"Episode {episode_number} is ready for {label} publishing."
    else:
        header = f"Episode {episode_number} is NOT ready for {label} publishing: " + "; ".join(check["problems"]) + "."

    if has_pending:
        approval_state = f'PENDING -- say "Approve Episode {episode_number} {key} publish" to confirm, or "Cancel Episode {episode_number} {key} publish" to cancel.'
    elif check["ready"]:
        approval_state = f'REQUIRED -- say "Episode {episode_number} nu {key} publish karo" to request approval.'
    else:
        approval_state = "NOT AVAILABLE -- fix the problems above first."

    return (
        f"{header} "
        f"Video: {'READY' if check['video_ready'] else 'NOT READY'}. "
        f"Thumbnail: {'READY' if check['thumbnail_ready'] else 'NOT READY'}. "
        f"Metadata: {'READY' if check['metadata_ready'] else 'NOT READY'}. "
        f"Visibility: {check['visibility'].upper()}. "
        f"Approval: {approval_state}"
    )
