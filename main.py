"""
CYBER AI — entry point.

Boots the local dashboard server (voice pipeline, wake word, command
orchestration, and every phase's tools all live behind it — see
app/dashboard/server.py). Run with:

    python main.py

Then open http://127.0.0.1:8756 in a browser and paste in the dashboard
token that is printed below / written to logs/cyber-ai.log.

Phase 13 adds two flags, both of which run the same preflight checks
main.py always runs before starting the server (see
app/core/startup.py::run_preflight_checks()) and then exit without
starting anything:

    python main.py --check     # print the full startup diagnostic report and exit
    python main.py --version   # print the version and exit
"""
from __future__ import annotations

import sys

import uvicorn

from app.core.config import settings
from app.core.logging_setup import get_logger
from app.core.startup import run_preflight_checks
from app.core.version import __version__

logger = get_logger("main")


def _print_banner() -> None:
    print("=" * 60)
    print(f" CYBER AI — v{__version__}")
    print("=" * 60)
    print(f" Dashboard:  http://{settings.host}:{settings.port}")
    print(f" Token:      {settings.dashboard_token}")
    print("=" * 60)


def run_preflight_and_report() -> bool:
    """Runs every startup check, prints the report, and returns whether
    it's safe to start the server (False only on a CRITICAL failure —
    see app/core/startup.py). Used by both `--check` and the normal
    startup path, so the two can never drift apart."""
    print("=" * 60)
    print(" CYBER AI — Startup Checks")
    print("=" * 60)
    report = run_preflight_checks()
    print(report.render())
    print("=" * 60)
    if not report.ok:
        print(" One or more CRITICAL checks failed — see [FAIL] lines above.")
        print("=" * 60)
    return report.ok


def main() -> int:
    args = sys.argv[1:]

    if "--version" in args:
        print(f"CYBER AI {__version__}")
        return 0

    if "--check" in args:
        ok = run_preflight_and_report()
        return 0 if ok else 1

    if not settings.is_configured():
        logger.warning(
            "No .env file found — running with generated defaults. "
            "Copy .env.example to .env and fill in real values."
        )

    if not run_preflight_and_report():
        logger.error("Startup checks failed critically — not starting the dashboard.")
        return 1

    _print_banner()

    uvicorn.run(
        "app.dashboard.server:app",
        host=settings.host,
        port=settings.port,
        reload=False,
        log_level="warning",  # our own logger handles the real output
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
