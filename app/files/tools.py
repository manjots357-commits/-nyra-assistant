"""
Phase 7 file management -- allowlisted, non-destructive file operations
only.

Split the same way app/browser/tools.py and app/windows/launcher.py are:
a small, fixed set of named POLICY (which folders are reachable at all)
plus plain MECHANISM functions (create/list/read/move) that only ever
touch a path that has already passed through resolve_safe_path() below.
There is no code path from voice input to a shell, `os.system`, or an
arbitrary filesystem path anywhere in this file.

Voice input can only ever select:
  1. a fixed "location" keyword -- "desktop", "documents", "downloads",
     or the folder-name key of an extra path configured via
     FILE_APPROVED_FOLDERS in .env (see _approved_folders()) -- never an
     arbitrary spoken directory path.
  2. a bare file/folder "name" within that location -- rejected outright
     if it contains a path separator, a drive prefix, or ".." (see
     _safe_name()), so it can never climb out of the approved folder by
     construction. resolve_safe_path() then double-checks the resolved
     path is still inside that folder as defense in depth (e.g. against
     a symlink), and raises FileOpsError instead of touching anything if
     it isn't.

NO DELETE: this module intentionally has no function that removes a
file or folder. `delete_file` is pre-classified CONFIRM_REQUIRED in
app/security/permissions.py and confirmation enforcement doesn't land
until Phase 12 -- so deletion stays unimplemented until that gate
exists, exactly like shutdown/restart/format are unimplemented today.
create_file()/create_folder()/move_file() all additionally refuse to
overwrite an existing destination, so nothing existing can be silently
clobbered either.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from app.core.config import settings
from app.core.logging_setup import get_logger

logger = get_logger("files.tools")


class FileOpsError(Exception):
    """A file management action failed or was refused (folder not
    approved, unsafe name, destination already exists, ...). Caught by
    app/ai/orchestrator.py's generic error handler exactly like
    app.browser.errors.BrowserError -- never a crash, never silent."""


# Read-back length cap for read_file(), matching app/browser/tools.py's
# DEFAULT_READ_PAGE_MAX_CHARS -- the voice pipeline's "always something
# safe/short to say" philosophy applies to file contents too.
DEFAULT_READ_FILE_MAX_CHARS = 1500

# How many entries list_folder() results are allowed to speak in full
# before the response summarizes the rest as a count instead of naming
# every one -- kept in the handler (app/ai/commands.py), not here; this
# module returns the raw, untruncated list.


def _fixed_approved_folders() -> dict[str, Path]:
    from app.core.config import PROJECT_ROOT
    from app.image.references import reference_root

    home = Path.home()
    folders = {
        "desktop": home / "Desktop",
        "documents": home / "Documents",
        "downloads": home / "Downloads",
        "project": PROJECT_ROOT,
        "cyber": PROJECT_ROOT,
    }
    try:
        ref_path = reference_root()
        if ref_path and Path(ref_path).exists():
            folders["cyber_singh"] = Path(ref_path)
            folders["cybersingh"] = Path(ref_path)
    except Exception:
        pass
    return folders


def _approved_folders() -> dict[str, Path]:
    """
    The full set of "location" keywords a voice command may use right
    now: the three fixed folders above, plus any EXTRA folders from
    FILE_APPROVED_FOLDERS in .env (comma-separated full paths), each
    addressed by its own final path component, lowercased -- e.g. a
    configured `C:\\Users\\hp\\Projects` is reached by saying
    "projects". A fixed key always wins over an extra folder that
    happens to share its name.
    """
    folders = dict(_fixed_approved_folders())
    raw = settings.file_approved_folders or ""
    for entry in raw.split(","):
        entry = entry.strip()
        if not entry:
            continue
        path = Path(entry)
        key = path.name.strip().lower()
        if key and key not in folders:
            folders[key] = path
    return folders


def _resolve_location(location: str) -> Path:
    key = (location or "").strip().lower()
    folders = _approved_folders()
    if not key or key not in folders:
        raise FileOpsError(
            f'"{location}" is not an approved folder. Approved folders: '
            f"{', '.join(sorted(folders))}. Add more via FILE_APPROVED_FOLDERS in .env."
        )
    return folders[key]


# A bare file/folder name: no path separator (forward or back), no drive
# letter or UNC prefix, no NUL/control characters, not "." or "..".
# Deliberately simple and restrictive -- this is what makes voice input
# unable to climb out of the approved folder BY CONSTRUCTION, before
# resolve_safe_path()'s own resolved-path check ever runs.
_UNSAFE_NAME_CHARS_RE = re.compile(r'[\\/:*?"<>|\r\n\x00-\x1f]')


def _safe_name(name: str) -> str:
    name = (name or "").strip()
    if not name or name in (".", ".."):
        raise FileOpsError("No valid file or folder name given.")
    if _UNSAFE_NAME_CHARS_RE.search(name):
        raise FileOpsError(
            f'"{name}" is not a valid file/folder name (no path separators allowed).'
        )
    return name


def resolve_safe_path(location: str, name: str) -> Path:
    """
    The one gate every operation in this module goes through. Resolves
    `location` to an approved folder and `name` to a bare filename
    inside it, then verifies (defense in depth, beyond _safe_name()'s
    character check) that the fully resolved path is still inside that
    folder before returning it -- raising FileOpsError instead of
    returning anything if either check fails.
    """
    base = _resolve_location(location)
    safe_name = _safe_name(name)
    candidate = (base / safe_name).resolve()
    try:
        candidate.relative_to(base.resolve())
    except (OSError, ValueError):
        raise FileOpsError(
            f'"{name}" resolves outside the approved folder "{location}".'
        ) from None
    return candidate


# --------------------------- action wrappers ---------------------------
# Plain, stateless functions -- no persistent manager object needed
# (file operations are one-shot, unlike the browser's persistent
# Playwright session). Each one is what app/ai/orchestrator.py's
# default_context() wires into CommandContext; tests inject fakes at
# that same seam instead of calling these directly for command-registry
# tests, and call these directly (against tmp_path) for the tools-layer
# tests -- see tests/test_phase7.py.

def create_folder(location: str, name: str) -> str:
    path = resolve_safe_path(location, name)
    if path.exists():
        raise FileOpsError(f'"{name}" already exists in {location}.')
    try:
        path.mkdir(parents=False)
    except OSError as exc:
        raise FileOpsError(f"Could not create folder '{name}': {exc}") from exc
    logger.info("Created folder: %s", path)
    return str(path)


def create_file(location: str, name: str, content: str = "") -> str:
    path = resolve_safe_path(location, name)
    if path.exists():
        raise FileOpsError(f'"{name}" already exists in {location}.')
    try:
        path.write_text(content or "", encoding="utf-8")
    except OSError as exc:
        raise FileOpsError(f"Could not create file '{name}': {exc}") from exc
    logger.info("Created file: %s", path)
    return str(path)


def list_folder(location: str) -> list[str]:
    base = _resolve_location(location)
    if not base.exists():
        raise FileOpsError(
            f'The "{location}" folder does not exist on this machine: {base}'
        )
    try:
        # Directories are marked with a trailing "/" so the spoken
        # response can tell them apart from files without a second round
        # trip -- see app/ai/commands.py::_handle_file_list.
        entries = sorted(
            p.name + ("/" if p.is_dir() else "") for p in base.iterdir()
        )
    except OSError as exc:
        raise FileOpsError(f"Could not list '{location}': {exc}") from exc
    return entries


def read_file(location: str, name: str, max_chars: int = DEFAULT_READ_FILE_MAX_CHARS) -> str:
    path = resolve_safe_path(location, name)
    if not path.exists() or not path.is_file():
        raise FileOpsError(f'"{name}" was not found in {location}.')
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise FileOpsError(f"Could not read '{name}': {exc}") from exc
    text = " ".join(text.split())
    if len(text) > max_chars:
        text = text[:max_chars].rsplit(" ", 1)[0] + "..."
    return text


def move_file(name: str, source_location: str, dest_location: str) -> str:
    src = resolve_safe_path(source_location, name)
    dst = resolve_safe_path(dest_location, name)
    if not src.exists():
        raise FileOpsError(f'"{name}" was not found in {source_location}.')
    if dst.exists():
        raise FileOpsError(f'"{name}" already exists in {dest_location}.')
    try:
        shutil.move(str(src), str(dst))
    except OSError as exc:
        raise FileOpsError(f"Could not move '{name}': {exc}") from exc
    logger.info("Moved %s -> %s", src, dst)
    return str(dst)


def open_approved_file(location: str, name: str) -> Path:
    """
    Opens an approved file within an approved location via the OS's registered handler.
    Guarantees:
    - Path traversal is blocked by resolve_safe_path
    - Location must be an approved folder
    - File must exist and be a regular file
    """
    path = resolve_safe_path(location, name)
    if not path.exists():
        raise FileOpsError(f'File "{name}" does not exist in {location}.')
    if not path.is_file():
        raise FileOpsError(f'"{name}" in {location} is not a regular file.')

    import sys
    try:
        if sys.platform.startswith("win"):
            import os
            os.startfile(str(path))
        elif sys.platform == "darwin":
            import subprocess
            subprocess.Popen(["open", str(path)], shell=False)
        else:
            import subprocess
            subprocess.Popen(["xdg-open", str(path)], shell=False)
    except Exception as exc:
        raise FileOpsError(f'Could not open file "{name}": {exc}') from exc

    return path

