"""
Phase 9 tests: the shared CYBER SINGH EPISODES workflow foundation
(app/core/episodes.py, app/core/providers.py, app/core/davinci.py) and
the YouTube module (app/youtube/tools.py).

Uses a throwaway SQLite database (tmp_path) for every episode
persistence test -- app.core.episodes/database's DB_PATH is
monkeypatched, so nothing here ever touches the real
data/cyber_ai.db. Real desktop notifications are always faked
(app.notifications.tools.notify monkeypatched) so this suite never pops
a visible Windows balloon during `pytest -q`.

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
from app.ai.orchestrator import find_command  # noqa: E402
from app.core.config import Settings, settings  # noqa: E402
import app.core.database as database_mod  # noqa: E402
from app.core.providers import PROVIDER_STATUSES, ProviderResult  # noqa: E402
from app.security.permissions import DEFAULT_TOOL_LEVELS, PermissionLevel  # noqa: E402


# --------------------------- shared DB sandbox fixture ---------------------------

@pytest.fixture
def episode_db(tmp_path, monkeypatch):
    """Points app.core.database at a throwaway SQLite file and
    initializes the schema, so episode persistence tests never touch
    the real data/cyber_ai.db."""
    db_path = tmp_path / "test_cyber_ai.db"
    monkeypatch.setattr(database_mod, "DB_PATH", db_path)
    database_mod.init_db()
    return db_path


@pytest.fixture(autouse=True)
def _no_real_notifications(monkeypatch):
    """Every test in this file gets a faked notify() by default, so a
    real Windows balloon is never popped during automated test runs.
    Tests that specifically verify notification firing inspect the
    calls list this records."""
    import app.notifications.tools as notifications_mod

    calls = []
    monkeypatch.setattr(
        notifications_mod, "notify",
        lambda event, detail="": calls.append((event, detail)) or True,
    )
    return calls


# =====================================================================
# app/core/providers.py -- shared provider result type
# =====================================================================

@pytest.mark.parametrize("status", PROVIDER_STATUSES)
def test_provider_result_accepts_every_declared_status(status):
    result = ProviderResult(status=status, message="x")
    assert result.status == status


def test_provider_result_rejects_an_unknown_status():
    with pytest.raises(ValueError):
        ProviderResult(status="MADE_UP_STATUS", message="x")


def test_provider_result_ok_is_true_only_for_success():
    assert ProviderResult(status="SUCCESS", message="x").ok is True
    for status in PROVIDER_STATUSES:
        if status != "SUCCESS":
            assert ProviderResult(status=status, message="x").ok is False


# =====================================================================
# app/core/episodes.py -- state model
# =====================================================================

def test_episode_state_has_every_state_from_the_spec():
    from app.core.episodes import EpisodeState

    expected = [
        "STORY_RECEIVED", "ANALYZING", "ANALYSIS_COMPLETE",
        "SCENE_BREAKDOWN_COMPLETE", "IMAGE_PROMPTS_READY", "IMAGES_GENERATED",
        "IMAGE_QC_COMPLETE", "VIDEOS_GENERATED", "VIDEO_QC_COMPLETE",
        "DAVINCI_EDIT_READY", "SOUND_COLOR_COMPLETE", "THUMBNAIL_READY",
        "CAPTION_READY", "EXPORT_COMPLETE", "READY_TO_UPLOAD",
        "UPLOAD_PENDING", "UPLOADED", "PUBLISHED", "FAILED",
    ]
    actual = [s.value for s in EpisodeState]
    assert actual == expected


def test_new_episode_defaults_to_story_received():
    from app.core.episodes import Episode, EpisodeState

    episode = Episode(episode_id="episode-1", episode_number=1)
    assert episode.state == EpisodeState.STORY_RECEIVED


def test_episode_to_dict_and_from_dict_round_trip():
    from app.core.episodes import Episode, EpisodeState

    episode = Episode(
        episode_id="episode-5", episode_number=5, episode_name="Pilot",
        state=EpisodeState.CAPTION_READY, hashtags=["#a", "#b"], tags=["x"],
    )
    restored = Episode.from_dict(episode.to_dict())
    assert restored == episode
    assert isinstance(restored.state, EpisodeState)


def test_episode_to_dict_serializes_state_as_a_plain_string():
    from app.core.episodes import Episode, EpisodeState
    import json

    episode = Episode(episode_id="episode-1", episode_number=1, state=EpisodeState.ANALYZING)
    # Must be JSON-serializable directly -- this is exactly how it's
    # persisted (see save_episode()).
    encoded = json.dumps(episode.to_dict())
    assert json.loads(encoded)["state"] == "ANALYZING"


# =====================================================================
# app/core/episodes.py -- persistence (real SQLite, tmp_path sandbox)
# =====================================================================

def test_get_episode_returns_none_when_not_found(episode_db):
    from app.core.episodes import get_episode

    assert get_episode(999) is None


def test_get_or_create_episode_creates_then_reuses(episode_db):
    from app.core.episodes import get_or_create_episode

    first = get_or_create_episode(1, episode_name="Pilot")
    second = get_or_create_episode(1, episode_name="Ignored the second time")
    assert first.episode_id == second.episode_id
    assert second.episode_name == "Pilot"


def test_save_episode_persists_changes(episode_db):
    from app.core.episodes import get_episode, get_or_create_episode, save_episode

    episode = get_or_create_episode(2)
    episode.title = "A Title"
    save_episode(episode)

    reloaded = get_episode(2)
    assert reloaded.title == "A Title"


def test_save_episode_sets_created_at_and_updated_at(episode_db):
    from app.core.episodes import get_or_create_episode

    episode = get_or_create_episode(3)
    assert episode.created_at
    assert episode.updated_at


def test_list_episodes_returns_every_saved_episode(episode_db):
    from app.core.episodes import get_or_create_episode, list_episodes

    get_or_create_episode(1)
    get_or_create_episode(2)
    ids = {e.episode_id for e in list_episodes()}
    assert ids == {"episode-1", "episode-2"}


def test_episode_persistence_is_isolated_from_the_real_database(episode_db, monkeypatch):
    """Regression guard: this fixture must actually redirect storage,
    not just appear to."""
    import app.core.database as db

    assert db.DB_PATH == episode_db
    assert db.DB_PATH.name == "test_cyber_ai.db"


# =====================================================================
# app/core/episodes.py -- set_episode_state() + notification wiring
# =====================================================================

def test_set_episode_state_updates_and_persists(episode_db):
    from app.core.episodes import EpisodeState, get_episode, get_or_create_episode, set_episode_state

    episode = get_or_create_episode(1)
    set_episode_state(episode, EpisodeState.ANALYZING)
    assert episode.state == EpisodeState.ANALYZING
    assert get_episode(1).state == EpisodeState.ANALYZING


def test_set_episode_state_accepts_a_plain_string(episode_db):
    from app.core.episodes import EpisodeState, get_or_create_episode, set_episode_state

    episode = get_or_create_episode(1)
    set_episode_state(episode, "ANALYZING")
    assert episode.state == EpisodeState.ANALYZING


def test_set_episode_state_rejects_an_unknown_state(episode_db):
    from app.core.episodes import EpisodeError, get_or_create_episode, set_episode_state

    episode = get_or_create_episode(1)
    with pytest.raises(EpisodeError):
        set_episode_state(episode, "NOT_A_REAL_STATE")


def test_set_episode_state_fires_the_mapped_notification(episode_db, _no_real_notifications):
    from app.core.episodes import EpisodeState, get_or_create_episode, set_episode_state

    episode = get_or_create_episode(1)
    set_episode_state(episode, EpisodeState.THUMBNAIL_READY)
    assert ("thumbnail_ready", episode.episode_id) in _no_real_notifications


def test_set_episode_state_fires_no_notification_for_an_unmapped_state(
    episode_db, _no_real_notifications
):
    from app.core.episodes import EpisodeState, get_or_create_episode, set_episode_state

    episode = get_or_create_episode(1)
    set_episode_state(episode, EpisodeState.ANALYZING)  # not in STATE_NOTIFICATION_EVENTS
    assert _no_real_notifications == []


def test_set_episode_state_notify_false_suppresses_it(episode_db, _no_real_notifications):
    from app.core.episodes import EpisodeState, get_or_create_episode, set_episode_state

    episode = get_or_create_episode(1)
    set_episode_state(episode, EpisodeState.THUMBNAIL_READY, notify=False)
    assert _no_real_notifications == []


def test_a_notification_failure_never_breaks_the_state_save(episode_db, monkeypatch):
    import app.notifications.tools as notifications_mod
    from app.core.episodes import EpisodeState, get_episode, get_or_create_episode, set_episode_state

    def boom(event, detail=""):
        raise RuntimeError("notification backend exploded")

    monkeypatch.setattr(notifications_mod, "notify", boom)
    episode = get_or_create_episode(1)
    set_episode_state(episode, EpisodeState.THUMBNAIL_READY)  # must not raise
    assert get_episode(1).state == EpisodeState.THUMBNAIL_READY


# =====================================================================
# app/core/davinci.py -- DaVinci Resolve integration boundary
# =====================================================================

def test_get_resolve_status_reports_not_configured_when_module_missing(tmp_path, monkeypatch):
    import app.core.davinci as davinci_mod

    monkeypatch.setattr(davinci_mod, "_script_modules_dir", lambda: tmp_path / "nonexistent")
    result = davinci_mod.get_resolve_status()
    assert result.status == "PROVIDER_NOT_CONFIGURED"
    assert not result.ok


def test_get_resolve_status_reports_not_configured_when_scriptapp_returns_none(
    tmp_path, monkeypatch
):
    import types
    import app.core.davinci as davinci_mod

    modules_dir = tmp_path / "Modules"
    modules_dir.mkdir()
    (modules_dir / "DaVinciResolveScript.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(davinci_mod, "_script_modules_dir", lambda: modules_dir)

    fake_module = types.SimpleNamespace(scriptapp=lambda name: None)
    monkeypatch.setitem(sys.modules, "DaVinciResolveScript", fake_module)

    result = davinci_mod.get_resolve_status()
    assert result.status == "PROVIDER_NOT_CONFIGURED"
    assert "External scripting" in result.message


def test_get_resolve_status_reports_success_when_connected(tmp_path, monkeypatch):
    import types
    import app.core.davinci as davinci_mod

    (tmp_path / "DaVinciResolveScript.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(davinci_mod, "_script_modules_dir", lambda: tmp_path)

    class FakeProject:
        def GetName(self):
            return "My Episode Project"

    class FakeProjectManager:
        def GetCurrentProject(self):
            return FakeProject()

    class FakeResolve:
        def GetProjectManager(self):
            return FakeProjectManager()

    fake_module = types.SimpleNamespace(scriptapp=lambda name: FakeResolve())
    monkeypatch.setitem(sys.modules, "DaVinciResolveScript", fake_module)

    result = davinci_mod.get_resolve_status()
    assert result.status == "SUCCESS"
    assert result.ok
    assert result.data["current_project"] == "My Episode Project"


def test_is_resolve_available_matches_get_resolve_status_ok(tmp_path, monkeypatch):
    import app.core.davinci as davinci_mod

    monkeypatch.setattr(davinci_mod, "_script_modules_dir", lambda: tmp_path / "nowhere")
    assert davinci_mod.is_resolve_available() is False


def test_get_resolve_status_never_raises_on_a_broken_scriptapp_call(tmp_path, monkeypatch):
    import types
    import app.core.davinci as davinci_mod

    (tmp_path / "DaVinciResolveScript.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(davinci_mod, "_script_modules_dir", lambda: tmp_path)

    def boom(name):
        raise RuntimeError("scripting DLL crashed")

    fake_module = types.SimpleNamespace(scriptapp=boom)
    monkeypatch.setitem(sys.modules, "DaVinciResolveScript", fake_module)

    result = davinci_mod.get_resolve_status()  # must not raise
    assert result.status == "ERROR"


def test_get_resolve_status_against_the_real_machine():
    """LIVE (not faked): the real, unmocked check against whatever
    DaVinci Resolve state actually exists on this machine right now.
    Never raises, and never reports SUCCESS unless a real connection
    was actually made -- this is the one test in this file that
    exercises the genuine detection path end to end."""
    from app.core.davinci import get_resolve_status

    result = get_resolve_status()
    assert result.status in ("PROVIDER_NOT_CONFIGURED", "SUCCESS", "ERROR")
    assert result.message


# =====================================================================
# app/youtube/tools.py -- SAFE/local validation and status
# =====================================================================

def _bare_episode(**overrides):
    from app.core.episodes import Episode

    base = dict(episode_id="episode-1", episode_number=1)
    base.update(overrides)
    return Episode(**base)


def test_validate_episode_for_youtube_lists_every_missing_requirement():
    from app.youtube.tools import validate_episode_for_youtube

    episode = _bare_episode()
    problems = validate_episode_for_youtube(episode)
    assert len(problems) == 4  # video, thumbnail, title, description/caption


def test_validate_episode_for_youtube_passes_when_everything_present(tmp_path):
    from app.youtube.tools import validate_episode_for_youtube

    video = tmp_path / "ep.mp4"
    video.write_bytes(b"x")
    thumb = tmp_path / "ep.jpg"
    thumb.write_bytes(b"x")
    episode = _bare_episode(
        video_path=str(video), thumbnail_path=str(thumb),
        title="Title", description="Desc",
    )
    assert validate_episode_for_youtube(episode) == []


def test_validate_episode_for_youtube_accepts_caption_in_place_of_description(tmp_path):
    from app.youtube.tools import validate_episode_for_youtube

    video = tmp_path / "ep.mp4"
    video.write_bytes(b"x")
    thumb = tmp_path / "ep.jpg"
    thumb.write_bytes(b"x")
    episode = _bare_episode(video_path=str(video), thumbnail_path=str(thumb), title="T", caption="C")
    assert validate_episode_for_youtube(episode) == []


def test_validate_episode_for_youtube_rejects_a_path_that_does_not_exist():
    from app.youtube.tools import validate_episode_for_youtube

    episode = _bare_episode(video_path="/nonexistent/file.mp4", thumbnail_path="/nonexistent/thumb.jpg")
    problems = validate_episode_for_youtube(episode)
    assert any("MP4" in p for p in problems)
    assert any("thumbnail" in p for p in problems)


def test_check_episode_youtube_status_not_ready_when_incomplete():
    from app.youtube.tools import YouTubeReadinessStatus, check_episode_youtube_status

    episode = _bare_episode()
    assert check_episode_youtube_status(episode) == YouTubeReadinessStatus.NOT_READY.value
    assert episode.youtube_status == YouTubeReadinessStatus.NOT_READY.value


def test_check_episode_youtube_status_ready_when_complete(tmp_path):
    from app.youtube.tools import YouTubeReadinessStatus, check_episode_youtube_status

    video = tmp_path / "ep.mp4"
    video.write_bytes(b"x")
    thumb = tmp_path / "ep.jpg"
    thumb.write_bytes(b"x")
    episode = _bare_episode(video_path=str(video), thumbnail_path=str(thumb), title="T", caption="C")
    assert check_episode_youtube_status(episode) == YouTubeReadinessStatus.READY_TO_UPLOAD.value


@pytest.mark.parametrize(
    "advanced_status",
    ["UPLOAD_PENDING", "UPLOADED", "PUBLISHED"],
)
def test_check_episode_youtube_status_never_regresses_an_advanced_status(advanced_status):
    from app.youtube.tools import check_episode_youtube_status

    # Assets missing, but the episode already progressed past readiness
    # (e.g. it was uploaded, then someone moved the source file).
    episode = _bare_episode(youtube_status=advanced_status)
    assert check_episode_youtube_status(episode) == advanced_status
    assert episode.youtube_status == advanced_status


def test_prepare_youtube_metadata_reflects_the_episode():
    from app.youtube.tools import prepare_youtube_metadata

    episode = _bare_episode(title="T", description="D", tags=["a"], hashtags=["#b"])
    metadata = prepare_youtube_metadata(episode)
    assert metadata["title"] == "T"
    assert metadata["description"] == "D"
    assert metadata["tags"] == ["a"]
    assert metadata["hashtags"] == ["#b"]


def test_prepare_youtube_metadata_falls_back_to_caption_for_description():
    from app.youtube.tools import prepare_youtube_metadata

    episode = _bare_episode(title="T", caption="C only")
    assert prepare_youtube_metadata(episode)["description"] == "C only"


# =====================================================================
# app/youtube/tools.py -- provider boundary, never fakes success
# =====================================================================

def test_null_youtube_provider_reports_not_configured_by_default(monkeypatch):
    from app.youtube.tools import get_youtube_provider
    import app.youtube.tools as youtube_mod

    fake_settings = dataclasses.replace(
        settings, youtube_client_id="", youtube_client_secret="", youtube_refresh_token=""
    )
    monkeypatch.setattr(youtube_mod, "settings", fake_settings)
    provider = get_youtube_provider()
    assert provider.is_configured() is False
    result = provider.upload_video(_bare_episode())
    assert result.status == "PROVIDER_NOT_CONFIGURED"


def test_null_youtube_provider_reports_not_implemented_when_credentials_present(monkeypatch):
    import app.youtube.tools as youtube_mod

    fake_settings = dataclasses.replace(
        settings, youtube_client_id="id", youtube_client_secret="secret", youtube_refresh_token="token"
    )
    monkeypatch.setattr(youtube_mod, "settings", fake_settings)
    provider = youtube_mod.get_youtube_provider()
    assert provider.is_configured() is True
    result = provider.upload_video(_bare_episode())
    assert result.status == "NOT_IMPLEMENTED"
    assert result.ok is False


def test_null_youtube_provider_never_reports_success_for_any_action(monkeypatch):
    import app.youtube.tools as youtube_mod

    fake_settings = dataclasses.replace(
        settings, youtube_client_id="id", youtube_client_secret="secret", youtube_refresh_token="token"
    )
    monkeypatch.setattr(youtube_mod, "settings", fake_settings)
    provider = youtube_mod.get_youtube_provider()
    episode = _bare_episode()
    for result in (
        provider.upload_video(episode),
        provider.set_title("vid", "t"),
        provider.set_description("vid", "d"),
        provider.upload_thumbnail("vid", "p"),
        provider.set_visibility("vid", "public"),
        provider.publish("vid"),
        provider.delete_video("vid"),
    ):
        assert result.status != "SUCCESS"


def test_request_youtube_upload_refuses_when_episode_not_ready():
    from app.youtube.tools import request_youtube_upload

    result = request_youtube_upload(_bare_episode())
    assert result.status == "ERROR"
    assert not result.ok


def test_request_youtube_upload_reports_provider_not_configured_when_ready(tmp_path):
    from app.youtube.tools import request_youtube_upload

    video = tmp_path / "ep.mp4"
    video.write_bytes(b"x")
    thumb = tmp_path / "ep.jpg"
    thumb.write_bytes(b"x")
    episode = _bare_episode(video_path=str(video), thumbnail_path=str(thumb), title="T", caption="C")
    result = request_youtube_upload(episode)
    assert result.status == "PROVIDER_NOT_CONFIGURED"


def test_request_youtube_delete_never_succeeds():
    from app.youtube.tools import request_youtube_delete

    assert request_youtube_delete("some-video-id").status != "SUCCESS"


# =====================================================================
# No credential leakage
# =====================================================================

def test_youtube_credentials_are_masked_in_redacted_settings(monkeypatch):
    fake_settings = dataclasses.replace(
        settings,
        youtube_client_id="real-client-id-12345",
        youtube_client_secret="super-secret-value",
        youtube_refresh_token="refresh-token-xyz",
    )
    redacted = fake_settings.redacted()
    for value in redacted.values():
        assert "real-client-id-12345" not in str(value)
        assert "super-secret-value" not in str(value)
        assert "refresh-token-xyz" not in str(value)
    assert redacted["youtube_client_secret"] == "SET"
    assert redacted["youtube_refresh_token"] == "SET"


def test_provider_not_configured_message_never_contains_a_secret_value(monkeypatch):
    import app.youtube.tools as youtube_mod

    fake_settings = dataclasses.replace(
        settings,
        youtube_client_id="id-value",
        youtube_client_secret="TOP_SECRET_VALUE",
        youtube_refresh_token="REFRESH_SECRET_VALUE",
    )
    monkeypatch.setattr(youtube_mod, "settings", fake_settings)
    result = youtube_mod.get_youtube_provider().upload_video(_bare_episode())
    assert "TOP_SECRET_VALUE" not in result.message
    assert "REFRESH_SECRET_VALUE" not in result.message


# =====================================================================
# CommandContext shape, registry, permissions
# =====================================================================

def test_command_context_gained_the_phase9_fields():
    field_names = {f.name for f in dataclasses.fields(CommandContext)}
    assert {
        "episode_prepare", "episode_status", "youtube_check_ready", "youtube_prepare_upload",
    } <= field_names


def test_command_context_has_no_upload_publish_delete_fields():
    field_names = {f.name for f in dataclasses.fields(CommandContext)}
    for forbidden in ("youtube_upload", "youtube_publish", "youtube_delete"):
        assert forbidden not in field_names


@pytest.mark.parametrize(
    "name,permission",
    [
        ("episode_prepare", PermissionLevel.SAFE),
        ("episode_status", PermissionLevel.SAFE),
        ("youtube_check_ready", PermissionLevel.SAFE),
        ("youtube_prepare_upload", PermissionLevel.SAFE),
    ],
)
def test_each_phase9_command_has_the_expected_permission_level(name, permission):
    command = next(c for c in COMMAND_REGISTRY if c.name == name)
    assert command.permission == permission
    assert DEFAULT_TOOL_LEVELS[name] == permission
    assert not command.permission.requires_confirmation


def test_youtube_write_permissions_are_declared_and_never_downgraded():
    assert DEFAULT_TOOL_LEVELS["youtube_upload"] == PermissionLevel.CONFIRM_REQUIRED
    assert DEFAULT_TOOL_LEVELS["youtube_publish"] == PermissionLevel.CONFIRM_REQUIRED
    assert DEFAULT_TOOL_LEVELS["youtube_delete"] == PermissionLevel.HIGH_RISK
    assert DEFAULT_TOOL_LEVELS["youtube_delete"].requires_confirmation


def test_no_command_in_the_registry_is_named_after_a_youtube_write_action():
    names = {c.name for c in COMMAND_REGISTRY}
    assert "youtube_upload" not in names
    assert "youtube_publish" not in names
    assert "youtube_delete" not in names


@pytest.mark.parametrize(
    "transcript",
    [
        "upload episode 1 to youtube",
        "publish episode 1 on youtube",
        "delete episode 1 from youtube",
        "upload the video for episode 1",
        "make episode 1 public",
    ],
)
def test_no_spoken_phrase_can_trigger_a_youtube_write_action(transcript):
    command, match = find_command(transcript)
    assert command is None
