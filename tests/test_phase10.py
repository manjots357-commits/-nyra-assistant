"""
Phase 10 tests: social media workflow (app/social/tools.py), local
desktop notifications (app/notifications/tools.py), the full set of
Phase 9/10 voice-command handlers, and cross-cutting registry/
permission/security audits covering everything Phase 9 and Phase 10
added together.

Real desktop notifications are always faked in this file too --
app/notifications/tools.py's own _show_balloon() is monkeypatched, not
just notify(), so even the notify()-level tests never touch win32.

Run with:
    pytest -q
"""
from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.ai.commands import COMMAND_REGISTRY, CommandContext  # noqa: E402
from app.ai.orchestrator import execute_command, find_command  # noqa: E402
from app.core.config import settings  # noqa: E402
import app.core.database as database_mod  # noqa: E402
from app.security.permissions import DEFAULT_TOOL_LEVELS, PermissionLevel  # noqa: E402


@pytest.fixture
def episode_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_cyber_ai.db"
    monkeypatch.setattr(database_mod, "DB_PATH", db_path)
    database_mod.init_db()
    return db_path


@pytest.fixture(autouse=True)
def _no_real_balloons(monkeypatch):
    """Every test in this file gets a faked _show_balloon(), so no test
    here can ever pop a real Windows notification, even one that calls
    notify() directly rather than through set_episode_state()."""
    import app.notifications.tools as notifications_mod

    calls = []
    monkeypatch.setattr(
        notifications_mod, "_show_balloon",
        lambda title, message: calls.append((title, message)),
    )
    return calls


def _bare_episode(**overrides):
    from app.core.episodes import Episode

    base = dict(episode_id="episode-1", episode_number=1)
    base.update(overrides)
    return Episode(**base)


# =====================================================================
# app/social/tools.py -- platform validation
# =====================================================================

def test_platforms_are_exactly_the_four_from_the_spec():
    from app.social.tools import PLATFORMS

    assert set(PLATFORMS) == {"instagram", "facebook", "linkedin", "twitter"}


def test_validate_platform_normalizes_case_and_whitespace():
    from app.social.tools import validate_platform

    assert validate_platform("  Instagram  ") == "instagram"


def test_validate_platform_rejects_an_unsupported_platform():
    from app.social.tools import validate_platform

    with pytest.raises(ValueError):
        validate_platform("tiktok")


# =====================================================================
# app/social/tools.py -- draft creation and asset validation
# =====================================================================

def test_create_draft_post_starts_in_draft_state():
    from app.social.tools import SocialPostState, create_draft_post

    episode = _bare_episode(caption="hello")
    post = create_draft_post(episode, "instagram")
    assert post["state"] == SocialPostState.DRAFT.value
    assert post["platform"] == "instagram"
    assert episode.social_posts["instagram"] is post


def test_create_draft_post_uses_the_episode_caption_by_default():
    from app.social.tools import create_draft_post

    episode = _bare_episode(caption="episode caption")
    post = create_draft_post(episode, "facebook")
    assert post["caption"] == "episode caption"


def test_create_draft_post_honors_an_explicit_caption_override():
    from app.social.tools import create_draft_post

    episode = _bare_episode(caption="episode caption")
    post = create_draft_post(episode, "facebook", caption="custom caption")
    assert post["caption"] == "custom caption"


def test_create_draft_post_rejects_an_unsupported_platform():
    from app.social.tools import create_draft_post

    with pytest.raises(ValueError):
        create_draft_post(_bare_episode(), "tiktok")


def test_validate_post_assets_flags_a_missing_caption_and_video():
    from app.social.tools import validate_post_assets

    problems = validate_post_assets({"caption": "", "video_path": ""})
    assert any("caption" in p for p in problems)
    assert any("video" in p for p in problems)


def test_validate_post_assets_passes_when_caption_and_video_present(tmp_path):
    from app.social.tools import validate_post_assets

    video = tmp_path / "ep.mp4"
    video.write_bytes(b"x")
    problems = validate_post_assets({"caption": "hi", "video_path": str(video)})
    assert problems == []


def test_prepare_social_posts_covers_every_platform_by_default(tmp_path):
    from app.social.tools import PLATFORMS, prepare_social_posts

    video = tmp_path / "ep.mp4"
    video.write_bytes(b"x")
    episode = _bare_episode(video_path=str(video), caption="hi")
    results = prepare_social_posts(episode)
    assert set(results.keys()) == set(PLATFORMS)


def test_prepare_social_posts_accepts_a_platform_subset(tmp_path):
    from app.social.tools import prepare_social_posts

    video = tmp_path / "ep.mp4"
    video.write_bytes(b"x")
    episode = _bare_episode(video_path=str(video), caption="hi")
    results = prepare_social_posts(episode, platforms=["instagram"])
    assert set(results.keys()) == {"instagram"}


def test_prepare_social_posts_promotes_ready_posts(tmp_path):
    from app.social.tools import SocialPostState, prepare_social_posts

    video = tmp_path / "ep.mp4"
    video.write_bytes(b"x")
    episode = _bare_episode(video_path=str(video), caption="hi")
    results = prepare_social_posts(episode, platforms=["instagram"])
    assert results["instagram"]["state"] == SocialPostState.READY_TO_PUBLISH.value
    assert results["instagram"]["missing"] == []


def test_prepare_social_posts_leaves_incomplete_posts_in_draft():
    from app.social.tools import SocialPostState, prepare_social_posts

    episode = _bare_episode()  # no video, no caption
    results = prepare_social_posts(episode, platforms=["instagram"])
    assert results["instagram"]["state"] == SocialPostState.DRAFT.value
    assert results["instagram"]["missing"] != []


# =====================================================================
# app/social/tools.py -- provider boundary, never fakes success
# =====================================================================

@pytest.mark.parametrize("platform", ["instagram", "facebook", "linkedin", "twitter"])
def test_null_social_provider_reports_not_configured_for_every_platform(platform):
    from app.social.tools import get_social_provider

    provider = get_social_provider(platform)
    assert provider.is_configured() is False
    result = provider.publish({"caption": "x"})
    assert result.status == "PROVIDER_NOT_CONFIGURED"
    assert not result.ok


def test_request_social_publish_refuses_when_no_draft_exists():
    from app.social.tools import request_social_publish

    result = request_social_publish(_bare_episode(), "instagram")
    assert result.status == "ERROR"


def test_request_social_publish_refuses_when_draft_is_incomplete():
    from app.social.tools import create_draft_post, request_social_publish

    episode = _bare_episode()
    create_draft_post(episode, "instagram")  # no video/caption -> incomplete
    result = request_social_publish(episode, "instagram")
    assert result.status == "ERROR"


def test_request_social_publish_reports_provider_not_configured_when_ready(tmp_path):
    from app.social.tools import prepare_social_posts, request_social_publish

    video = tmp_path / "ep.mp4"
    video.write_bytes(b"x")
    episode = _bare_episode(video_path=str(video), caption="hi")
    prepare_social_posts(episode, platforms=["instagram"])
    result = request_social_publish(episode, "instagram")
    assert result.status == "PROVIDER_NOT_CONFIGURED"


def test_request_social_delete_never_succeeds():
    from app.social.tools import request_social_delete

    assert request_social_delete("instagram", "post-123").status != "SUCCESS"


def test_social_provider_never_falls_back_to_browser_automation():
    """Regression guard for the explicit spec requirement: no browser
    import/usage anywhere in the social provider path."""
    import inspect

    import app.social.tools as social_mod

    source = inspect.getsource(social_mod)
    assert "app.browser" not in source
    assert "browser.tools" not in source
    assert "browser.manager" not in source


# =====================================================================
# app/notifications/tools.py
# =====================================================================

def test_notify_shows_a_notification_for_a_known_event(_no_real_balloons):
    from app.notifications.tools import notify

    result = notify("thumbnail_ready", "episode-1")
    assert result is True
    assert _no_real_balloons == [("Thumbnail ready", "episode-1")]


def test_notify_uses_the_event_name_verbatim_when_unrecognized(_no_real_balloons):
    from app.notifications.tools import notify

    notify("some_custom_event", "detail text")
    assert _no_real_balloons == [("some_custom_event", "detail text")]


def test_notify_falls_back_to_the_title_when_no_detail_given(_no_real_balloons):
    from app.notifications.tools import notify

    notify("upload_completed")
    assert _no_real_balloons == [("Upload completed", "Upload completed")]


def test_notify_never_raises_when_the_display_call_fails(monkeypatch):
    import app.notifications.tools as notifications_mod

    def boom(title, message):
        raise OSError("no desktop session")

    monkeypatch.setattr(notifications_mod, "_show_balloon", boom)
    result = notifications_mod.notify("thumbnail_ready")  # must not raise
    assert result is False


@pytest.mark.parametrize("event", [
    "episode_analysis_complete", "scene_breakdown_complete", "image_prompts_ready",
    "images_generated", "image_qc_complete", "videos_generated", "video_qc_complete",
    "davinci_edit_ready", "sound_color_complete", "thumbnail_ready", "caption_ready",
    "mp4_export_complete", "episode_ready_to_upload", "upload_started",
    "upload_completed", "upload_failed",
])
def test_every_spec_listed_event_has_a_title(event):
    from app.notifications.tools import EPISODE_EVENTS, _EVENT_TITLES

    assert event in EPISODE_EVENTS
    assert event in _EVENT_TITLES
    assert _EVENT_TITLES[event]  # non-empty


def test_episode_events_has_exactly_sixteen_entries():
    from app.notifications.tools import EPISODE_EVENTS

    assert len(EPISODE_EVENTS) == 16


def test_notification_cannot_execute_arbitrary_code():
    """Regression guard: notify() only ever displays text -- no eval,
    exec, shell, or subprocess call anywhere in this module."""
    import inspect

    import app.notifications.tools as notifications_mod

    source = inspect.getsource(notifications_mod)
    for forbidden in ("subprocess", "os.system", "eval(", "exec(", "shell=True"):
        assert forbidden not in source


# =====================================================================
# Handlers -- via execute_command() with a real tmp_path DB
# =====================================================================

def test_handler_episode_prepare_creates_a_record(episode_db):
    result = execute_command("prepare Cyber Singh episode 1")
    assert result.ok
    assert "Episode 1" in result.response


def test_handler_episode_status_reports_not_prepared_when_missing(episode_db):
    result = execute_command("check episode 42")
    assert result.ok
    assert "has not been prepared" in result.response


def test_handler_episode_status_reports_full_status_after_prepare(episode_db):
    execute_command("prepare Cyber Singh episode 1")
    result = execute_command("check episode 1")
    assert result.ok
    assert "state is" in result.response
    assert "YouTube status is" in result.response


def test_handler_youtube_check_ready_reports_missing_assets(episode_db):
    execute_command("prepare Cyber Singh episode 1")
    result = execute_command("check if episode 1 is ready to upload")
    assert result.ok
    assert "not ready" in result.response


def test_handler_youtube_prepare_upload_reports_missing_assets(episode_db):
    execute_command("prepare Cyber Singh episode 1")
    result = execute_command("prepare YouTube upload for episode 1")
    assert result.ok
    assert "Cannot prepare" in result.response


def test_handler_social_prepare_posts_creates_drafts(episode_db):
    execute_command("prepare Cyber Singh episode 1")
    result = execute_command("prepare social posts for episode 1")
    assert result.ok
    assert "instagram" in result.response
    assert "facebook" in result.response
    assert "linkedin" in result.response
    assert "twitter" in result.response


def test_full_episode_workflow_reaches_ready_to_upload(episode_db, tmp_path):
    """One true end-to-end pass through the real registry, real
    handlers, real app/core/episodes.py persistence, and real
    app/youtube/tools.py + app/social/tools.py logic -- only the
    filesystem assets are pre-staged fixtures and desktop notifications
    are faked (see _no_real_balloons)."""
    execute_command("prepare Cyber Singh episode 1")

    from app.core.episodes import get_episode, save_episode

    episode = get_episode(1)
    video = tmp_path / "ep1.mp4"
    video.write_bytes(b"fake mp4")
    thumb = tmp_path / "ep1.jpg"
    thumb.write_bytes(b"fake jpg")
    episode.video_path = str(video)
    episode.thumbnail_path = str(thumb)
    episode.title = "Cyber Singh Episode 1"
    episode.caption = "Episode 1 is here!"
    save_episode(episode)

    ready = execute_command("check if episode 1 is ready to upload")
    assert ready.ok
    assert "ready to upload" in ready.response

    prepared = execute_command("prepare YouTube upload for episode 1")
    assert prepared.ok
    assert "metadata prepared" in prepared.response

    social = execute_command("prepare social posts for episode 1")
    assert social.ok
    assert "ready_to_publish" in social.response

    status = execute_command("check episode 1")
    assert status.ok
    assert "ready to upload" in status.response


def test_a_refused_youtube_operation_becomes_a_spoken_error_not_a_crash():
    class FakeContext:
        def youtube_check_ready(self, episode_number):
            raise RuntimeError("something broke")

    result = execute_command("check if episode 1 is ready to upload", context=FakeContext())
    assert not result.ok
    assert "something broke" in result.error


# =====================================================================
# Registry / permissions / security -- full Phase 9+10 audit
# =====================================================================

def test_command_context_gained_the_phase10_field():
    field_names = {f.name for f in dataclasses.fields(CommandContext)}
    assert "social_prepare_posts" in field_names


def test_command_context_has_no_social_publish_or_delete_field():
    field_names = {f.name for f in dataclasses.fields(CommandContext)}
    assert "social_publish" not in field_names
    assert "social_delete" not in field_names


def test_phase9_10_commands_are_appended_after_every_earlier_command():
    names = [c.name for c in COMMAND_REGISTRY]
    new_names = {
        "episode_prepare", "episode_status", "youtube_check_ready",
        "youtube_prepare_upload", "social_prepare_posts",
    }
    first_index = min(i for i, n in enumerate(names) if n in new_names)
    earlier = set(names[:first_index])
    assert not (earlier & new_names)
    assert "automation_run_build" in earlier
    assert "file_move" in earlier
    assert "browser_get_info" in earlier
    assert "open_chrome" in earlier


def test_social_write_permissions_are_declared_and_never_downgraded():
    assert DEFAULT_TOOL_LEVELS["social_publish"] == PermissionLevel.CONFIRM_REQUIRED
    assert DEFAULT_TOOL_LEVELS["social_delete"] == PermissionLevel.HIGH_RISK
    assert DEFAULT_TOOL_LEVELS["social_delete"].requires_confirmation


def test_no_command_in_the_registry_is_named_after_a_social_write_action():
    names = {c.name for c in COMMAND_REGISTRY}
    assert "social_publish" not in names
    assert "social_delete" not in names


@pytest.mark.parametrize(
    "transcript",
    [
        "publish episode 1 to instagram",
        "post episode 1 on facebook",
        "delete episode 1 from twitter",
        "share episode 1 on linkedin",
        "publish the social posts for episode 1",
    ],
)
def test_no_spoken_phrase_can_trigger_a_social_write_action(transcript):
    command, match = find_command(transcript)
    assert command is None


@pytest.mark.parametrize(
    "transcript,expected_name",
    [
        ("open chrome", "open_chrome"),
        ("system status", "system_status"),
        ("open the browser", "browser_open"),
        ("search for cats", "browser_search"),
        ("create a folder called notes in documents", "file_create_folder"),
        ("git status for cyber-laptop-agent", "automation_git_status"),
        ("run tests for cyber-laptop-agent", "automation_run_tests"),
        ("prepare Cyber Singh episode 1", "episode_prepare"),
        ("check episode 1", "episode_status"),
        ("check if episode 1 is ready to upload", "youtube_check_ready"),
        ("prepare YouTube upload for episode 1", "youtube_prepare_upload"),
        ("prepare social posts for episode 1", "social_prepare_posts"),
    ],
)
def test_full_registry_regression_phase1_through_10(transcript, expected_name):
    command, match = find_command(transcript)
    assert command is not None
    assert command.name == expected_name


def test_no_shell_execution_anywhere_in_phase9_10_source():
    """Regression guard: none of the Phase 9/10 modules ever set
    shell=True or call os.system/eval/exec."""
    import inspect

    import app.core.davinci as davinci_mod
    import app.core.episodes as episodes_mod
    import app.notifications.tools as notifications_mod
    import app.social.tools as social_mod
    import app.youtube.tools as youtube_mod

    for module in (davinci_mod, episodes_mod, notifications_mod, social_mod, youtube_mod):
        source = inspect.getsource(module)
        assert "shell=True" not in source
        assert "os.system(" not in source
        assert "eval(" not in source
        assert "exec(" not in source


def test_all_new_default_tool_levels_are_one_of_the_four_declared_levels():
    for name in (
        "episode_prepare", "episode_status", "youtube_check_ready", "youtube_prepare_upload",
        "youtube_upload", "youtube_publish", "youtube_delete", "davinci_check_status",
        "social_prepare_posts", "notification_send", "social_publish", "social_delete",
    ):
        assert DEFAULT_TOOL_LEVELS[name] in (
            PermissionLevel.SAFE, PermissionLevel.LOW_RISK,
            PermissionLevel.CONFIRM_REQUIRED, PermissionLevel.HIGH_RISK,
        )
