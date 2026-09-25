"""
Phase 15 tests: Episode Studio (app/core/episode_studio.py) -- the
on-disk workspace layer built on top of Phase 9's existing Episode
record (app/core/episodes.py), plus the one new voice command it adds.

Uses a throwaway SQLite database (tmp_path) for episode persistence,
exactly like test_phase9.py/test_phase10.py, and a throwaway
episodes_root (tmp_path) so this suite never touches the real
data/episodes folder. Real desktop notifications are always faked.

Run with:
    pytest -q
"""
from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.ai.commands import COMMAND_REGISTRY  # noqa: E402
from app.ai.orchestrator import execute_command, find_command  # noqa: E402
from app.core.config import settings  # noqa: E402
import app.core.database as database_mod  # noqa: E402
import app.core.episode_studio as studio_mod  # noqa: E402
from app.security.permissions import DEFAULT_TOOL_LEVELS, PermissionLevel  # noqa: E402


@pytest.fixture
def episode_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_cyber_ai.db"
    monkeypatch.setattr(database_mod, "DB_PATH", db_path)
    database_mod.init_db()
    return db_path


@pytest.fixture
def studio_root(tmp_path, monkeypatch):
    """Points app.core.episode_studio's episodes_root() at a throwaway
    folder so this suite never creates/touches data/episodes for real.
    Settings is a frozen dataclass, so (like test_phase8.py's `sandbox`
    fixture) this replaces the module-local `settings` name inside
    app.core.episode_studio rather than mutating the shared singleton."""
    root = tmp_path / "episodes_workspace_root"
    fake_settings = dataclasses.replace(settings, episodes_root=str(root))
    monkeypatch.setattr(studio_mod, "settings", fake_settings)
    return root


@pytest.fixture(autouse=True)
def _no_real_notifications(monkeypatch):
    import app.notifications.tools as notifications_mod

    monkeypatch.setattr(notifications_mod, "notify", lambda event, detail="": True)


# =====================================================================
# episodes_root() / resolve_episode_workspace_root()
# =====================================================================

def test_episodes_root_defaults_to_data_dir_episodes_when_unconfigured(monkeypatch, tmp_path):
    fake_settings = dataclasses.replace(settings, episodes_root="", data_dir=tmp_path)
    monkeypatch.setattr(studio_mod, "settings", fake_settings)
    root = studio_mod.episodes_root()
    assert root == (tmp_path / "episodes").resolve()
    assert root.is_dir()


def test_episodes_root_honors_explicit_override(studio_root):
    import app.core.episode_studio as studio_mod

    root = studio_mod.episodes_root()
    assert root == studio_root.resolve()
    assert root.is_dir()


def test_resolve_episode_workspace_root_stays_under_episodes_root(studio_root):
    import app.core.episode_studio as studio_mod

    resolved = studio_mod.resolve_episode_workspace_root(7)
    assert resolved == studio_mod.episodes_root() / "episode-7"
    resolved.relative_to(studio_mod.episodes_root())  # raises if outside


def test_resolve_episode_workspace_root_rejects_non_integer(studio_root):
    import app.core.episode_studio as studio_mod

    with pytest.raises(studio_mod.EpisodeStudioError):
        studio_mod.resolve_episode_workspace_root("../../etc")


# =====================================================================
# ensure_episode_workspace() / get_episode_workspace()
# =====================================================================

def test_ensure_episode_workspace_creates_all_eight_subdirs(episode_db, studio_root):
    import app.core.episode_studio as studio_mod

    workspace = studio_mod.ensure_episode_workspace(3, "Test Episode")
    assert workspace.episode.episode_number == 3
    assert workspace.episode.episode_name == "Test Episode"
    assert workspace.workspace_exists
    assert workspace.missing_subdirs == ()
    for name in studio_mod.WORKSPACE_SUBDIRS:
        assert getattr(workspace, f"{name}_dir").is_dir()


def test_ensure_episode_workspace_reuses_existing_episode_record_not_duplicated(episode_db, studio_root):
    """Confirms this module builds on app.core.episodes.get_or_create_episode
    rather than reimplementing episode-record creation."""
    from app.core.episodes import get_episode
    import app.core.episode_studio as studio_mod

    studio_mod.ensure_episode_workspace(5, "Reused Record")
    db_episode = get_episode(5)
    assert db_episode is not None
    assert db_episode.episode_name == "Reused Record"


def test_ensure_episode_workspace_is_idempotent_and_non_destructive(episode_db, studio_root):
    """A second call must never remove or overwrite anything already
    present in the workspace."""
    import app.core.episode_studio as studio_mod

    workspace = studio_mod.ensure_episode_workspace(9)
    marker = workspace.images_dir / "keep-me.txt"
    marker.write_text("do not delete", encoding="utf-8")

    studio_mod.ensure_episode_workspace(9)  # call again

    assert marker.exists()
    assert marker.read_text(encoding="utf-8") == "do not delete"


def test_get_episode_workspace_returns_none_for_unprepared_episode(episode_db, studio_root):
    import app.core.episode_studio as studio_mod

    assert studio_mod.get_episode_workspace(999) is None


def test_get_episode_workspace_reports_not_created_before_ensure(episode_db, studio_root):
    """Prepared (has a DB record) but the workspace directories were
    never created -- must report incomplete, not crash, not create
    anything itself (read-only)."""
    from app.core.episodes import get_or_create_episode
    import app.core.episode_studio as studio_mod

    get_or_create_episode(11, "Not Yet On Disk")
    workspace = studio_mod.get_episode_workspace(11)
    assert workspace is not None
    assert not workspace.workspace_exists
    assert not workspace.root.exists()  # read-only lookup created nothing


def test_get_episode_workspace_reports_ready_after_ensure(episode_db, studio_root):
    import app.core.episode_studio as studio_mod

    studio_mod.ensure_episode_workspace(12)
    workspace = studio_mod.get_episode_workspace(12)
    assert workspace.workspace_exists
    assert workspace.missing_subdirs == ()


def test_list_episode_workspaces_covers_every_episode_record(episode_db, studio_root):
    import app.core.episode_studio as studio_mod

    studio_mod.ensure_episode_workspace(1)
    studio_mod.ensure_episode_workspace(2)
    workspaces = studio_mod.list_episode_workspaces()
    assert {w.episode.episode_number for w in workspaces} == {1, 2}


def test_workspace_paths_helper_returns_all_eight_named_dirs(episode_db, studio_root):
    import app.core.episode_studio as studio_mod

    workspace = studio_mod.ensure_episode_workspace(4)
    paths = workspace.paths()
    assert set(paths.keys()) == set(studio_mod.WORKSPACE_SUBDIRS)


# =====================================================================
# workspace_status_text() -- composed into "check episode <N>"
# =====================================================================

def test_workspace_status_text_not_created_yet(episode_db, studio_root):
    import app.core.episode_studio as studio_mod

    assert studio_mod.workspace_status_text(50) == "workspace not created yet"


def test_workspace_status_text_ready(episode_db, studio_root):
    import app.core.episode_studio as studio_mod

    studio_mod.ensure_episode_workspace(51)
    assert studio_mod.workspace_status_text(51) == "workspace ready"


def test_workspace_status_text_incomplete_when_a_subdir_is_removed(episode_db, studio_root):
    import shutil

    import app.core.episode_studio as studio_mod

    workspace = studio_mod.ensure_episode_workspace(52)
    shutil.rmtree(workspace.videos_dir)
    status = studio_mod.workspace_status_text(52)
    assert "incomplete" in status
    assert "videos" in status


# =====================================================================
# Voice command: episode_workspace_create
# =====================================================================

@pytest.mark.parametrize("transcript", [
    "create episode 1 workspace",
    "set up episode 1 workspace",
    "setup episode 1 workspace",
])
def test_episode_workspace_create_phrases_resolve_to_the_command(transcript):
    command, match = find_command(transcript)
    assert command is not None
    assert command.name == "episode_workspace_create"
    assert match.group("episode") == "1"


def test_handler_episode_workspace_create_creates_real_directories(episode_db, studio_root):
    import app.core.episode_studio as studio_mod

    result = execute_command("create episode 8 workspace")
    assert result.ok
    for name in studio_mod.WORKSPACE_SUBDIRS:
        assert name in result.response
    workspace = studio_mod.get_episode_workspace(8)
    assert workspace.workspace_exists


def test_handler_episode_workspace_create_never_speaks_a_raw_filesystem_path(episode_db, studio_root):
    result = execute_command("create episode 13 workspace")
    assert result.ok
    assert str(studio_root) not in result.response
    assert "\\" not in result.response
    assert "/" not in result.response


def test_episode_prepare_alone_does_not_create_any_workspace_directories(episode_db, studio_root):
    """Regression guard: the existing Phase 9 "prepare Cyber Singh
    episode <N>" command must stay exactly what it was -- a database
    record only, no filesystem side effect coupled in by this phase."""
    import app.core.episode_studio as studio_mod

    result = execute_command("prepare Cyber Singh episode 20")
    assert result.ok
    workspace = studio_mod.get_episode_workspace(20)
    assert workspace is not None
    assert not workspace.workspace_exists
    assert not workspace.root.exists()


def test_episode_status_now_reports_workspace_clause(episode_db, studio_root):
    execute_command("prepare Cyber Singh episode 21")
    result = execute_command("check episode 21")
    assert result.ok
    assert "state is" in result.response
    assert "YouTube status is" in result.response
    assert "workspace not created yet" in result.response

    execute_command("create episode 21 workspace")
    result = execute_command("check episode 21")
    assert "workspace ready" in result.response


# =====================================================================
# Security / registry consistency
# =====================================================================

def test_episode_workspace_create_is_safe_in_both_registry_and_permissions():
    command = next(c for c in COMMAND_REGISTRY if c.name == "episode_workspace_create")
    assert command.permission == PermissionLevel.SAFE
    assert DEFAULT_TOOL_LEVELS["episode_workspace_create"] == PermissionLevel.SAFE


def test_episode_workspace_create_registered_exactly_once():
    names = [c.name for c in COMMAND_REGISTRY if c.name == "episode_workspace_create"]
    assert len(names) == 1


def test_episode_studio_module_has_no_shell_or_network_calls():
    """Regression guard: this module only ever creates local
    directories -- no subprocess, no network client, no eval/exec."""
    import inspect

    import app.core.episode_studio as studio_mod

    source = inspect.getsource(studio_mod)
    for forbidden in ("subprocess", "socket", "requests.", "urllib", "eval(", "exec(", "shell=True"):
        assert forbidden not in source
