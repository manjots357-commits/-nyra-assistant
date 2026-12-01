"""
Phase 8 coding-assistant tools -- allowlisted VS Code/git/build actions
confined to a single approved root (PROJECTS_ROOT), fixed argv only.

Split the same way app/files/tools.py and app/browser/tools.py are: a
small POLICY layer (resolve_project_path()) decides which folder on
disk a spoken project name is even allowed to touch, and plain
MECHANISM functions do exactly one narrowly-scoped subprocess call each
-- git/code/npm/python, always subprocess.run(argv, shell=False, ...),
never a shell string built from voice input.

Voice input can only ever select a bare "project name" -- the name of a
folder directly under settings.projects_root -- resolved through
resolve_project_path() before any subprocess call is made. A name
containing a path separator, a drive prefix, or ".." is rejected
outright (see _safe_project_name()), and the fully resolved path is
double-checked to still be inside PROJECTS_ROOT as defense in depth,
exactly like app/files/tools.py::resolve_safe_path().

NO WRITE-TO-HISTORY / NO PUBLISH: this module has no function that
stages, commits, or pushes anything. `git_add`/`git_commit`/`git_push`
are pre-classified CONFIRM_REQUIRED in app/security/permissions.py and
confirmation enforcement doesn't land until Phase 12 -- so, exactly like
Phase 7's delete_file, they stay unimplemented and unreachable by voice
until that gate exists.

git_pull() refuses on a dirty working tree instead of risking a merge
clobbering uncommitted local changes -- checked via `git status
--porcelain` before `git pull` is ever run.

run_tests()/run_build() only ever run a script the project's OWN
manifest already declares (package.json's "scripts"."test"/"build", or
a recognizable Python test layout for "test") -- never an arbitrary
spoken command string. This is the same trust boundary as a human
running `npm run build` themselves in that folder; voice can select
WHICH already-declared script runs, never supply new command text.

Every subprocess call is bounded by
settings.automation_command_timeout_seconds so a hung git pull, test
run, or build can never wedge the voice pipeline indefinitely.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from app.core.config import settings
from app.core.logging_setup import get_logger

logger = get_logger("automation.tools")


class AutomationError(Exception):
    """A coding-assistant action failed or was refused (project not
    found/approved, unsafe name, dirty working tree, no recognized
    test/build script, command timed out, ...). Caught by
    app/ai/orchestrator.py's generic error handler exactly like
    app.files.tools.FileOpsError -- never a crash, never silent."""


# Output length cap for spoken command output, matching
# app/browser/tools.py's DEFAULT_READ_PAGE_MAX_CHARS /
# app/files/tools.py's DEFAULT_READ_FILE_MAX_CHARS.
DEFAULT_OUTPUT_MAX_CHARS = 1500


# A bare project folder name: no path separator (forward or back), no
# drive letter or UNC prefix, no NUL/control characters, not "." or
# "..". Same restrictiveness as app/files/tools.py::_safe_name() -- this
# is what makes voice input unable to climb out of PROJECTS_ROOT by
# construction, before resolve_project_path()'s own resolved-path check
# ever runs.
_UNSAFE_NAME_CHARS_RE = re.compile(r'[\\/:*?"<>|\r\n\x00-\x1f]')


def _safe_project_name(name: str) -> str:
    name = (name or "").strip()
    if not name or name in (".", ".."):
        raise AutomationError("No valid project name given.")
    if _UNSAFE_NAME_CHARS_RE.search(name):
        raise AutomationError(
            f'"{name}" is not a valid project name (no path separators allowed).'
        )
    return name


def resolve_project_path(name: str) -> Path:
    """
    The one gate every action in this module goes through. Resolves
    `name` to a folder directly under settings.projects_root, verifying
    (defense in depth, beyond _safe_project_name()'s character check)
    that the fully resolved path is still inside PROJECTS_ROOT, that it
    exists, and that it's actually a directory -- raising
    AutomationError instead of returning anything if any check fails.
    """
    safe_name = _safe_project_name(name)
    root = Path(settings.projects_root or ".").resolve()
    candidate = (root / safe_name).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        raise AutomationError(
            f'"{name}" resolves outside the approved projects folder.'
        ) from None
    if not candidate.exists() or not candidate.is_dir():
        raise AutomationError(f'Project "{name}" was not found under {root}.')
    return candidate


def _timeout() -> float:
    return getattr(settings, "automation_command_timeout_seconds", 120.0)


def _run(argv: list[str], cwd: Path, action: str) -> subprocess.CompletedProcess:
    """
    The one place every blocking subprocess call in this module goes
    through -- fixed argv, shell=False, bounded timeout, output
    captured as text. Never raises on a non-zero exit code (callers
    decide what that means); only raises AutomationError on a timeout
    or if the executable itself can't be found/started.
    """
    logger.info("Running %r in %s", argv, cwd)
    try:
        return subprocess.run(
            argv,
            cwd=str(cwd),
            shell=False,
            capture_output=True,
            text=True,
            timeout=_timeout(),
        )
    except subprocess.TimeoutExpired as exc:
        raise AutomationError(f"{action} timed out after {_timeout():.0f}s.") from exc
    except OSError as exc:
        raise AutomationError(f"Could not run {action}: {exc}") from exc


def _truncate(text: str, max_chars: int = DEFAULT_OUTPUT_MAX_CHARS) -> str:
    text = " ".join((text or "").split())
    if len(text) > max_chars:
        text = text[:max_chars].rsplit(" ", 1)[0] + "..."
    return text


def _require_git_repo(path: Path) -> None:
    # A regular repo has .git/ as a directory; a submodule/worktree has
    # it as a file pointing elsewhere -- .exists() covers both.
    if not (path / ".git").exists():
        raise AutomationError(f'"{path.name}" is not a git repository.')


def _is_working_tree_clean(path: Path) -> bool:
    result = _run(["git", "-C", str(path), "status", "--porcelain"], path, "git status")
    if result.returncode != 0:
        raise AutomationError(f"git status failed: {_truncate(result.stderr)}")
    return not result.stdout.strip()


def _detect_script(path: Path, key: str) -> list[str] | None:
    """
    Returns the fixed argv to run for `key` ("test"/"build") if the
    project's own manifest already declares it, else None. Never
    invents a command -- only recognizes what the project itself
    declares (an npm "scripts" entry, or -- for "test" only -- a
    standard, widely-recognized Python test layout, the same
    convention this very project's own test suite uses).
    """
    package_json = path / "package.json"
    if package_json.is_file():
        try:
            data = json.loads(package_json.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        scripts = data.get("scripts") if isinstance(data, dict) else None
        if isinstance(scripts, dict) and isinstance(scripts.get(key), str) and scripts.get(key):
            return ["npm", "run", key]
    if key == "test":
        if (
            (path / "tests").is_dir()
            or (path / "pytest.ini").is_file()
            or (path / "pyproject.toml").is_file()
        ):
            return ["python", "-m", "pytest", "-q"]
    return None


# --------------------------- action wrappers ---------------------------
# Thin wrappers -- what app/ai/orchestrator.py's default_context() wires
# into CommandContext; tests inject fakes at that same seam instead of
# calling these directly for command-registry tests, and call these
# directly (against a real tmp_path project) for the tools-layer tests
# -- see tests/test_phase8.py.

def open_project_in_vscode(name: str) -> str:
    path = resolve_project_path(name)
    argv = [settings.vscode_path or "code", str(path)]
    logger.info("Opening project in VS Code: %r", argv)
    try:
        subprocess.Popen(argv, shell=False)
    except OSError as exc:
        from app.windows.launcher import _resolve_vscode_executable

        resolved = _resolve_vscode_executable()
        if resolved and resolved != argv[0]:
            try:
                subprocess.Popen([resolved, str(path)], shell=False)
                return str(path)
            except OSError as exc2:
                raise AutomationError(f"Could not launch VS Code: {exc2}") from exc2
        raise AutomationError(f"Could not launch VS Code: {exc}") from exc
    return str(path)


def git_status(name: str) -> str:
    path = resolve_project_path(name)
    _require_git_repo(path)
    result = _run(["git", "-C", str(path), "status"], path, "git status")
    if result.returncode != 0:
        raise AutomationError(f"git status failed: {_truncate(result.stderr)}")
    return _truncate(result.stdout) or "Nothing to report."


def git_pull(name: str) -> str:
    path = resolve_project_path(name)
    _require_git_repo(path)
    if not _is_working_tree_clean(path):
        raise AutomationError(
            f'"{name}" has uncommitted changes -- refusing to pull to avoid '
            "risking a merge conflict. Commit or stash your changes first."
        )
    result = _run(["git", "-C", str(path), "pull"], path, "git pull")
    if result.returncode != 0:
        raise AutomationError(f"git pull failed: {_truncate(result.stderr)}")
    return _truncate(result.stdout) or "Already up to date."


def run_tests(name: str) -> str:
    path = resolve_project_path(name)
    argv = _detect_script(path, "test")
    if argv is None:
        raise AutomationError(
            f'"{name}" has no recognized test setup (no "test" script in '
            "package.json, no tests/ folder, no pytest config)."
        )
    result = _run(argv, path, "the test run")
    output = _truncate((result.stdout or "") + "\n" + (result.stderr or ""))
    if result.returncode != 0:
        raise AutomationError(f"Tests failed: {output}")
    return output or "Tests completed."


def run_build(name: str) -> str:
    path = resolve_project_path(name)
    argv = _detect_script(path, "build")
    if argv is None:
        raise AutomationError(f'"{name}" has no "build" script declared in package.json.')
    result = _run(argv, path, "the build")
    output = _truncate((result.stdout or "") + "\n" + (result.stderr or ""))
    if result.returncode != 0:
        raise AutomationError(f"Build failed: {output}")
    return output or "Build completed."
