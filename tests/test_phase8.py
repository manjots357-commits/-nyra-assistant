"""
Phase 8 tests: coding-assistant tools (app/automation/tools.py), the new
automation_* CommandContext fields/commands in app/ai/commands.py, and
security regression tests proving voice input can never touch a project
outside PROJECTS_ROOT, run an arbitrary shell command, or reach
git add/commit/push.

Uses the exact same fake/injection pattern as tests/test_phase6.py and
tests/test_phase7.py for command-registry tests. app/automation/tools.py
is exercised for real against actual git and actual pytest (both
confirmed installed on this machine) with settings.projects_root
monkeypatched to a tmp_path sandbox, so nothing on the machine running
these tests is touched outside that sandbox. Tests needing git or
Python skip gracefully (rather than failing) if either isn't found on
PATH, so this suite stays green on a machine missing one of them.

Run with:
    pytest -q
"""
from __future__ import annotations

import dataclasses
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.ai.commands import COMMAND_REGISTRY, CommandContext, normalize  # noqa: E402
from app.ai.orchestrator import execute_command, find_command  # noqa: E402
from app.core.config import Settings, settings  # noqa: E402
import app.automation.tools as tools_mod  # noqa: E402
from app.automation.tools import (  # noqa: E402
    AutomationError,
    git_pull,
    git_status,
    open_project_in_vscode,
    resolve_project_path,
    run_build,
    run_tests,
)
from app.security.permissions import DEFAULT_TOOL_LEVELS, PermissionLevel  # noqa: E402


GIT_AVAILABLE = shutil.which("git") is not None
requires_git = pytest.mark.skipif(not GIT_AVAILABLE, reason="git not found on PATH")


def _git(*args, cwd):
    result = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True)
    assert result.returncode == 0, (args, result.stdout, result.stderr)
    return result


# --------------------------- fakes (mirrors test_phase4/5/6/7.py) ---------------------------

class FakeContext:
    """Extends the established fake pattern with the new Phase 8
    automation_* callables -- no real subprocess/git/VS Code involved."""

    def __init__(self):
        self.opened_apps = []
        self.opened_urls = []
        self.opened_folders = []
        self.created_folders = []
        self.created_files = []
        self.listed = []
        self.read_calls = []
        self.moved = []
        self.opened_projects = []
        self.status_calls = []
        self.pulled = []
        self.tested = []
        self.built = []
        self._status_result = "clean"
        self._pull_result = "Already up to date."

    def open_application(self, name):
        self.opened_apps.append(name)

    def open_url(self, url):
        self.opened_urls.append(url)

    def open_folder(self, path):
        self.opened_folders.append(path)

    def downloads_path(self):
        return "/fake/Downloads"

    def get_system_status(self):
        return {"cpu_percent": 1.0, "ram_percent": 1.0, "disk_percent": 1.0}

    def now(self):
        import datetime as _dt
        return _dt.datetime(2026, 1, 1, 9, 30)

    def browser_open(self):
        pass

    def browser_close(self):
        pass

    def browser_navigate(self, target):
        return f"https://{target}"

    def browser_search(self, query):
        return f"https://search/{query}"

    def browser_read_page(self):
        return ""

    def browser_scroll(self, direction):
        pass

    def browser_get_info(self):
        return {}

    def file_create_folder(self, location, name):
        self.created_folders.append((location, name))
        return f"/{location}/{name}"

    def file_create(self, location, name):
        self.created_files.append((location, name))
        return f"/{location}/{name}"

    def file_list(self, location):
        self.listed.append(location)
        return []

    def file_read(self, location, name):
        self.read_calls.append((location, name))
        return "body"

    def file_move(self, name, source, dest):
        self.moved.append((name, source, dest))
        return f"/{dest}/{name}"

    # Phase 8
    def automation_open_vscode(self, project):
        self.opened_projects.append(project)
        return f"/projects/{project}"

    def automation_git_status(self, project):
        self.status_calls.append(project)
        return self._status_result

    def automation_git_pull(self, project):
        self.pulled.append(project)
        return self._pull_result

    def automation_run_tests(self, project):
        self.tested.append(project)
        return "1 passed"

    def automation_run_build(self, project):
        self.built.append(project)
        return "build ok"


def _run(transcript: str, ctx: FakeContext | None = None):
    ctx = ctx or FakeContext()
    result = execute_command(transcript, context=ctx)
    return result, ctx


# =====================================================================
# CommandContext shape
# =====================================================================

def test_command_context_gained_exactly_the_phase8_automation_fields():
    field_names = {f.name for f in dataclasses.fields(CommandContext)}
    phase8_fields = {
        "automation_open_vscode", "automation_git_status", "automation_git_pull",
        "automation_run_tests", "automation_run_build",
    }
    assert phase8_fields <= field_names


def test_command_context_has_no_git_write_fields():
    field_names = {f.name for f in dataclasses.fields(CommandContext)}
    for forbidden in ("git_add", "git_commit", "git_push", "automation_git_add",
                       "automation_git_commit", "automation_git_push"):
        assert forbidden not in field_names


# =====================================================================
# app/automation/tools.py -- project-name allowlist (pure, no subprocess)
# =====================================================================

@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """Points settings.projects_root at a tmp_path sandbox instead of
    the real PROJECTS_ROOT, so tests never touch anything on the
    machine actually running them."""
    fake_settings = dataclasses.replace(settings, projects_root=str(tmp_path))
    monkeypatch.setattr(tools_mod, "settings", fake_settings)
    return tmp_path


def test_resolve_project_path_accepts_an_existing_project_folder(sandbox):
    project = sandbox / "myproj"
    project.mkdir()
    assert resolve_project_path("myproj") == project.resolve()


def test_resolve_project_path_rejects_a_missing_project(sandbox):
    with pytest.raises(AutomationError, match="was not found"):
        resolve_project_path("does-not-exist")


@pytest.mark.parametrize(
    "unsafe_name",
    [
        "../evil",
        "..\\evil",
        "..",
        ".",
        "sub/evil",
        "sub\\evil",
        "C:\\Windows",
        "",
        "   ",
        "a\x00b",
    ],
)
def test_resolve_project_path_rejects_traversal_and_unsafe_names(sandbox, unsafe_name):
    with pytest.raises(AutomationError):
        resolve_project_path(unsafe_name)


def test_resolve_project_path_rejects_an_absolute_path_as_the_name(sandbox):
    with pytest.raises(AutomationError):
        resolve_project_path(str(sandbox / "myproj"))


def test_settings_parses_automation_command_timeout_env_var(monkeypatch):
    monkeypatch.setenv("AUTOMATION_COMMAND_TIMEOUT_SECONDS", "45")
    assert Settings().automation_command_timeout_seconds == 45.0
    monkeypatch.delenv("AUTOMATION_COMMAND_TIMEOUT_SECONDS", raising=False)


def test_settings_automation_command_timeout_defaults_to_120(monkeypatch):
    monkeypatch.delenv("AUTOMATION_COMMAND_TIMEOUT_SECONDS", raising=False)
    assert Settings().automation_command_timeout_seconds == 120.0


# =====================================================================
# app/automation/tools.py -- _run()/_detect_script() mechanics (faked
# subprocess, matching tests/test_phase5.py's convention)
# =====================================================================

def test_run_wraps_a_timeout_as_automation_error(sandbox, monkeypatch):
    def fake_run(*a, **k):
        raise subprocess.TimeoutExpired(cmd=a[0], timeout=k.get("timeout"))
    monkeypatch.setattr(tools_mod.subprocess, "run", fake_run)
    with pytest.raises(AutomationError, match="timed out"):
        tools_mod._run(["git", "status"], sandbox, "git status")


def test_run_wraps_a_missing_executable_as_automation_error(sandbox, monkeypatch):
    def fake_run(*a, **k):
        raise FileNotFoundError("no such file")
    monkeypatch.setattr(tools_mod.subprocess, "run", fake_run)
    with pytest.raises(AutomationError, match="Could not run"):
        tools_mod._run(["gitxyz", "status"], sandbox, "git status")


def test_run_uses_shell_false_and_a_fixed_argv(sandbox, monkeypatch):
    captured = {}
    def fake_run(argv, **kwargs):
        captured["argv"] = argv
        captured["shell"] = kwargs.get("shell")
        captured["timeout"] = kwargs.get("timeout")
        return subprocess.CompletedProcess(argv, 0, stdout="ok", stderr="")
    monkeypatch.setattr(tools_mod.subprocess, "run", fake_run)
    tools_mod._run(["git", "status"], sandbox, "git status")
    assert captured["argv"] == ["git", "status"]
    assert captured["shell"] is False
    assert captured["timeout"] == settings.automation_command_timeout_seconds


def test_detect_script_finds_an_npm_script(tmp_path):
    (tmp_path / "package.json").write_text(
        json.dumps({"scripts": {"build": "webpack", "test": "jest"}}), encoding="utf-8"
    )
    assert tools_mod._detect_script(tmp_path, "build") == ["npm", "run", "build"]
    assert tools_mod._detect_script(tmp_path, "test") == ["npm", "run", "test"]


def test_detect_script_returns_none_when_the_key_is_absent(tmp_path):
    (tmp_path / "package.json").write_text(
        json.dumps({"scripts": {"start": "node index.js"}}), encoding="utf-8"
    )
    assert tools_mod._detect_script(tmp_path, "build") is None


def test_detect_script_never_invents_a_build_command_for_python_projects(tmp_path):
    (tmp_path / "tests").mkdir()
    # A recognizable Python test layout implies a test runner, but NOT a
    # build command -- there is no universal Python "build" convention
    # this module is willing to guess at.
    assert tools_mod._detect_script(tmp_path, "build") is None


def test_detect_script_recognizes_a_python_test_layout(tmp_path):
    (tmp_path / "tests").mkdir()
    assert tools_mod._detect_script(tmp_path, "test") == ["python", "-m", "pytest", "-q"]


def test_detect_script_recognizes_pytest_ini(tmp_path):
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    assert tools_mod._detect_script(tmp_path, "test") == ["python", "-m", "pytest", "-q"]


def test_detect_script_handles_a_malformed_package_json_without_crashing(tmp_path):
    (tmp_path / "package.json").write_text("{not valid json", encoding="utf-8")
    assert tools_mod._detect_script(tmp_path, "build") is None


def test_run_build_raises_when_nothing_is_declared(sandbox):
    project = sandbox / "noproj"
    project.mkdir()
    with pytest.raises(AutomationError, match='no "build" script'):
        run_build("noproj")


def test_run_tests_raises_when_no_test_setup_is_recognized(sandbox):
    project = sandbox / "noproj"
    project.mkdir()
    with pytest.raises(AutomationError, match="no recognized test setup"):
        run_tests("noproj")


def test_run_build_raises_on_a_nonzero_exit_code(sandbox, monkeypatch):
    project = sandbox / "npmproj"
    project.mkdir()
    (project / "package.json").write_text(
        json.dumps({"scripts": {"build": "webpack"}}), encoding="utf-8"
    )
    def fake_run(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr="build broke")
    monkeypatch.setattr(tools_mod.subprocess, "run", fake_run)
    with pytest.raises(AutomationError, match="Build failed"):
        run_build("npmproj")


# =====================================================================
# app/automation/tools.py -- open_project_in_vscode (Popen faked)
# =====================================================================

def test_open_project_in_vscode_uses_a_fixed_argv_shell_false(sandbox, monkeypatch):
    project = sandbox / "myproj"
    project.mkdir()
    captured = {}
    def fake_popen(argv, **kwargs):
        captured["argv"] = argv
        captured["shell"] = kwargs.get("shell")
        class _P:
            pass
        return _P()
    monkeypatch.setattr(tools_mod.subprocess, "Popen", fake_popen)
    result = open_project_in_vscode("myproj")
    assert captured["argv"] == [settings.vscode_path or "code", str(project.resolve())]
    assert captured["shell"] is False
    assert result == str(project.resolve())


def test_open_project_in_vscode_wraps_a_launch_failure(sandbox, monkeypatch):
    project = sandbox / "myproj"
    project.mkdir()
    def fake_popen(argv, **kwargs):
        raise OSError("not found")
    monkeypatch.setattr(tools_mod.subprocess, "Popen", fake_popen)
    with pytest.raises(AutomationError, match="Could not launch VS Code"):
        open_project_in_vscode("myproj")


def test_open_project_in_vscode_rejects_a_project_outside_projects_root(sandbox):
    with pytest.raises(AutomationError):
        open_project_in_vscode("../elsewhere")


# =====================================================================
# app/automation/tools.py -- REAL git, in a tmp_path sandbox
# =====================================================================

@requires_git
def test_git_status_reports_a_clean_tree(sandbox):
    project = sandbox / "myproj"
    project.mkdir()
    _git("init", cwd=project)
    _git("config", "user.email", "t@t.com", cwd=project)
    _git("config", "user.name", "t", cwd=project)
    (project / "a.txt").write_text("hello", encoding="utf-8")
    _git("add", ".", cwd=project)
    _git("commit", "-m", "init", cwd=project)

    status = git_status("myproj")
    assert "clean" in status.lower() or "nothing to commit" in status.lower()


@requires_git
def test_git_status_rejects_a_non_git_folder(sandbox):
    project = sandbox / "notgit"
    project.mkdir()
    with pytest.raises(AutomationError, match="is not a git repository"):
        git_status("notgit")


@requires_git
def test_git_pull_fast_forwards_from_a_real_origin(sandbox):
    origin = sandbox / "origin_repo"
    origin.mkdir()
    _git("init", cwd=origin)
    _git("config", "user.email", "t@t.com", cwd=origin)
    _git("config", "user.name", "t", cwd=origin)
    (origin / "a.txt").write_text("hello", encoding="utf-8")
    _git("add", ".", cwd=origin)
    _git("commit", "-m", "init", cwd=origin)

    clone = sandbox / "myproj"
    subprocess.run(["git", "clone", str(origin), str(clone)], check=True, capture_output=True)

    assert git_pull("myproj")  # already up to date, still succeeds

    (origin / "b.txt").write_text("more", encoding="utf-8")
    _git("add", ".", cwd=origin)
    _git("commit", "-m", "second", cwd=origin)

    git_pull("myproj")
    assert (clone / "b.txt").exists()


@requires_git
def test_git_pull_refuses_on_a_dirty_working_tree(sandbox):
    origin = sandbox / "origin_repo"
    origin.mkdir()
    _git("init", cwd=origin)
    _git("config", "user.email", "t@t.com", cwd=origin)
    _git("config", "user.name", "t", cwd=origin)
    (origin / "a.txt").write_text("hello", encoding="utf-8")
    _git("add", ".", cwd=origin)
    _git("commit", "-m", "init", cwd=origin)

    clone = sandbox / "myproj"
    subprocess.run(["git", "clone", str(origin), str(clone)], check=True, capture_output=True)

    (clone / "a.txt").write_text("locally modified, not committed", encoding="utf-8")

    with pytest.raises(AutomationError, match="uncommitted changes"):
        git_pull("myproj")
    # The dirty file must survive the refusal untouched by any merge.
    assert (clone / "a.txt").read_text(encoding="utf-8") == "locally modified, not committed"


@requires_git
def test_git_pull_rejects_a_non_git_folder(sandbox):
    project = sandbox / "notgit"
    project.mkdir()
    with pytest.raises(AutomationError, match="is not a git repository"):
        git_pull("notgit")


# =====================================================================
# app/automation/tools.py -- REAL pytest run, in a tmp_path sandbox
# =====================================================================

def test_run_tests_executes_a_real_passing_pytest_suite(sandbox, monkeypatch):
    project = sandbox / "pyproj"
    (project / "tests").mkdir(parents=True)
    (project / "tests" / "test_dummy.py").write_text(
        "def test_ok():\n    assert 1 == 1\n", encoding="utf-8"
    )
    # Use this venv's own python explicitly for the real subprocess call
    # (bare "python" on PATH may not be the interpreter with pytest
    # installed -- see the module docstring's note on that limitation),
    # by monkeypatching just the argv-detection step.
    monkeypatch.setattr(
        tools_mod, "_detect_script", lambda path, key: [sys.executable, "-m", "pytest", "-q"]
    )
    output = run_tests("pyproj")
    assert "1 passed" in output


def test_run_tests_raises_on_a_real_failing_pytest_suite(sandbox, monkeypatch):
    project = sandbox / "pyproj"
    (project / "tests").mkdir(parents=True)
    (project / "tests" / "test_dummy.py").write_text(
        "def test_bad():\n    assert 1 == 2\n", encoding="utf-8"
    )
    monkeypatch.setattr(
        tools_mod, "_detect_script", lambda path, key: [sys.executable, "-m", "pytest", "-q"]
    )
    with pytest.raises(AutomationError, match="Tests failed"):
        run_tests("pyproj")


# =====================================================================
# NO git add/commit/push anywhere
# =====================================================================

def test_no_write_to_history_function_exists_in_automation_tools():
    public_names = [n for n in dir(tools_mod) if not n.startswith("_")]
    for forbidden in ("commit", "push", "add"):
        assert not any(
            forbidden in n.lower() and "automation" not in n.lower()
            for n in public_names
            if n not in ("AutomationError",)
        )


def test_git_write_permissions_are_unchanged_and_still_blocked():
    assert DEFAULT_TOOL_LEVELS["git_add"] == PermissionLevel.CONFIRM_REQUIRED
    assert DEFAULT_TOOL_LEVELS["git_commit"] == PermissionLevel.CONFIRM_REQUIRED
    assert DEFAULT_TOOL_LEVELS["git_push"] == PermissionLevel.CONFIRM_REQUIRED


def test_no_command_in_the_registry_is_named_after_a_git_write_action():
    names = {c.name for c in COMMAND_REGISTRY}
    assert "git_add" not in names
    assert "git_commit" not in names
    assert "git_push" not in names


@pytest.mark.parametrize(
    "transcript",
    [
        "git add myproj",
        "git commit for myproj",
        "git commit myproj",
        "git push for myproj",
        "git push myproj",
        "commit my changes in myproj",
        "push myproj to github",
        "stage my changes in myproj",
    ],
)
def test_no_spoken_phrase_can_trigger_a_git_write_action(transcript):
    command, match = find_command(transcript)
    assert command is None


# =====================================================================
# COMMAND_REGISTRY -- pattern matching (no filesystem, no subprocess)
# =====================================================================

@pytest.mark.parametrize(
    "transcript,expected_name,expected_groups",
    [
        (
            "open project cyber-laptop-agent in vs code",
            "automation_open_vscode",
            {"project": "cyber-laptop-agent"},
        ),
        (
            "open project my-app in visual studio code",
            "automation_open_vscode",
            {"project": "my-app"},
        ),
        (
            "git status for cyber-laptop-agent",
            "automation_git_status",
            {"project": "cyber-laptop-agent"},
        ),
        (
            "git pull for cyber-laptop-agent",
            "automation_git_pull",
            {"project": "cyber-laptop-agent"},
        ),
        (
            "run tests for cyber-laptop-agent",
            "automation_run_tests",
            {"project": "cyber-laptop-agent"},
        ),
        (
            "run the build for my-app",
            "automation_run_build",
            {"project": "my-app"},
        ),
    ],
)
def test_registry_matches_each_automation_command(transcript, expected_name, expected_groups):
    command, match = find_command(transcript)
    assert command is not None, f"nothing matched {transcript!r}"
    assert command.name == expected_name
    got = match.groupdict()
    for key, value in expected_groups.items():
        assert got.get(key) == value


def test_automation_commands_are_appended_after_every_earlier_command():
    names = [c.name for c in COMMAND_REGISTRY]
    automation_names = {
        "automation_open_vscode", "automation_git_status", "automation_git_pull",
        "automation_run_tests", "automation_run_build",
    }
    first_index = min(i for i, n in enumerate(names) if n in automation_names)
    earlier = set(names[:first_index])
    assert not (earlier & automation_names)
    assert "browser_get_info" in earlier
    assert "file_move" in earlier
    assert "open_chrome" in earlier


@pytest.mark.parametrize(
    "name,permission",
    [
        ("automation_open_vscode", PermissionLevel.SAFE),
        ("automation_git_status", PermissionLevel.SAFE),
        ("automation_git_pull", PermissionLevel.LOW_RISK),
        ("automation_run_tests", PermissionLevel.LOW_RISK),
        ("automation_run_build", PermissionLevel.LOW_RISK),
    ],
)
def test_each_automation_command_has_the_expected_permission_level(name, permission):
    command = next(c for c in COMMAND_REGISTRY if c.name == name)
    assert command.permission == permission
    assert DEFAULT_TOOL_LEVELS[name] == permission
    assert not command.permission.requires_confirmation


# --------------------- regression: Phase 1-7 phrasing unchanged ---------------------

@pytest.mark.parametrize(
    "transcript,expected_name",
    [
        ("open chrome", "open_chrome"),
        ("open vs code", "open_vscode"),
        ("open downloads", "open_downloads"),
        ("what's the time", "tell_time"),
        ("system status", "system_status"),
        ("battery status", "battery_status"),
        ("open the browser", "browser_open"),
        ("close the browser", "browser_close"),
        ("go to youtube", "browser_navigate"),
        ("search for cats", "browser_search"),
        ("read the page", "browser_read_page"),
        ("scroll down", "browser_scroll_down"),
        ("page info", "browser_get_info"),
        ("create a folder called notes in documents", "file_create_folder"),
        ("create a file called todo.txt in downloads", "file_create"),
        ("list files in downloads", "file_list"),
        ("read file todo.txt in downloads", "file_read"),
        ("move report.docx from downloads to documents", "file_move"),
    ],
)
def test_phase8_addition_does_not_change_any_earlier_command_match(transcript, expected_name):
    command, match = find_command(transcript)
    assert command is not None
    assert command.name == expected_name


# =====================================================================
# Handlers -- via execute_command()/FakeContext (no real subprocess)
# =====================================================================

def test_handler_open_vscode_calls_context_and_speaks_confirmation():
    result, ctx = _run("open project cyber-laptop-agent in vs code")
    assert result.ok
    assert ctx.opened_projects == ["cyber-laptop-agent"]
    assert result.response == 'Opening "cyber-laptop-agent" in VS Code.'


def test_handler_git_status_speaks_the_status_text():
    result, ctx = _run("git status for cyber-laptop-agent")
    assert result.ok
    assert ctx.status_calls == ["cyber-laptop-agent"]
    assert result.response == "clean"


def test_handler_git_pull_speaks_a_confirmation_with_detail():
    result, ctx = _run("git pull for cyber-laptop-agent")
    assert result.ok
    assert ctx.pulled == ["cyber-laptop-agent"]
    assert result.response == 'Pulled "cyber-laptop-agent": Already up to date.'


def test_handler_run_tests_speaks_a_short_confirmation():
    result, ctx = _run("run tests for cyber-laptop-agent")
    assert result.ok
    assert ctx.tested == ["cyber-laptop-agent"]
    assert result.response == 'Tests passed for "cyber-laptop-agent".'


def test_handler_run_build_speaks_a_short_confirmation():
    result, ctx = _run("run the build for my-app")
    assert result.ok
    assert ctx.built == ["my-app"]
    assert result.response == 'Build succeeded for "my-app".'


def test_a_refused_automation_operation_becomes_a_spoken_error_not_a_crash():
    class RefusingContext(FakeContext):
        def automation_git_pull(self, project):
            raise AutomationError(f'"{project}" has uncommitted changes.')

    result, _ = _run("git pull for cyber-laptop-agent", RefusingContext())
    assert not result.ok
    assert "uncommitted changes" in result.error


def test_end_to_end_with_the_real_default_context_and_a_real_tmp_git_repo(
    monkeypatch, tmp_path
):
    """One true end-to-end pass: real app/automation/tools.py functions,
    wired through the real default_context(), against a real git repo in
    a tmp_path sandbox instead of the real PROJECTS_ROOT."""
    if not GIT_AVAILABLE:
        pytest.skip("git not found on PATH")

    project = tmp_path / "myproj"
    project.mkdir()
    _git("init", cwd=project)
    _git("config", "user.email", "t@t.com", cwd=project)
    _git("config", "user.name", "t", cwd=project)
    (project / "a.txt").write_text("hello", encoding="utf-8")
    _git("add", ".", cwd=project)
    _git("commit", "-m", "init", cwd=project)

    fake_settings = dataclasses.replace(settings, projects_root=str(tmp_path))
    monkeypatch.setattr(tools_mod, "settings", fake_settings)

    result = execute_command("git status for myproj")
    assert result.ok, result.error
    assert "clean" in result.response.lower() or "nothing to commit" in result.response.lower()

    # "open project ... in VS Code" through the same real stack -- but
    # the actual process spawn is faked, so this test never pops a real
    # visible VS Code window during `pytest -q`.
    captured = {}
    monkeypatch.setattr(
        tools_mod.subprocess, "Popen",
        lambda argv, **kwargs: captured.setdefault("argv", argv),
    )
    result = execute_command("open project myproj in vs code")
    assert result.ok, result.error
    assert captured["argv"] == [settings.vscode_path or "code", str(project.resolve())]
