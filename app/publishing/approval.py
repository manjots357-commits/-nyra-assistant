"""
Phase 23 CRITICAL SECURITY AMENDMENT: exact-match approval validator for
"Approve Episode <N> <platform> publish".

PENDING-CONFIRMATION REQUIREMENT
---------------------------------
The "Approve Episode <N> <platform> publish" command MUST NOT itself
create, infer, or bypass a confirmation. It is valid ONLY when
app/security/confirmation.py's confirmation store already holds a REAL,
still-valid PendingConfirmation for:

    - the exact episode number N
    - the exact requested platform
    - the exact publish action

pending_matches_publish_request() below is the ONE place that decision
is made. If it returns False for any reason -- nothing pending at all,
a pending confirmation for a different episode, a different platform, a
different action, or an expired one -- the caller (see
app/command_center/tools.py::voice_approve_platform_publish()) MUST
refuse safely: no publish, no approval, no EpisodeState change, no new
confirmation created. The phrase "Approve Episode N <platform> publish"
is NEVER, by itself, treated as proof that the user previously
requested that exact publish action -- only a real, matching
PendingConfirmation is.

NO-CONFIRMATION-BYPASS RULE
-----------------------------
This module reuses the EXISTING confirmation mechanism
(app.security.confirmation.ConfirmationStore /
app.ai.orchestrator.resolve_pending_confirmation) -- it is a thin
read-only adapter around that store, not a second confirmation system.
There is no parallel store, no `approved = True` flag, and no way to
approve a different episode/platform than the one a real pending
confirmation names. Matching is exact on all three components (episode
+ platform + action); if any one differs, the whole check fails.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from app.publishing.tools import normalize_platform

if TYPE_CHECKING:
    from app.security.confirmation import PendingConfirmation

# The Command names this validator recognizes as a genuine publish
# request -- anything else (including some other future CONFIRM_REQUIRED
# action entirely) can never match, no matter what episode/platform
# text happens to be in the transcript.
_PLATFORM_PUBLISH_COMMAND = "episode_publish_platform_request"
_LEGACY_YOUTUBE_PUBLISH_COMMAND = "episode_publish_request"


def pending_matches_publish_request(
    pending: "PendingConfirmation | None", episode_number: int, platform: str | None = None,
) -> bool:
    """
    True ONLY if `pending` is a real, still-valid PendingConfirmation
    for EXACTLY this episode number's publish action. Never inferred,
    never fuzzy, never approximate -- see the module docstring above for
    the full rule.

    `platform=None` (Phase 24: bare "Episode <N> nu approve karo", with
    no platform named at all) matches whichever platform is ACTUALLY
    pending for that episode -- this stays safe (not a relaxation of the
    exact-match rule) only because app.security.confirmation.
    ConfirmationStore holds AT MOST ONE pending confirmation at a time,
    so there is never a real ambiguity about which platform a bare
    "approve episode N" could mean: it is either the one thing actually
    pending for that episode, or nothing. When `platform` is given
    explicitly it must still match exactly, exactly as before.

    Recognizes two pending-command shapes:
      - "episode_publish_platform_request" (this phase's own command,
        which captures both `episode` and `platform` named groups in
        its regex match) -- both must equal the requested values
        exactly (platform compared via normalize_platform() on both
        sides, so "x" and "twitter" are treated as the same platform).
      - "episode_publish_request" (Phase 25's original YouTube-only
        publish command, which has no `platform` group at all -- its
        action is unambiguously YouTube, so it only ever matches a
        request for platform="youtube" or platform=None).

    Any other pending command name, a missing/malformed match group, or
    an expired PendingConfirmation (PendingConfirmation.is_expired())
    all return False -- an old, timed-out request is not something
    "Approve ..." can resolve either.
    """
    if pending is None:
        return False

    is_expired = getattr(pending, "is_expired", None)
    if callable(is_expired) and is_expired():
        return False

    command = getattr(pending, "command", None)
    match = getattr(pending, "match", None)
    name = getattr(command, "name", None)
    requested_platform = normalize_platform(platform) if platform else None

    if name == _PLATFORM_PUBLISH_COMMAND:
        try:
            pending_episode = int(match.group("episode"))
            pending_platform = normalize_platform(match.group("platform") or "")
        except (AttributeError, IndexError, ValueError, TypeError):
            return False
        if pending_episode != episode_number:
            return False
        if requested_platform is None:
            return True
        return pending_platform == requested_platform

    if name == _LEGACY_YOUTUBE_PUBLISH_COMMAND:
        try:
            pending_episode = int(match.group("episode"))
        except (AttributeError, IndexError, ValueError, TypeError):
            return False
        if pending_episode != episode_number:
            return False
        if requested_platform is None:
            return True
        return requested_platform == "youtube"

    return False
