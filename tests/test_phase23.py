"""
Phase 23 tests: Publishing Center (app/publishing/tools.py,
app/publishing/approval.py) -- multi-platform publish-request
dispatch reusing Phase 9/10's exact YouTube/social provider
boundaries, gated by the EXISTING, unmodified Phase 12 confirmation
mechanism, plus the CRITICAL SECURITY AMENDMENT's exact-match approval
validator for "Approve Episode <N> <platform> publish".

Uses a throwaway SQLite database (tmp_path) for episode persistence and
a throwaway episodes_root -- never the real data/episodes folder. No
real API credentials are used anywhere in this file. The confirmation
store is reset before and after every test (module-level singleton,
same discipline as test_phase12.py).

Run with:
    pytest -q
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.ai.commands import COMMAND_REGISTRY, CommandContext  # noqa: E402
from app.ai.orchestrator import execute_command, find_command, resolve_pending_confirmation  # noqa: E402
import app.command_center.tools as cc_tools  # noqa: E402
from app.core.episodes import EpisodeState, get_episode, get_or_create_episode, save_episode  # noqa: E402
from app.core.providers import ProviderResult  # noqa: E402
import app.core.database as database_mod  # noqa: E402
import app.publishing.approval as approval_mod  # noqa: E402
import app.publishing.tools as pub_tools  # noqa: E402
from app.security.confirmation import (  # noqa: E402
    PENDING_CONFIRMATION_TTL_SECONDS,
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


# =====================================================================
# Platform dispatch / capability reporting
# =====================================================================

def test_normalize_platform_maps_x_to_twitter():
    assert pub_tools.normalize_platform("x") == "twitter"
    assert pub_tools.normalize_platform("X") == "twitter"
    assert pub_tools.normalize_platform("YouTube") == "youtube"


def test_is_supported_platform():
    for p in ("youtube", "instagram", "facebook", "linkedin", "twitter", "x"):
        assert pub_tools.is_supported_platform(p)
    assert not pub_tools.is_supported_platform("tiktok")


def test_get_platform_capability_never_claims_configured(episode_db):
    for platform in pub_tools.PUBLISH_PLATFORMS:
        cap = pub_tools.get_platform_capability(platform)
        assert cap["supported"] is True
        assert cap["configured"] is False  # no real credentials anywhere in this build


def test_get_platform_capability_unsupported_platform():
    cap = pub_tools.get_platform_capability("tiktok")
    assert cap["supported"] is False


def test_request_platform_publish_youtube_delegates_to_existing_function(episode_db, monkeypatch):
    episode = _make_episode()
    calls = []

    def fake_upload(ep, visibility="private"):
        calls.append(ep.episode_number)
        return ProviderResult(status="PROVIDER_NOT_CONFIGURED", message="not connected")

    monkeypatch.setattr("app.youtube.tools.request_youtube_upload", fake_upload)
    result = pub_tools.request_platform_publish(episode, "youtube")
    assert calls == [9]
    assert result.status == "PROVIDER_NOT_CONFIGURED"


def test_request_platform_publish_social_delegates_to_existing_function(episode_db, monkeypatch):
    episode = _make_episode()
    calls = []

    def fake_social_publish(ep, platform):
        calls.append((ep.episode_number, platform))
        return ProviderResult(status="PROVIDER_NOT_CONFIGURED", message="not connected")

    monkeypatch.setattr("app.social.tools.request_social_publish", fake_social_publish)
    result = pub_tools.request_platform_publish(episode, "instagram")
    assert calls == [(9, "instagram")]
    assert result.status == "PROVIDER_NOT_CONFIGURED"


def test_request_platform_publish_x_normalizes_to_twitter(episode_db, monkeypatch):
    episode = _make_episode()
    calls = []
    monkeypatch.setattr(
        "app.social.tools.request_social_publish",
        lambda ep, platform: calls.append(platform) or ProviderResult(status="PROVIDER_NOT_CONFIGURED", message="x"),
    )
    pub_tools.request_platform_publish(episode, "x")
    assert calls == ["twitter"]


def test_validate_upload_package_youtube_reuses_existing_validator(episode_db):
    episode = _make_episode()
    problems = pub_tools.validate_upload_package(episode, "youtube")
    assert any("video" in p.lower() for p in problems)


def test_validate_upload_package_social_without_draft(episode_db):
    episode = _make_episode()
    problems = pub_tools.validate_upload_package(episode, "instagram")
    assert any("draft post" in p for p in problems)


# =====================================================================
# Publish-request command (CONFIRM_REQUIRED, creates the pending
# confirmation via the EXISTING, unmodified Phase 12 mechanism)
# =====================================================================

def test_publish_platform_command_matches():
    command, match = find_command("Episode 9 nu YouTube publish karo")
    assert command is not None
    assert command.name == "episode_publish_platform_request"
    assert match.group("episode") == "9"
    assert match.group("platform").lower() == "youtube"


@pytest.mark.parametrize("platform_word", ["youtube", "instagram", "facebook", "linkedin", "twitter", "x"])
def test_publish_platform_command_matches_every_platform(platform_word):
    command, match = find_command(f"episode 9 nu {platform_word} publish karo")
    assert command.name == "episode_publish_platform_request"
    assert match.group("platform") == platform_word


def test_publish_platform_command_does_not_collide_with_legacy_youtube_command():
    command, _ = find_command("episode 9 nu publish karo")
    assert command.name == "episode_publish_request"


def test_publish_platform_request_requires_confirmation_before_running(episode_db, monkeypatch):
    called = []
    monkeypatch.setattr(cc_tools, "voice_request_platform_publish", lambda n, p: called.append((n, p)) or "ran")
    _make_episode()

    result = execute_command("episode 9 nu instagram publish karo")

    assert called == []  # handler NOT invoked before confirmation
    assert "confirm" in result.response.lower()
    assert result.command_name == "episode_publish_platform_request"


def test_publish_platform_request_runs_only_after_yes(episode_db):
    """Also proves request_social_publish()'s own EXISTING readiness
    check (no draft post yet) is reached for real -- an honest ERROR,
    never a fabricated success -- since no social draft was prepared."""
    _make_episode()
    first = execute_command("episode 9 nu instagram publish karo")
    assert first.ok

    second = execute_command("yes")
    assert second.ok
    assert "no draft post exists" in second.response.lower()


def test_publish_platform_request_reaches_real_provider_when_draft_is_ready(episode_db, tmp_path):
    from app.social.tools import prepare_social_posts

    fake_video = tmp_path / "final.mp4"
    fake_video.write_bytes(b"\x00\x00\x00 ftypmp42")

    episode = _make_episode()
    episode.caption = "A real caption."
    episode.video_path = str(fake_video)
    save_episode(episode)
    prepare_social_posts(episode, platforms=["instagram"])
    save_episode(episode)

    execute_command("episode 9 nu instagram publish karo")
    result = execute_command("yes")

    assert result.ok
    # NullSocialProvider never returns SUCCESS in this build -- honest.
    assert "not connected" in result.response.lower()
    episode = get_episode(9)
    assert episode.state != EpisodeState.UPLOAD_PENDING  # never advanced -- no real provider


def test_publish_platform_request_never_advances_state_without_real_success(episode_db):
    _make_episode()
    execute_command("episode 9 nu youtube publish karo")
    execute_command("yes")
    episode = get_episode(9)
    assert episode.state == EpisodeState.STORY_RECEIVED


# =====================================================================
# CRITICAL SECURITY AMENDMENT -- exact 6 required proofs
# =====================================================================

def _fake_pending(command_name: str, groups: dict) -> PendingConfirmation:
    """Builds a real PendingConfirmation with a real-shaped match
    object (only .group() is used by the validator, matching how a
    real re.Match behaves for named groups)."""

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


def test_amendment_1_no_pending_confirmation_at_all_refuses(episode_db):
    """1. "Approve Episode 9 YouTube publish" with NO pending
    confirmation -> refuses, no publish, no approval, no EpisodeState
    change."""
    episode = _make_episode()
    before_state = episode.state

    result = execute_command("Approve Episode 9 YouTube publish")

    assert result.ok
    assert "no pending publish request" in result.response.lower()
    assert get_episode(9).state == before_state


def test_amendment_2_pending_for_different_episode_refuses(episode_db):
    """2. Pending confirmation exists for Episode 8 YouTube, but user
    says "Approve Episode 9 YouTube publish" -> refuses."""
    _make_episode(8)
    _make_episode(9)
    pending = _fake_pending("episode_publish_platform_request", {"episode": "8", "platform": "youtube"})
    get_confirmation_store().set(pending)

    result = cc_tools.voice_approve_platform_publish(9, "youtube")

    assert "no pending publish request" in result.lower()
    # The Episode 8 confirmation must still be untouched/pending.
    assert get_confirmation_store().get() is pending


def test_amendment_3_pending_for_different_platform_refuses(episode_db):
    """3. Pending confirmation exists for Episode 9 Instagram, but user
    says "Approve Episode 9 YouTube publish" -> refuses."""
    _make_episode(9)
    pending = _fake_pending("episode_publish_platform_request", {"episode": "9", "platform": "instagram"})
    get_confirmation_store().set(pending)

    result = cc_tools.voice_approve_platform_publish(9, "youtube")

    assert "no pending publish request" in result.lower()
    assert get_confirmation_store().get() is pending


def test_amendment_4_pending_for_different_action_refuses(episode_db):
    """4. Pending confirmation exists for Episode 9 YouTube with a
    DIFFERENT action (not a publish command at all) -> refuses."""
    _make_episode(9)
    pending = _fake_pending("some_other_confirm_required_action", {"episode": "9", "platform": "youtube"})
    get_confirmation_store().set(pending)

    result = cc_tools.voice_approve_platform_publish(9, "youtube")

    assert "no pending publish request" in result.lower()
    assert get_confirmation_store().get() is pending


def test_amendment_5_only_exact_match_proceeds_into_existing_approved_path(episode_db, monkeypatch):
    """5. Only an EXACT matching pending confirmation may proceed into
    the existing confirmation-approved publishing path."""
    _make_episode(9)
    called = []
    monkeypatch.setattr(cc_tools, "voice_request_platform_publish", lambda n, p: called.append((n, p)) or "published (fake)")

    # Create a REAL pending confirmation the normal way (via execute_command),
    # so command/match/context are the genuine objects execute_command()
    # produced -- not a synthetic stand-in.
    execute_command("episode 9 nu youtube publish karo")
    assert get_confirmation_store().get() is not None

    result = cc_tools.voice_approve_platform_publish(9, "youtube")

    assert called == [(9, "youtube")]
    assert "published (fake)" in result
    # The pending confirmation is now resolved/cleared.
    assert get_confirmation_store().get() is None


def test_amendment_5b_mismatched_approval_leaves_the_real_pending_confirmation_resolvable_by_yes(episode_db, monkeypatch):
    """A refused 'Approve ...' must not consume/clear the real pending
    confirmation -- a later correct 'yes' (or a correctly-matching
    Approve) must still be able to resolve it."""
    _make_episode(9)
    called = []
    monkeypatch.setattr(cc_tools, "voice_request_platform_publish", lambda n, p: called.append((n, p)) or "ran")

    execute_command("episode 9 nu youtube publish karo")

    # Wrong episode -- must refuse and NOT consume the pending confirmation.
    wrong = cc_tools.voice_approve_platform_publish(999, "youtube")
    assert "no pending publish request" in wrong.lower()
    assert called == []
    assert get_confirmation_store().get() is not None

    # Now the correct approval must still work.
    right = cc_tools.voice_approve_platform_publish(9, "youtube")
    assert called == [(9, "youtube")]
    assert "ran" in right


def test_amendment_6_approve_cannot_bypass_pending_validation_source_scan():
    """6. Source-level/security test: the approval command cannot
    directly invoke publishing without validating the PendingConfirmation
    first."""
    import inspect

    source = inspect.getsource(cc_tools.voice_approve_platform_publish)
    # It must consult the validator before anything else, and must never
    # itself reference a publish-dispatch function.
    assert "pending_matches_publish_request" in source
    forbidden = (
        "request_youtube_upload", "request_social_publish", "request_platform_publish",
        "request_youtube_publish", "request_youtube_delete", "request_social_delete",
    )
    for name in forbidden:
        assert name not in source

    approval_source = inspect.getsource(approval_mod)
    for name in forbidden:
        assert name not in approval_source
    # And no parallel confirmation store / boolean flag of any kind.
    assert "approved = True" not in source
    assert "approved=True" not in source
    assert "ConfirmationStore(" not in source  # never instantiates a NEW store
    assert "ConfirmationStore(" not in approval_source


# =====================================================================
# Additional exact-match edge cases
# =====================================================================

def test_pending_matches_legacy_youtube_only_command_for_youtube_platform():
    pending = _fake_pending("episode_publish_request", {"episode": "9"})
    assert approval_mod.pending_matches_publish_request(pending, 9, "youtube") is True


def test_pending_does_not_match_legacy_command_for_non_youtube_platform():
    pending = _fake_pending("episode_publish_request", {"episode": "9"})
    assert approval_mod.pending_matches_publish_request(pending, 9, "instagram") is False


def test_pending_matches_x_and_twitter_as_the_same_platform():
    pending = _fake_pending("episode_publish_platform_request", {"episode": "9", "platform": "twitter"})
    assert approval_mod.pending_matches_publish_request(pending, 9, "x") is True
    assert approval_mod.pending_matches_publish_request(pending, 9, "X") is True


def test_pending_none_never_matches():
    assert approval_mod.pending_matches_publish_request(None, 9, "youtube") is False


def test_pending_expired_never_matches():
    pending = _fake_pending("episode_publish_platform_request", {"episode": "9", "platform": "youtube"})
    pending.created_at = time.monotonic() - PENDING_CONFIRMATION_TTL_SECONDS - 1  # far in the past -- guaranteed expired
    assert pending.is_expired() is True
    assert approval_mod.pending_matches_publish_request(pending, 9, "youtube") is False


def test_pending_malformed_match_group_never_matches():
    class _BrokenMatch:
        def group(self, name):
            raise IndexError("no such group")

    class _FakeCommand:
        name = "episode_publish_platform_request"

    pending = PendingConfirmation(command=_FakeCommand(), match=_BrokenMatch(), context=None, transcript="x")
    assert approval_mod.pending_matches_publish_request(pending, 9, "youtube") is False


# =====================================================================
# Approve command: natural language matching / collision prevention
# =====================================================================

def test_approve_command_matches_the_exact_given_phrase():
    command, match = find_command("Approve Episode 9 YouTube publish")
    assert command is not None
    assert command.name == "episode_approve_platform_publish"
    assert match.group("episode") == "9"
    assert match.group("platform").lower() == "youtube"


@pytest.mark.parametrize("platform_word", ["youtube", "instagram", "facebook", "linkedin", "twitter", "x"])
def test_approve_command_matches_every_platform(platform_word):
    command, match = find_command(f"approve episode 9 {platform_word} publish")
    assert command.name == "episode_approve_platform_publish"
    assert match.group("platform") == platform_word


def test_approve_command_does_not_collide_with_publish_request_command():
    command, _ = find_command("approve episode 9 youtube publish")
    assert command.name == "episode_approve_platform_publish"
    command, _ = find_command("episode 9 nu youtube publish karo")
    assert command.name == "episode_publish_platform_request"


def test_approve_command_does_not_collide_with_confirm_yes():
    command, _ = find_command("yes")
    assert command.name == "confirm_yes"


def test_registry_has_no_duplicate_names_after_phase23():
    names = [c.name for c in COMMAND_REGISTRY]
    assert len(names) == len(set(names))


def test_registry_count_grew_by_exactly_two():
    # Downgraded to a floor after Phase 24 appended more commands --
    # this test only needs to prove Phase 23's own two commands are
    # still present, not pin the registry's total size for all time.
    assert len(COMMAND_REGISTRY) >= 63


# =====================================================================
# Permission / security consistency
# =====================================================================

def test_publish_platform_request_is_confirm_required():
    registry = {c.name: c for c in COMMAND_REGISTRY}
    command = registry["episode_publish_platform_request"]
    assert command.permission == PermissionLevel.CONFIRM_REQUIRED
    assert DEFAULT_TOOL_LEVELS["episode_publish_platform_request"] == PermissionLevel.CONFIRM_REQUIRED


def test_approve_platform_publish_is_safe_not_confirm_required():
    """The approval command itself must NEVER require confirmation --
    its own safety comes entirely from the exact-match validation, not
    from a second confirmation layer (which would be a parallel
    mechanism, forbidden by the amendment)."""
    registry = {c.name: c for c in COMMAND_REGISTRY}
    command = registry["episode_approve_platform_publish"]
    assert command.permission == PermissionLevel.SAFE
    assert not command.permission.requires_confirmation
    assert DEFAULT_TOOL_LEVELS["episode_approve_platform_publish"] == PermissionLevel.SAFE


def test_no_shell_or_arbitrary_execution_in_publishing_modules():
    import inspect

    for module in (pub_tools, approval_mod):
        source = inspect.getsource(module)
        for forbidden in ("subprocess", "os.system", "eval(", "exec(", "shell=True"):
            assert forbidden not in source


def test_publishing_modules_never_mention_davinci():
    import inspect

    for module in (pub_tools, approval_mod):
        source = inspect.getsource(module)
        assert "davinci" not in source.lower()


def test_no_delete_function_reachable_from_any_new_phase23_code():
    import inspect

    forbidden = ("request_youtube_delete", "request_social_delete")
    for module in (pub_tools, approval_mod):
        source = inspect.getsource(module)
        for name in forbidden:
            assert name not in source
    source = inspect.getsource(cc_tools.voice_request_platform_publish)
    for name in forbidden:
        assert name not in source
    source = inspect.getsource(cc_tools.voice_approve_platform_publish)
    for name in forbidden:
        assert name not in source


# =====================================================================
# .env / credentials
# =====================================================================

def test_publishing_modules_never_reference_env_credentials_directly():
    """Neither module reads a raw credential -- they only ever ask an
    existing provider's is_configured(), never inspect a secret value
    themselves. Checks real credential-ACCESS patterns (env/getenv/
    settings attribute reads), not the word "password" appearing in an
    explanatory docstring/comment about NOT doing that."""
    import inspect

    for module in (pub_tools, approval_mod):
        source = inspect.getsource(module)
        for forbidden in ("os.environ", "getenv(", "settings.image_api_key", "settings.ai_api_key", "settings.youtube_client_secret"):
            assert forbidden not in source


# =====================================================================
# Existing Phase compatibility spot-checks (full suite is authoritative)
# =====================================================================

def test_legacy_youtube_only_publish_command_unaffected(episode_db):
    _make_episode()
    result = execute_command("episode 9 nu publish karo")
    assert result.ok
    assert result.command_name == "episode_publish_request"


def test_thumbnail_and_metadata_commands_unaffected(episode_db):
    episode = _make_episode()
    episode.story_text = "A real Cyber Singh story."
    episode.story_analysis = {"summary": "Cyber Singh saves the city.", "characters": [], "locations": [], "scenes": [], "provider": "", "generated_at": ""}
    save_episode(episode)
    result = execute_command("episode 9 da title banao")
    assert result.ok


def test_episode_status_command_untouched_by_phase23(episode_db):
    execute_command("prepare Cyber Singh episode 9")
    result = execute_command("check episode 9")
    assert result.ok
    assert "state is" in result.response


def test_run_pipeline_still_never_calls_any_publish_function_directly():
    import inspect

    forbidden = (
        "request_youtube_upload", "request_youtube_publish", "request_youtube_delete",
        "request_social_publish", "request_social_delete", "request_platform_publish",
    )
    for fn in (cc_tools.run_pipeline, cc_tools.run_stage_by_key, cc_tools._run_stage):
        source = inspect.getsource(fn)
        for name in forbidden:
            assert name not in source
    for key, runner in cc_tools._RUNNERS.items():
        source = inspect.getsource(runner)
        for name in forbidden:
            assert name not in source
