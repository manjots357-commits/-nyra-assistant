"""
Phase 24 tests: CYBER SINGH APPROVAL + SAFETY SYSTEM (app/approval/tools.py)
-- the final explicit human-approval and safety layer INSIDE the
existing CYBER AI system. Not a new assistant, not a new Command
Center, not a second confirmation system: every test in this file
verifies that approve/cancel/preview/visibility all reuse the EXISTING,
unmodified app.security.confirmation.ConfirmationStore and
app.publishing.approval.pending_matches_publish_request() exact-match
validator (widened, in Phase 24, to additionally accept platform=None
-- never relaxed for an explicit platform).

Uses a throwaway SQLite database (tmp_path) for episode persistence --
never the real data/episodes folder. No real API credentials are used
anywhere in this file. The confirmation store is reset before and after
every test (module-level singleton, same discipline as
test_phase12.py/test_phase23.py).

Run with:
    pytest -q
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.ai.commands import COMMAND_REGISTRY  # noqa: E402
from app.ai.orchestrator import execute_command, find_command  # noqa: E402
from app.security.confirmation import PENDING_CONFIRMATION_TTL_SECONDS  # noqa: E402
import app.approval.tools as approval_tools  # noqa: E402
import app.command_center.tools as cc_tools  # noqa: E402
from app.core.episodes import EpisodeState, get_episode, get_or_create_episode, save_episode  # noqa: E402
import app.core.database as database_mod  # noqa: E402
import app.publishing.approval as approval_mod  # noqa: E402
import app.publishing.tools as pub_tools  # noqa: E402
from app.security.confirmation import (  # noqa: E402
    PendingConfirmation,
    get_confirmation_store,
    reset_confirmation_store,
)
from app.security.permissions import DEFAULT_TOOL_LEVELS, PermissionLevel  # noqa: E402


# --------------------------- fixtures ---------------------------

@pytest.fixture
def episode_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_cyber_ai.db"
    monkeypatch.setattr(database_mod, "DB_PATH", db_path)
    database_mod.init_db()
    return db_path


@pytest.fixture(autouse=True)
def _clean_confirmation_store():
    reset_confirmation_store()
    yield
    reset_confirmation_store()


@pytest.fixture(autouse=True)
def _no_real_notifications(monkeypatch):
    import app.notifications.tools as notifications_mod

    monkeypatch.setattr(notifications_mod, "notify", lambda event, detail="": True)


def _make_episode(number=9, name="Test Episode"):
    episode = get_or_create_episode(number, name)
    save_episode(episode)
    return get_episode(number)


def _make_ready_episode(tmp_path, number=9, name="Test Episode"):
    episode = _make_episode(number, name)
    video = tmp_path / f"final_{number}.mp4"
    video.write_bytes(b"\x00\x00\x00 ftypmp42")
    thumb = tmp_path / f"thumb_{number}.png"
    thumb.write_bytes(b"\x89PNG\r\n\x1a\n")
    episode.video_path = str(video)
    episode.thumbnail_path = str(thumb)
    episode.title = "A great title"
    episode.description = "A great description"
    episode.caption = "A great caption"
    save_episode(episode)
    return get_episode(number)


def _fake_pending(command_name: str, groups: dict) -> PendingConfirmation:
    """Builds a real PendingConfirmation with a real-shaped match object
    (only .group() is used by the code under test, matching how a real
    re.Match behaves for named groups)."""

    class _FakeMatch:
        def __init__(self, groups):
            self._groups = groups

        def group(self, name):
            return self._groups.get(name)

    class _FakeCommand:
        def __init__(self, name):
            self.name = name

    return PendingConfirmation(
        command=_FakeCommand(command_name),
        match=_FakeMatch(groups),
        context=None,
        transcript="synthetic",
    )


# =====================================================================
# 1/6. APPROVAL PREVIEW -- read-only, never itself approves
# =====================================================================

def test_preview_missing_episode_reports_not_prepared(episode_db):
    result = execute_command("Episode 9 YouTube approval status")
    assert result.ok
    assert "has not been prepared yet" in result.response


def test_preview_platform_not_ready_lists_all_missing_requirements(episode_db):
    _make_episode()
    result = execute_command("Episode 9 YouTube approval status")
    assert result.ok
    assert "NOT ready" in result.response
    assert "Video: NOT READY" in result.response
    assert "Thumbnail: NOT READY" in result.response
    assert "Metadata: NOT READY" in result.response
    assert "Visibility: PRIVATE" in result.response
    assert "NOT AVAILABLE" in result.response


def test_preview_platform_ready_shows_ready_and_approval_required(episode_db, tmp_path):
    _make_ready_episode(tmp_path)
    result = execute_command("Episode 9 YouTube approval status")
    assert result.ok
    assert "is ready for Youtube publishing" in result.response
    assert "Video: READY" in result.response
    assert "Thumbnail: READY" in result.response
    assert "Metadata: READY" in result.response
    assert "Approval: REQUIRED" in result.response


def test_preview_shows_pending_when_a_matching_confirmation_exists(episode_db, tmp_path):
    _make_ready_episode(tmp_path)
    execute_command("episode 9 nu youtube publish karo")
    result = execute_command("Episode 9 YouTube approval status")
    assert result.ok
    assert "Approval: PENDING" in result.response
    assert "Approve Episode 9 youtube publish" in result.response


def test_preview_never_creates_or_consumes_a_confirmation(episode_db, tmp_path):
    _make_ready_episode(tmp_path)
    assert get_confirmation_store().get() is None
    for _ in range(3):
        execute_command("Episode 9 YouTube approval status")
        assert get_confirmation_store().get() is None
    execute_command("episode 9 nu youtube publish karo")
    pending_before = get_confirmation_store().get()
    execute_command("Episode 9 YouTube approval status")
    assert get_confirmation_store().get() is pending_before  # unchanged by viewing


def test_preview_bare_no_platform_shows_overview_across_platforms(episode_db, tmp_path):
    _make_ready_episode(tmp_path)
    result = execute_command("Episode 9 approval dikhao")
    assert result.ok
    assert "youtube:" in result.response
    assert "instagram:" in result.response
    assert "facebook:" in result.response
    assert "linkedin:" in result.response
    assert "twitter:" in result.response
    assert "READY" in result.response  # youtube is ready
    assert "NOT READY" in result.response  # social platforms have no draft posts


def test_preview_unsupported_platform_reports_error_not_a_crash(episode_db):
    _make_episode()
    result = approval_tools.build_approval_preview(9, "myspace")
    assert "not a supported publishing platform" in result


def test_preview_all_four_example_phrasings_reach_the_same_command(episode_db):
    _make_episode()
    for phrase in (
        "Episode 9 approval status ki aa",
        "Episode 9 approval dikhao",
        "Episode 9 publish approval status",
        "Episode 9 YouTube approval status",
    ):
        command, match = find_command(phrase)
        assert command is not None, phrase
        assert command.name == "episode_approval_status", phrase
        assert match.group("episode") == "9"


# =====================================================================
# 2/12/13. EXACT-MATCH CONFIRMATION SECURITY (reused, not duplicated)
# =====================================================================

def test_approve_no_pending_at_all_refuses(episode_db):
    _make_episode()
    result = execute_command("Approve Episode 9 YouTube publish")
    assert result.ok
    assert "no pending publish request" in result.response.lower()
    assert get_episode(9).state == EpisodeState.STORY_RECEIVED


def test_approve_wrong_episode_refuses(episode_db):
    _make_episode(8)
    _make_episode(9)
    pending = _fake_pending("episode_publish_platform_request", {"episode": "8", "platform": "youtube"})
    get_confirmation_store().set(pending)

    result = cc_tools.voice_approve_platform_publish(9, "youtube")

    assert "no pending publish request" in result.lower()
    assert get_confirmation_store().get() is pending  # untouched


def test_approve_wrong_platform_refuses(episode_db):
    _make_episode(9)
    pending = _fake_pending("episode_publish_platform_request", {"episode": "9", "platform": "instagram"})
    get_confirmation_store().set(pending)

    for wrong in ("youtube", "facebook", "twitter"):
        result = cc_tools.voice_approve_platform_publish(9, wrong)
        assert "no pending publish request" in result.lower()
    assert get_confirmation_store().get() is pending  # still there, untouched


def test_approve_stale_expired_confirmation_refuses(episode_db):
    _make_episode(9)
    pending = _fake_pending("episode_publish_platform_request", {"episode": "9", "platform": "youtube"})
    pending.created_at = time.monotonic() - PENDING_CONFIRMATION_TTL_SECONDS - 1  # guaranteed expired
    get_confirmation_store().set(pending)
    assert pending.is_expired() is True

    result = cc_tools.voice_approve_platform_publish(9, "youtube")

    assert "no pending publish request" in result.lower()


def test_cancel_no_pending_at_all_refuses(episode_db):
    _make_episode()
    result = execute_command("Cancel Episode 9 YouTube publish")
    assert result.ok
    assert "no pending publish request" in result.response.lower()


def test_cancel_wrong_episode_refuses(episode_db):
    _make_episode(8)
    _make_episode(9)
    pending = _fake_pending("episode_publish_platform_request", {"episode": "8", "platform": "youtube"})
    get_confirmation_store().set(pending)

    result = cc_tools.voice_cancel_platform_publish(9, "youtube")

    assert "no pending publish request" in result.lower()
    assert get_confirmation_store().get() is pending  # untouched -- episode 8's request survives


def test_cancel_wrong_platform_refuses(episode_db):
    _make_episode(9)
    pending = _fake_pending("episode_publish_platform_request", {"episode": "9", "platform": "instagram"})
    get_confirmation_store().set(pending)

    result = cc_tools.voice_cancel_platform_publish(9, "youtube")

    assert "no pending publish request" in result.lower()
    assert get_confirmation_store().get() is pending  # instagram's request survives


def test_cancel_stale_expired_confirmation_refuses(episode_db):
    _make_episode(9)
    pending = _fake_pending("episode_publish_platform_request", {"episode": "9", "platform": "youtube"})
    pending.created_at = time.monotonic() - PENDING_CONFIRMATION_TTL_SECONDS - 1
    get_confirmation_store().set(pending)

    result = cc_tools.voice_cancel_platform_publish(9, "youtube")

    assert "no pending publish request" in result.lower()


def test_approve_never_infers_from_transcript_text_alone(episode_db):
    """The phrase alone, even repeated, must never create its own
    approval -- only a real, matching PendingConfirmation does."""
    _make_episode()
    for _ in range(3):
        result = execute_command("Approve Episode 9 YouTube publish")
        assert "no pending publish request" in result.response.lower()
    assert get_episode(9).state == EpisodeState.STORY_RECEIVED
    assert get_episode(9).youtube_status == "NOT_READY"


# =====================================================================
# 7. CANCEL / DENY
# =====================================================================

def test_cancel_valid_pending_cancels_never_publishes(episode_db, tmp_path):
    episode = _make_ready_episode(tmp_path)
    execute_command("episode 9 nu youtube publish karo")
    assert get_confirmation_store().get() is not None

    result = execute_command("Cancel Episode 9 YouTube publish")

    assert result.ok
    assert "cancelled" in result.response.lower()
    assert get_confirmation_store().get() is None
    episode = get_episode(9)
    assert episode.state == EpisodeState.STORY_RECEIVED  # never advanced
    assert episode.youtube_status != "PUBLISHED"
    assert episode.youtube_status != "UPLOAD_PENDING"


def test_cancel_command_matches_english_and_punjabi_phrasings(episode_db, tmp_path):
    for phrase in ("Cancel Episode 9 YouTube publish", "Episode 9 YouTube publish cancel karo"):
        command, match = find_command(phrase)
        assert command is not None, phrase
        assert command.name == "episode_cancel_platform_publish", phrase
        assert match.group("episode") == "9" or match.group("episode2") == "9"
        assert (match.group("platform") or match.group("platform2")) == "youtube"


def test_cancel_never_treats_itself_as_approval_source_scan():
    import inspect

    source = inspect.getsource(cc_tools.voice_cancel_platform_publish)
    assert "confirmed=False" in source
    assert "confirmed=True" not in source


def test_cancellation_does_not_modify_remote_content_or_mark_published(episode_db, tmp_path):
    _make_ready_episode(tmp_path)
    execute_command("episode 9 nu youtube publish karo")
    execute_command("Cancel Episode 9 YouTube publish")
    episode = get_episode(9)
    assert episode.state != EpisodeState.UPLOAD_PENDING
    assert "PUBLISHED" != episode.youtube_status


# =====================================================================
# 8. MULTI-PLATFORM SAFETY / ISOLATION
# =====================================================================

def test_approving_one_platform_never_approves_a_different_pending_platform(episode_db):
    _make_episode(9)
    pending = _fake_pending("episode_publish_platform_request", {"episode": "9", "platform": "instagram"})
    get_confirmation_store().set(pending)

    result = cc_tools.voice_approve_platform_publish(9, "youtube")

    assert "no pending publish request" in result.lower()
    # The real Instagram pending confirmation is still there, unresolved.
    assert get_confirmation_store().get() is pending


def test_bare_publish_request_scopes_unambiguously_to_youtube_only(episode_db):
    """"Episode 9 publish karo" (Phase 25's legacy, platform-less
    command) must never create a vague multi-platform approval -- it is
    structurally, unambiguously YouTube-only."""
    _make_episode()
    execute_command("episode 9 nu publish karo")
    pending = get_confirmation_store().get()
    assert pending.command.name == "episode_publish_request"
    assert approval_mod.pending_matches_publish_request(pending, 9, "youtube") is True
    assert approval_mod.pending_matches_publish_request(pending, 9, "instagram") is False
    assert approval_mod.pending_matches_publish_request(pending, 9, "facebook") is False


def test_each_platform_publish_request_creates_its_own_isolated_pending(episode_db):
    _make_episode()
    execute_command("episode 9 nu instagram publish karo")
    pending = get_confirmation_store().get()
    assert approval_mod.pending_matches_publish_request(pending, 9, "instagram") is True
    assert approval_mod.pending_matches_publish_request(pending, 9, "youtube") is False
    assert approval_mod.pending_matches_publish_request(pending, 9, "facebook") is False
    assert approval_mod.pending_matches_publish_request(pending, 9, "linkedin") is False
    assert approval_mod.pending_matches_publish_request(pending, 9, "twitter") is False


# =====================================================================
# Bare "Episode <N> nu approve karo" -- safe only because the store
# holds at most one pending confirmation at a time
# =====================================================================

def test_bare_approve_resolves_whichever_platform_is_actually_pending(episode_db, tmp_path):
    _make_ready_episode(tmp_path)
    execute_command("episode 9 nu youtube publish karo")

    result = execute_command("Episode 9 nu approve karo")

    assert result.ok
    assert get_confirmation_store().get() is None  # resolved
    episode = get_episode(9)
    assert episode.youtube_status != "PUBLISHED"  # no real provider -- honest


def test_bare_approve_still_matches_exact_episode_only(episode_db):
    _make_episode(8)
    _make_episode(9)
    pending = _fake_pending("episode_publish_platform_request", {"episode": "8", "platform": "youtube"})
    get_confirmation_store().set(pending)

    result = cc_tools.voice_approve_platform_publish(9, None)

    assert "no pending publish request" in result.lower()
    assert get_confirmation_store().get() is pending


def test_bare_approve_command_pattern_matches_punjabi_phrase(episode_db):
    command, match = find_command("Episode 9 nu approve karo")
    assert command is not None
    assert command.name == "episode_approve_platform_publish"
    assert match.group("episode2") == "9"
    assert match.group("platform") is None


def test_original_exact_approve_phrase_is_completely_unaffected(episode_db, tmp_path):
    """The Phase 23 exact phrase "Approve Episode <N> <platform>
    publish" must behave identically after the Phase 24 widening."""
    _make_ready_episode(tmp_path)
    execute_command("episode 9 nu youtube publish karo")

    command, match = find_command("Approve Episode 9 YouTube publish")
    assert command.name == "episode_approve_platform_publish"
    assert match.group("episode") == "9"
    assert match.group("platform") == "youtube"

    result = execute_command("Approve Episode 9 YouTube publish")
    assert result.ok
    assert get_confirmation_store().get() is None


# =====================================================================
# 9. VISIBILITY SAFETY
# =====================================================================

def test_new_episode_defaults_to_private_visibility(episode_db):
    episode = _make_episode()
    assert episode.visibility == "private"


def test_set_visibility_missing_episode(episode_db):
    result = cc_tools.voice_set_episode_visibility(9, "public")
    assert "has not been prepared yet" in result


def test_set_visibility_rejects_unsupported_value(episode_db):
    _make_episode()
    result = cc_tools.voice_set_episode_visibility(9, "friends-only")
    assert "not a supported visibility" in result
    assert get_episode(9).visibility == "private"  # unchanged


def test_set_visibility_to_public_requires_the_explicit_command(episode_db):
    """Visibility never silently becomes public -- only this exact,
    explicit command changes it, and only when asked."""
    episode = _make_episode()
    assert episode.visibility == "private"
    result = execute_command("Episode 9 di visibility public karo")
    assert result.ok
    assert "PUBLIC" in result.response
    assert get_episode(9).visibility == "public"


def test_set_visibility_command_matches_all_three_levels(episode_db):
    _make_episode()
    for level in ("private", "unlisted", "public"):
        command, match = find_command(f"Episode 9 di visibility {level} karo")
        assert command is not None, level
        assert command.name == "episode_set_visibility"
        assert match.group("visibility") == level


def test_visibility_is_read_fresh_at_actual_publish_time(episode_db, tmp_path, monkeypatch):
    """app.publishing.tools.request_platform_publish() must pass the
    CURRENT episode.visibility through to the YouTube provider -- never
    a stale/default value."""
    captured = {}

    def _fake_request_youtube_upload(episode, visibility="private"):
        captured["visibility"] = visibility
        from app.core.providers import ProviderResult

        return ProviderResult(status="PROVIDER_NOT_CONFIGURED", message="stub")

    monkeypatch.setattr("app.youtube.tools.request_youtube_upload", _fake_request_youtube_upload)
    episode = _make_episode()
    episode.visibility = "unlisted"
    save_episode(episode)

    pub_tools.request_platform_publish(get_episode(9), "youtube")

    assert captured["visibility"] == "unlisted"


def test_episode_set_visibility_permission_is_low_risk_not_confirm_required():
    registry = {c.name: c for c in COMMAND_REGISTRY}
    command = registry["episode_set_visibility"]
    assert command.permission == PermissionLevel.LOW_RISK
    assert not command.permission.requires_confirmation
    assert DEFAULT_TOOL_LEVELS["episode_set_visibility"] == PermissionLevel.LOW_RISK


# =====================================================================
# 10. EPISODE STATE -- approval-pending is never PUBLISHED
# =====================================================================

def test_approve_with_provider_not_configured_never_marks_published(episode_db, tmp_path):
    _make_ready_episode(tmp_path)
    execute_command("episode 9 nu youtube publish karo")
    execute_command("Approve Episode 9 YouTube publish")
    episode = get_episode(9)
    assert episode.youtube_status != "PUBLISHED"
    assert episode.state != EpisodeState.PUBLISHED


def test_cancel_never_marks_published(episode_db, tmp_path):
    _make_ready_episode(tmp_path)
    execute_command("episode 9 nu youtube publish karo")
    execute_command("Cancel Episode 9 YouTube publish")
    episode = get_episode(9)
    assert episode.youtube_status != "PUBLISHED"
    assert episode.state != EpisodeState.PUBLISHED


def test_viewing_preview_never_marks_published(episode_db, tmp_path):
    _make_ready_episode(tmp_path)
    execute_command("episode 9 nu youtube publish karo")
    execute_command("Episode 9 YouTube approval status")
    episode = get_episode(9)
    assert episode.youtube_status != "PUBLISHED"
    assert episode.state != EpisodeState.PUBLISHED


def test_denied_confirmation_via_no_never_marks_published(episode_db, tmp_path):
    _make_ready_episode(tmp_path)
    execute_command("episode 9 nu youtube publish karo")
    execute_command("no")
    episode = get_episode(9)
    assert episode.youtube_status != "PUBLISHED"
    assert get_confirmation_store().get() is None


# =====================================================================
# 11/12. COMMAND CENTER INTEGRATION / COLLISION PREVENTION
# =====================================================================

def test_registry_has_no_duplicate_names_after_phase24():
    names = [c.name for c in COMMAND_REGISTRY]
    assert len(names) == len(set(names))


def test_registry_grew_by_at_least_three_new_phase24_commands():
    names = {c.name for c in COMMAND_REGISTRY}
    for name in ("episode_cancel_platform_publish", "episode_approval_status", "episode_set_visibility"):
        assert name in names
    assert len(COMMAND_REGISTRY) >= 66


def test_new_commands_do_not_collide_with_confirm_yes_no(episode_db, tmp_path):
    _make_ready_episode(tmp_path)
    execute_command("episode 9 nu youtube publish karo")
    command, _ = find_command("yes")
    assert command.name == "confirm_yes"
    command, _ = find_command("no")
    assert command.name == "confirm_no"
    # A long cancel phrase must never be swallowed by the anchored,
    # single-word "cancel" trigger of confirm_no.
    command, _ = find_command("Cancel Episode 9 YouTube publish")
    assert command.name == "episode_cancel_platform_publish"


def test_new_commands_do_not_collide_with_existing_publish_commands(episode_db):
    command, _ = find_command("episode 9 nu youtube publish karo")
    assert command.name == "episode_publish_platform_request"
    command, _ = find_command("episode 9 nu publish karo")
    assert command.name == "episode_publish_request"
    command, _ = find_command("approve episode 9 youtube publish")
    assert command.name == "episode_approve_platform_publish"


def test_approval_status_never_matches_a_bare_dikhao_command_from_another_phase(episode_db):
    """Existing "dikhao"-suffixed commands from earlier phases must not
    accidentally be captured by the new, more specific "approval
    dikhao" pattern (it requires the literal word "approval")."""
    command, _ = find_command("Episode 9 approval dikhao")
    assert command.name == "episode_approval_status"


def test_no_command_registered_twice_for_the_same_transcript_shape(episode_db):
    seen = set()
    for c in COMMAND_REGISTRY:
        assert c.name not in seen
        seen.add(c.name)


# =====================================================================
# Permission / security consistency
# =====================================================================

def test_new_safe_commands_match_default_tool_levels():
    registry = {c.name: c for c in COMMAND_REGISTRY}
    for name in ("episode_cancel_platform_publish", "episode_approval_status"):
        command = registry[name]
        assert command.permission == PermissionLevel.SAFE
        assert not command.permission.requires_confirmation
        assert DEFAULT_TOOL_LEVELS[name] == PermissionLevel.SAFE


def test_approve_command_permission_still_safe_after_widening():
    registry = {c.name: c for c in COMMAND_REGISTRY}
    command = registry["episode_approve_platform_publish"]
    assert command.permission == PermissionLevel.SAFE
    assert DEFAULT_TOOL_LEVELS["episode_approve_platform_publish"] == PermissionLevel.SAFE


def test_publish_platform_request_still_confirm_required_after_phase24():
    registry = {c.name: c for c in COMMAND_REGISTRY}
    command = registry["episode_publish_platform_request"]
    assert command.permission == PermissionLevel.CONFIRM_REQUIRED
    assert DEFAULT_TOOL_LEVELS["episode_publish_platform_request"] == PermissionLevel.CONFIRM_REQUIRED


def test_phase24_registry_commands_have_a_matching_default_tool_level():
    for command in COMMAND_REGISTRY:
        assert command.name in DEFAULT_TOOL_LEVELS, command.name
        assert DEFAULT_TOOL_LEVELS[command.name] == command.permission, command.name


def test_no_forbidden_destructive_word_in_any_phase24_command_name():
    forbidden = {"shutdown", "restart", "delete", "click", "submit", "form", "payment", "buy"}
    for command in COMMAND_REGISTRY:
        if command.name == "browser_safe_click":
            continue
        tokens = set(command.name.lower().split("_"))
        assert not (tokens & forbidden), command.name


# =====================================================================
# 13. SOURCE-LEVEL SECURITY -- no direct publish bypass, exact isolation
# =====================================================================

_FORBIDDEN_PUBLISH_CALLS = (
    "request_youtube_upload", "request_social_publish", "request_platform_publish",
    "request_youtube_publish", "request_youtube_delete", "request_social_delete",
)


def test_cancel_cannot_bypass_pending_validation_source_scan():
    import inspect

    source = inspect.getsource(cc_tools.voice_cancel_platform_publish)
    assert "pending_matches_publish_request" in source
    for name in _FORBIDDEN_PUBLISH_CALLS:
        assert name not in source
    assert "ConfirmationStore(" not in source


def test_approve_still_cannot_bypass_pending_validation_after_widening_source_scan():
    import inspect

    source = inspect.getsource(cc_tools.voice_approve_platform_publish)
    assert "pending_matches_publish_request" in source
    for name in _FORBIDDEN_PUBLISH_CALLS:
        assert name not in source
    assert "approved = True" not in source
    assert "approved=True" not in source
    assert "ConfirmationStore(" not in source


def test_approval_preview_never_calls_a_publish_or_confirmation_resolver_source_scan():
    import inspect

    source = inspect.getsource(approval_tools.build_approval_preview)
    for name in _FORBIDDEN_PUBLISH_CALLS:
        assert name not in source
    assert "resolve_pending_confirmation" not in source
    assert ".set(" not in source  # never writes a new pending confirmation
    assert ".clear(" not in source  # never clears the pending confirmation


def test_set_visibility_never_touches_confirmation_store_or_publishes_source_scan():
    import inspect

    source = inspect.getsource(approval_tools.set_episode_visibility)
    for name in _FORBIDDEN_PUBLISH_CALLS:
        assert name not in source
    assert "get_confirmation_store" not in source
    assert "resolve_pending_confirmation" not in source


def test_approve_episode_9_youtube_cannot_approve_episode_9_instagram():
    pending = _fake_pending("episode_publish_platform_request", {"episode": "9", "platform": "instagram"})
    assert approval_mod.pending_matches_publish_request(pending, 9, "youtube") is False


def test_approve_episode_9_youtube_cannot_approve_episode_8_youtube():
    pending = _fake_pending("episode_publish_platform_request", {"episode": "8", "platform": "youtube"})
    assert approval_mod.pending_matches_publish_request(pending, 9, "youtube") is False


def test_approve_episode_9_youtube_cannot_approve_episode_9_facebook():
    pending = _fake_pending("episode_publish_platform_request", {"episode": "9", "platform": "facebook"})
    assert approval_mod.pending_matches_publish_request(pending, 9, "youtube") is False


def test_approve_cannot_resolve_a_pending_confirmation_from_an_unrelated_command():
    """A pending confirmation for some other, entirely unrelated
    CONFIRM_REQUIRED action must never be treated as a publish
    approval."""
    pending = _fake_pending("git_push", {})
    assert approval_mod.pending_matches_publish_request(pending, 9, "youtube") is False
    assert approval_mod.pending_matches_publish_request(pending, 9, None) is False


# =====================================================================
# Shell / credential / DaVinci / delete safety
# =====================================================================

def test_no_shell_or_arbitrary_execution_in_approval_module():
    import inspect

    source = inspect.getsource(approval_tools)
    for forbidden in ("subprocess", "os.system", "eval(", "exec(", "shell=True"):
        assert forbidden not in source


def test_approval_module_never_mentions_davinci():
    import inspect

    source = inspect.getsource(approval_tools)
    assert "davinci" not in source.lower()


def test_no_delete_function_reachable_from_approval_module():
    import inspect

    source = inspect.getsource(approval_tools)
    for forbidden in ("request_youtube_delete", "request_social_delete"):
        assert forbidden not in source


def test_approval_module_never_reads_a_raw_credential():
    import inspect

    source = inspect.getsource(approval_tools)
    for forbidden in ("os.environ", "getenv(", "settings.image_api_key", "settings.ai_api_key", "settings.youtube_client_secret"):
        assert forbidden not in source


def test_approval_module_never_references_dotenv_file():
    import inspect

    source = inspect.getsource(approval_tools)
    assert ".env" not in source


def test_command_center_new_functions_never_reference_dotenv_file():
    import inspect

    for fn in (cc_tools.voice_cancel_platform_publish, cc_tools.voice_approval_preview, cc_tools.voice_set_episode_visibility):
        source = inspect.getsource(fn)
        assert ".env" not in source


# =====================================================================
# 14/15. Compatibility spot-checks -- Phase 22/23/25/26 unaffected
# =====================================================================

def test_phase25_legacy_youtube_only_publish_command_unaffected(episode_db):
    _make_episode()
    result = execute_command("episode 9 nu publish karo")
    assert result.ok
    assert result.command_name == "episode_publish_request"


def test_phase22_metadata_command_unaffected(episode_db):
    episode = _make_episode()
    episode.story_text = "A real Cyber Singh story."
    episode.story_analysis = {
        "summary": "Cyber Singh saves the city.", "characters": [], "locations": [],
        "scenes": [], "provider": "", "generated_at": "",
    }
    save_episode(episode)
    result = execute_command("episode 9 da title banao")
    assert result.ok


def test_phase23_platform_publish_request_and_approve_still_work_together(episode_db, tmp_path):
    _make_ready_episode(tmp_path)
    result = execute_command("episode 9 nu youtube publish karo")
    assert result.ok
    result = execute_command("Approve Episode 9 YouTube publish")
    assert result.ok
    assert get_confirmation_store().get() is None


def test_episode_status_command_untouched_by_phase24(episode_db):
    execute_command("prepare Cyber Singh episode 9")
    result = execute_command("check episode 9")
    assert result.ok
    assert "state is" in result.response


def test_run_pipeline_and_runners_still_never_call_any_publish_function_directly():
    import inspect

    for fn in (cc_tools.run_pipeline, cc_tools.run_stage_by_key, cc_tools._run_stage):
        source = inspect.getsource(fn)
        for name in _FORBIDDEN_PUBLISH_CALLS:
            assert name not in source
    for key, runner in cc_tools._RUNNERS.items():
        source = inspect.getsource(runner)
        for name in _FORBIDDEN_PUBLISH_CALLS:
            assert name not in source
    # Phase 24's new functions must never be added to _RUNNERS either --
    # same security boundary as Phase 23/25's publish functions. Note:
    # _RUNNERS already had a pre-existing "approval" key from Phase
    # 25/26 (a read-only pipeline STAGE that checks YouTube readiness,
    # _run_approval_stage -- unrelated to this phase's new publish-
    # approval voice commands, and confirmed read-only above).
    assert cc_tools.voice_cancel_platform_publish not in cc_tools._RUNNERS.values()
    assert cc_tools.voice_approval_preview not in cc_tools._RUNNERS.values()
    assert cc_tools.voice_set_episode_visibility not in cc_tools._RUNNERS.values()
    assert "cancel" not in cc_tools._RUNNERS
    assert "visibility" not in cc_tools._RUNNERS


def test_pre_publish_safety_check_reuses_existing_validators_not_a_new_implementation(episode_db, tmp_path):
    """run_pre_publish_safety_check() must be a read-only aggregator of
    the EXISTING app.publishing.tools functions, never a parallel
    validation scheme."""
    import inspect

    source = inspect.getsource(approval_tools.run_pre_publish_safety_check)
    assert "validate_upload_package" in source
    assert "get_platform_capability" in source


def test_pre_publish_safety_check_reports_live_not_cached_readiness(episode_db, tmp_path):
    episode = _make_ready_episode(tmp_path)
    check = approval_tools.run_pre_publish_safety_check(episode, "youtube")
    assert check["ready"] is True

    # Delete the thumbnail file -- assets changed materially.
    Path(episode.thumbnail_path).unlink()
    check_after = approval_tools.run_pre_publish_safety_check(get_episode(9), "youtube")
    assert check_after["ready"] is False
    assert check_after["thumbnail_ready"] is False
