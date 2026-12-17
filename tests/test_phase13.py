"""
Phase 13 tests: startup preflight checks (app/core/startup.py), the
`python main.py --check`/`--version` flags, and packaging/version
consistency (app/core/version.py).

Most checks in run_preflight_checks() are exercised for REAL against
this actual machine (the same real-environment philosophy used
throughout this project's test suite -- e.g. Phase 9's real DaVinci
Resolve check, Phase 8's real git repo tests) -- there is deliberately
no mocking of "is edge_tts importable" etc., since the whole point of
this module is to report the TRUE state of the real environment.
CRITICAL-failure paths are exercised with a synthetic, monkeypatched
failure, since this machine's real environment is healthy and a test
suite should not have to break it to prove the failure path works.

Run with:
    pytest -q
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable


# =====================================================================
# app/core/version.py
# =====================================================================

def test_version_is_a_dotted_string():
    from app.core.version import __version__

    parts = __version__.split(".")
    assert len(parts) == 3
    assert all(p.isdigit() for p in parts)


def test_dashboard_app_reports_the_same_version():
    """Regression guard: app/dashboard/server.py must not carry its own
    separately-hardcoded version string that can drift from
    app/core/version.py."""
    from app.core.version import __version__
    from app.dashboard.server import app as fastapi_app

    assert fastapi_app.version == __version__


# =====================================================================
# app/core/startup.py -- real checks against this real environment
# =====================================================================

def test_run_preflight_checks_never_raises():
    from app.core.startup import run_preflight_checks

    report = run_preflight_checks()  # must not raise
    assert report.checks, "expected at least one check to run"


def test_python_version_check_passes_on_this_interpreter():
    from app.core.startup import run_preflight_checks

    report = run_preflight_checks()
    py_check = next(c for c in report.checks if c.name == "Python version")
    assert py_check.status == "OK"
    assert py_check.critical is True


def test_dashboard_importability_check_passes_for_real():
    from app.core.startup import run_preflight_checks

    report = run_preflight_checks()
    dash_check = next(c for c in report.checks if c.name == "Dashboard app")
    assert dash_check.status == "OK"
    assert dash_check.critical is True


def test_database_check_passes_against_a_real_tmp_database(tmp_path, monkeypatch):
    import app.core.database as database_mod

    monkeypatch.setattr(database_mod, "DB_PATH", tmp_path / "test_cyber_ai.db")
    from app.core.startup import run_preflight_checks

    report = run_preflight_checks()
    db_check = next(c for c in report.checks if c.name == "Database")
    assert db_check.status == "OK"


def test_directory_checks_pass_for_a_real_writable_tmp_dir(tmp_path):
    from app.core.startup import StartupReport, _check_directory_writable

    report = StartupReport()
    _check_directory_writable(report, "Test dir", tmp_path / "sub")
    assert report.checks[0].status == "OK"
    assert (tmp_path / "sub").is_dir()


def test_directory_check_fails_clearly_for_an_unwritable_path(tmp_path):
    from app.core.startup import StartupReport, _check_directory_writable

    # A file (not a directory) at the target path -- mkdir(exist_ok=True)
    # will fail against it, giving a real, non-contrived FAIL case.
    blocker = tmp_path / "blocked"
    blocker.write_text("x", encoding="utf-8")

    report = StartupReport()
    _check_directory_writable(report, "Test dir", blocker / "sub")
    assert report.checks[0].status == "FAIL"
    assert not report.checks[0].critical  # directory issues are WARN-severity, not CRITICAL


def test_env_file_check_reports_present_when_configured(monkeypatch):
    from app.core.startup import StartupReport, _check_env_file
    import app.core.startup as startup_mod

    class FakeSettings:
        def is_configured(self):
            return True

    monkeypatch.setattr(startup_mod, "settings", FakeSettings())
    report = StartupReport()
    _check_env_file(report)
    assert report.checks[0].status == "OK"


def test_env_file_check_warns_not_fails_when_missing(monkeypatch):
    from app.core.startup import StartupReport, _check_env_file
    import app.core.startup as startup_mod

    class FakeSettings:
        def is_configured(self):
            return False

    monkeypatch.setattr(startup_mod, "settings", FakeSettings())
    report = StartupReport()
    _check_env_file(report)
    assert report.checks[0].status == "WARN"
    assert not report.checks[0].critical


@pytest.mark.parametrize(
    "check_name",
    [
        "Neural TTS (edge-tts)",
        "Neural TTS audio playback",
        "Browser automation (Playwright)",
        "Desktop notifications (pywin32)",
    ],
)
def test_optional_capability_checks_report_ok_on_this_real_machine(check_name):
    """This machine has every optional dependency installed (verified
    directly, live, earlier in this project) -- confirms the checks
    correctly report that, not just that they run without error."""
    import sys

    if check_name == "Desktop notifications (pywin32)" and sys.platform != "win32":
        pytest.skip("pywin32 exists only on Windows")
    from app.core.startup import run_preflight_checks

    report = run_preflight_checks()
    check = next(c for c in report.checks if c.name == check_name)
    assert check.status == "OK"
    assert not check.critical


def test_davinci_check_reports_a_result_without_raising():
    """Real, unmocked check -- may be OK or WARN depending on whether
    'External scripting using' happens to be enabled in Resolve's own
    Preferences right now; either is a valid, non-crashing outcome."""
    from app.core.startup import run_preflight_checks

    report = run_preflight_checks()
    davinci_check = next(c for c in report.checks if c.name == "DaVinci Resolve")
    assert davinci_check.status in ("OK", "WARN")
    assert not davinci_check.critical


# =====================================================================
# app/core/startup.py -- synthetic CRITICAL failure paths
# =====================================================================

def test_optional_module_missing_is_warn_not_fail(monkeypatch):
    import app.core.startup as startup_mod
    from app.core.startup import StartupReport

    def fake_import(name):
        raise ImportError(f"No module named {name!r}")

    monkeypatch.setattr(startup_mod.importlib, "import_module", fake_import)
    report = StartupReport()
    startup_mod._check_neural_tts(report)
    assert all(c.status == "WARN" for c in report.checks)
    assert all(not c.critical for c in report.checks)
    assert report.ok  # WARN alone must never flip the report to not-ok


def test_dashboard_import_failure_is_critical_and_flips_report_not_ok(monkeypatch):
    import app.core.startup as startup_mod
    from app.core.startup import StartupReport

    def fake_import(name):
        if name == "app.dashboard.server":
            raise ImportError("No module named 'fastapi'")
        raise ImportError(name)

    monkeypatch.setattr(startup_mod.importlib, "import_module", fake_import)
    report = StartupReport()
    startup_mod._check_dashboard_importable(report)
    assert report.checks[0].status == "FAIL"
    assert report.checks[0].critical
    assert report.ok is False


def test_report_ok_ignores_non_critical_failures():
    from app.core.startup import StartupReport

    report = StartupReport()
    report.add("optional thing", "FAIL", "broken", critical=False)
    assert report.ok is True  # a non-critical FAIL still doesn't block startup


def test_report_ok_is_false_only_when_a_critical_check_fails():
    from app.core.startup import StartupReport

    report = StartupReport()
    report.add("a", "OK", "fine")
    report.add("b", "WARN", "meh")
    assert report.ok is True
    report.add("c", "FAIL", "broken", critical=True)
    assert report.ok is False


def test_report_render_includes_every_check():
    from app.core.startup import StartupReport

    report = StartupReport()
    report.add("thing one", "OK", "fine")
    report.add("thing two", "WARN", "careful")
    rendered = report.render()
    assert "thing one" in rendered
    assert "thing two" in rendered
    assert "fine" in rendered
    assert "careful" in rendered


# =====================================================================
# main.py -- real subprocess invocation of --version / --check
# =====================================================================

def _run_main(*args, timeout=30):
    return subprocess.run(
        [PYTHON, "main.py", *args],
        cwd=str(PROJECT_ROOT), capture_output=True, text=True, timeout=timeout,
    )


def test_main_version_flag_prints_the_version_and_exits_zero():
    result = _run_main("--version")
    assert result.returncode == 0
    from app.core.version import __version__

    assert __version__ in result.stdout


def test_main_check_flag_exits_zero_on_this_healthy_machine():
    result = _run_main("--check")
    assert result.returncode == 0
    assert "Startup Checks" in result.stdout
    assert "[FAIL]" not in result.stdout


def test_main_check_flag_never_starts_the_server():
    """The real, live proof: if uvicorn had started, this subprocess
    would hang waiting for a server shutdown signal and the test's
    timeout would fire. A prompt, clean exit is the evidence."""
    result = _run_main("--check", timeout=60)  # cold fastapi/pydantic import alone can take ~20s on Windows
    assert result.returncode in (0, 1)


def test_main_check_flag_report_includes_every_expected_check():
    result = _run_main("--check")
    for expected in (
        "Python version", "Dashboard app", "Database", "Data directory",
        "Logs directory", ".env", "Neural TTS", "Browser automation",
        "Desktop notifications", "DaVinci Resolve",
    ):
        assert expected in result.stdout


def test_main_module_never_calls_uvicorn_run_for_check_or_version(monkeypatch):
    """Same guarantee as the subprocess test above, but at the
    in-process function level -- proves main() itself branches before
    ever reaching uvicorn.run(), not just that the process happens to
    exit quickly."""
    import main as main_mod

    calls = []
    monkeypatch.setattr(main_mod.uvicorn, "run", lambda *a, **k: calls.append((a, k)))

    monkeypatch.setattr(sys, "argv", ["main.py", "--version"])
    main_mod.main()
    assert calls == []

    monkeypatch.setattr(sys, "argv", ["main.py", "--check"])
    main_mod.main()
    assert calls == []


def test_main_returns_nonzero_when_preflight_reports_not_ok(monkeypatch):
    import main as main_mod

    class FakeReport:
        ok = False
        def render(self):
            return "  [FAIL] fake: broken"

    monkeypatch.setattr(main_mod, "run_preflight_checks", lambda: FakeReport())
    monkeypatch.setattr(sys, "argv", ["main.py", "--check"])
    assert main_mod.main() == 1


def test_main_returns_zero_when_preflight_reports_ok(monkeypatch):
    import main as main_mod

    class FakeReport:
        ok = True
        def render(self):
            return "  [OK] fake: fine"

    monkeypatch.setattr(main_mod, "run_preflight_checks", lambda: FakeReport())
    monkeypatch.setattr(sys, "argv", ["main.py", "--check"])
    assert main_mod.main() == 0


def test_main_does_not_start_uvicorn_when_preflight_is_critically_broken(monkeypatch):
    """The real point of wiring the check into normal startup, not just
    --check: a genuinely broken environment must never reach
    uvicorn.run() even without the flag."""
    import main as main_mod

    class FakeReport:
        ok = False
        def render(self):
            return "  [FAIL] fake: broken"

    calls = []
    monkeypatch.setattr(main_mod, "run_preflight_checks", lambda: FakeReport())
    monkeypatch.setattr(main_mod.uvicorn, "run", lambda *a, **k: calls.append((a, k)))
    monkeypatch.setattr(sys, "argv", ["main.py"])  # normal startup, no flag
    exit_code = main_mod.main()
    assert exit_code == 1
    assert calls == []


# =====================================================================
# requirements.txt / packaging consistency
# =====================================================================

def test_pywin32_is_declared_in_requirements_txt():
    """Regression guard for the exact gap this phase's audit found and
    fixed: notifications/tts depend on it directly, not just
    transitively through pyttsx3."""
    text = (PROJECT_ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert "pywin32" in text


def test_requirements_txt_still_has_every_previously_declared_package():
    """Regression guard: Phase 13 must not have accidentally removed
    anything earlier phases depend on."""
    text = (PROJECT_ROOT / "requirements.txt").read_text(encoding="utf-8")
    for package in (
        "fastapi", "uvicorn", "python-dotenv", "psutil", "pydantic",
        "websockets", "aiosqlite", "numpy", "scipy", "sounddevice",
        "faster-whisper", "pyttsx3", "edge-tts", "soundfile", "playsound",
    ):
        assert package in text, f"{package} missing from requirements.txt"
