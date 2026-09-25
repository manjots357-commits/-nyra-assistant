"""
Phase 13: startup preflight checks for CYBER AI.

main.py calls run_preflight_checks() before uvicorn.run() (and
`python main.py --check` calls it and exits without ever starting the
server). The goal is a clean, scannable report of exactly what's
working and what isn't -- BEFORE the user hits a confusing raw
traceback three layers deep in some unrelated module import.

Two kinds of checks:

- CRITICAL: if this fails, the dashboard genuinely cannot start.
  Currently exactly one: can `app.dashboard.server` actually be
  imported? Rather than hand-maintaining a list of "required" packages
  (which drifts out of sync with reality -- see the note below), this
  attempts the REAL import chain main.py itself is about to trigger.
  Whatever ImportError/ModuleNotFoundError comes back IS the accurate
  answer, always, by construction. main.py exits(1) with a clear
  message on a CRITICAL failure rather than starting uvicorn at all.
- INFO/OPTIONAL: a feature-by-feature capability report (neural TTS,
  browser automation, desktop notifications, DaVinci Resolve
  detection, `.env` presence, database write access, data/logs
  directory writability). None of these ever block startup -- every
  one of these subsystems already has its own graceful fallback (local
  TTS, "browser not installed" errors, notify() returning False, ...);
  this just surfaces that state clearly up front instead of leaving the
  user to discover it the first time a voice command silently
  degrades.

Why not a hand-maintained "required packages" list: Phase 12's own
audit found real drift between what's DECLARED (permissions table,
requirements.txt) and what's ACTUALLY true (pywin32 was never listed in
requirements.txt despite app/notifications/tools.py needing it, and
numpy turned out to be critical -- not optional -- because
app/voice/microphone.py imports it at module load time, which
app/dashboard/server.py's own top-level imports pull in). Trying the
real import instead of a hand-curated list makes this check immune to
that exact class of staleness.

Never raises: every check catches its own failure and records it in
the report, so a broken environment always gets a clean report instead
of run_preflight_checks() itself crashing.
"""
from __future__ import annotations

import importlib
import sys
from dataclasses import dataclass, field

from app.core.config import settings
from app.core.logging_setup import get_logger

logger = get_logger("core.startup")

MIN_PYTHON = (3, 10)


@dataclass
class CheckResult:
    name: str
    status: str  # "OK" | "WARN" | "FAIL"
    message: str
    critical: bool = False


@dataclass
class StartupReport:
    checks: list[CheckResult] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """False only if a CRITICAL check failed -- WARN-level gaps
        (an optional feature unavailable) never make the report not-ok;
        the dashboard can and does start without them."""
        return not any(c.status == "FAIL" and c.critical for c in self.checks)

    def add(self, name: str, status: str, message: str, critical: bool = False) -> None:
        self.checks.append(CheckResult(name, status, message, critical))

    def render(self) -> str:
        lines = []
        for c in self.checks:
            marker = {"OK": "[OK]  ", "WARN": "[WARN]", "FAIL": "[FAIL]"}[c.status]
            lines.append(f"  {marker} {c.name}: {c.message}")
        return "\n".join(lines)


def _check_python_version(report: StartupReport) -> None:
    actual = sys.version_info[:2]
    if actual >= MIN_PYTHON:
        report.add(
            "Python version", "OK",
            f"{sys.version.split()[0]} (>= {'.'.join(map(str, MIN_PYTHON))} required)",
            critical=True,
        )
    else:
        report.add(
            "Python version", "FAIL",
            f"{sys.version.split()[0]} is below the minimum "
            f"{'.'.join(map(str, MIN_PYTHON))} -- install a newer Python.",
            critical=True,
        )


def _check_dashboard_importable(report: StartupReport) -> None:
    """The one CRITICAL check: can the actual ASGI app main.py is about
    to serve be imported at all? This is what main.py itself does one
    line later, so a pass here means the dashboard genuinely can start."""
    try:
        importlib.import_module("app.dashboard.server")
        report.add(
            "Dashboard app", "OK", "app.dashboard.server imports cleanly.", critical=True
        )
    except Exception as exc:  # pragma: no cover - exercised via a synthetic failure in tests
        report.add(
            "Dashboard app", "FAIL",
            f"Could not import app.dashboard.server: {exc}. "
            "Run: pip install -r requirements.txt",
            critical=True,
        )


def _check_database(report: StartupReport) -> None:
    try:
        from app.core.database import get_connection, init_db

        init_db()
        with get_connection() as conn:
            conn.execute("SELECT 1")
        report.add("Database", "OK", f"SQLite ready at {settings.data_dir / 'cyber_ai.db'}")
    except Exception as exc:
        report.add("Database", "FAIL", f"Could not initialize the database: {exc}")


def _check_directory_writable(report: StartupReport, name: str, path) -> None:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".cyber_ai_write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        report.add(name, "OK", str(path))
    except Exception as exc:
        report.add(name, "FAIL", f"{path} is not writable: {exc}")


def _check_env_file(report: StartupReport) -> None:
    if settings.is_configured():
        report.add(".env", "OK", "present")
    else:
        report.add(
            ".env", "WARN",
            "not found -- running on generated defaults. Copy .env.example to .env.",
        )


def _check_optional_module(report: StartupReport, name: str, module: str, hint: str) -> bool:
    try:
        importlib.import_module(module)
        report.add(name, "OK", f"{module} available")
        return True
    except Exception:
        report.add(name, "WARN", f"{module} not available -- {hint}")
        return False


def _check_neural_tts(report: StartupReport) -> None:
    have_edge = _check_optional_module(
        report, "Neural TTS (edge-tts)", "edge_tts",
        "TTS_PROVIDER=edge will automatically fall back to the local pyttsx3 voice.",
    )
    if have_edge:
        _check_optional_module(
            report, "Neural TTS audio playback", "soundfile",
            "edge-tts audio will fall back to playsound/winmm -- see app/voice/tts.py.",
        )


def _check_browser_automation(report: StartupReport) -> None:
    _check_optional_module(
        report, "Browser automation (Playwright)", "playwright",
        '"open the browser" / "go to <site>" commands will report a clear error until '
        "`pip install playwright && playwright install chromium` is run.",
    )


def _check_desktop_notifications(report: StartupReport) -> None:
    _check_optional_module(
        report, "Desktop notifications (pywin32)", "win32gui",
        "app/notifications/tools.py::notify() will log a warning and return False "
        "instead of showing a balloon.",
    )


def _check_davinci_resolve(report: StartupReport) -> None:
    try:
        from app.core.davinci import get_resolve_status

        result = get_resolve_status()
        if result.ok:
            report.add("DaVinci Resolve", "OK", result.message)
        else:
            report.add("DaVinci Resolve", "WARN", result.message)
    except Exception as exc:
        report.add("DaVinci Resolve", "WARN", f"Could not check: {exc}")


def run_preflight_checks() -> StartupReport:
    report = StartupReport()
    _check_python_version(report)
    _check_dashboard_importable(report)
    _check_database(report)
    _check_directory_writable(report, "Data directory", settings.data_dir)
    _check_directory_writable(report, "Logs directory", settings.logs_dir)
    _check_env_file(report)
    _check_neural_tts(report)
    _check_browser_automation(report)
    _check_desktop_notifications(report)
    _check_davinci_resolve(report)
    return report
