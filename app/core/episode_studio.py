"""
Phase 15 -- Episode Studio: the central, structured local workspace for
each Cyber Singh episode.

This module is deliberately thin. app/core/episodes.py (Phase 9) already
owns the Episode record itself -- episode number/name, workflow state,
and every metadata field (title, description, caption, hashtags, tags,
platform_metadata) -- persisted as the single source of truth in the
`episodes` SQLite table. This module does NOT duplicate any of that: it
only adds the one thing Phase 9 never needed, a real on-disk directory
tree per episode for the production assets every later phase (17
images, 19 videos, 21 DaVinci, 22 thumbnails) will read from and write
into:

    <episodes_root>/episode-<N>/
        assets/
        scenes/
        images/
        videos/
        audio/
        thumbnail/
        exports/
        logs/

No metadata file is written into that tree -- the Episode record in the
database stays the only source of truth for state/metadata, so nothing
can ever drift out of sync between a disk copy and the DB. Workspace
directory creation is plain `Path.mkdir(parents=True, exist_ok=True)`:
idempotent, additive, never deletes or overwrites anything that already
exists there.

Voice input can only ever select a bare episode NUMBER (always cast to
int before touching a path), so unlike app/files/tools.py or
app/automation/tools.py there is no spoken folder-name string to sanitize
-- but resolve_episode_workspace_root() still verifies the resolved path
stays under episodes_root() as defense in depth, matching every other
module's path-confinement discipline.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.core.config import settings
from app.core.episodes import Episode, get_episode, get_or_create_episode, list_episodes
from app.core.logging_setup import get_logger

logger = get_logger("core.episode_studio")


class EpisodeStudioError(Exception):
    """An episode workspace operation was given invalid input, or a
    filesystem operation failed. Caught by app/ai/orchestrator.py's
    generic error handler exactly like every other *Error type in this
    project -- never a crash, never silent."""


# The fixed set of subfolders every episode workspace gets. Order here
# is also the order spoken back to the user.
WORKSPACE_SUBDIRS: tuple[str, ...] = (
    "assets",
    "scenes",
    "images",
    "videos",
    "audio",
    "thumbnail",
    "exports",
    "logs",
)


def episodes_root() -> Path:
    """Resolves the configured (or default) root folder for all episode
    workspaces, creating it if needed. Never touches an episode-specific
    subfolder -- callers go through resolve_episode_workspace_root()
    for that."""
    configured = (settings.episodes_root or "").strip()
    root = Path(configured).resolve() if configured else (settings.data_dir / "episodes").resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def resolve_episode_workspace_root(episode_number: int) -> Path:
    """The one gate every workspace path in this module goes through.
    Resolves to <episodes_root>/episode-<N>, verifying (defense in
    depth) the resolved path is still inside episodes_root() -- exactly
    the same discipline as app/automation/tools.py::resolve_project_path()
    and app/files/tools.py::resolve_safe_path(), even though an
    int-cast episode number can never itself contain a path separator
    or "..". Raises EpisodeStudioError instead of returning a path
    outside the approved root."""
    try:
        number = int(episode_number)
    except (TypeError, ValueError):
        raise EpisodeStudioError(f"{episode_number!r} is not a valid episode number.") from None

    root = episodes_root()
    candidate = (root / f"episode-{number}").resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        raise EpisodeStudioError(
            f"Episode {number} resolves outside the episodes workspace root."
        ) from None
    return candidate


@dataclass
class EpisodeWorkspace:
    episode: Episode
    root: Path
    assets_dir: Path
    scenes_dir: Path
    images_dir: Path
    videos_dir: Path
    audio_dir: Path
    thumbnail_dir: Path
    exports_dir: Path
    logs_dir: Path
    workspace_exists: bool
    missing_subdirs: tuple[str, ...] = ()

    def paths(self) -> dict:
        return {name: str(getattr(self, f"{name}_dir")) for name in WORKSPACE_SUBDIRS}


def _build_workspace(episode: Episode, root: Path) -> EpisodeWorkspace:
    subdir_paths = {name: root / name for name in WORKSPACE_SUBDIRS}
    missing = tuple(name for name, p in subdir_paths.items() if not p.is_dir())
    return EpisodeWorkspace(
        episode=episode,
        root=root,
        assets_dir=subdir_paths["assets"],
        scenes_dir=subdir_paths["scenes"],
        images_dir=subdir_paths["images"],
        videos_dir=subdir_paths["videos"],
        audio_dir=subdir_paths["audio"],
        thumbnail_dir=subdir_paths["thumbnail"],
        exports_dir=subdir_paths["exports"],
        logs_dir=subdir_paths["logs"],
        workspace_exists=root.is_dir() and not missing,
        missing_subdirs=missing,
    )


def ensure_episode_workspace(episode_number: int, episode_name: str = "") -> EpisodeWorkspace:
    """
    Ensures episode `episode_number` has both a database record (reused
    from app/core/episodes.py::get_or_create_episode -- never
    reimplemented here) and a full on-disk directory tree. Safe to call
    repeatedly: mkdir(parents=True, exist_ok=True) never removes or
    overwrites anything already there.
    """
    episode = get_or_create_episode(episode_number, episode_name)
    root = resolve_episode_workspace_root(episode.episode_number)
    root.mkdir(parents=True, exist_ok=True)
    for name in WORKSPACE_SUBDIRS:
        (root / name).mkdir(parents=True, exist_ok=True)
    logger.info("Episode workspace ready: %s -> %s", episode.episode_id, root)
    return _build_workspace(episode, root)


def get_episode_workspace(episode_number: int) -> "EpisodeWorkspace | None":
    """Read-only lookup: returns None if the episode has no database
    record yet (never creates one), otherwise reports the workspace's
    actual current state on disk without creating or changing
    anything."""
    episode = get_episode(episode_number)
    if episode is None:
        return None
    root = resolve_episode_workspace_root(episode.episode_number)
    return _build_workspace(episode, root)


def list_episode_workspaces() -> list[EpisodeWorkspace]:
    """Read-only: one EpisodeWorkspace per existing episode record."""
    workspaces = []
    for episode in list_episodes():
        root = resolve_episode_workspace_root(episode.episode_number)
        workspaces.append(_build_workspace(episode, root))
    return workspaces


# --------------------------- voice-facing wrappers ---------------------------
# Thin SAFE wrappers -- what app/ai/orchestrator.py's default_context()
# wires into CommandContext. Local directory creation only; nothing
# external, nothing destructive, no path ever spoken aloud.

def voice_create_episode_workspace(episode_number: int) -> str:
    workspace = ensure_episode_workspace(episode_number)
    folders = ", ".join(WORKSPACE_SUBDIRS)
    return (
        f"Episode {workspace.episode.episode_number} workspace is ready with "
        f"{len(WORKSPACE_SUBDIRS)} folders: {folders}."
    )


def workspace_status_text(episode_number: int) -> str:
    """Short spoken clause describing workspace state, composed into
    the fuller "check episode <N>" status by app/ai/orchestrator.py."""
    workspace = get_episode_workspace(episode_number)
    if workspace is None:
        return "workspace not created yet"
    if workspace.workspace_exists:
        return "workspace ready"
    if not workspace.root.is_dir():
        return "workspace not created yet"
    missing = ", ".join(workspace.missing_subdirs)
    return f"workspace incomplete (missing: {missing})"
