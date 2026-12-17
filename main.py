"""
CYBER AI — entry point.

Boots the local dashboard server (voice pipeline, wake word, command
orchestration, and every phase's tools all live behind it — see
app/dashboard/server.py). Run with:

    python main.py

Then open http://127.0.0.1:8756 in a browser and paste in the dashboard
token from your configuration or from the private interactive startup console.

Phase 13 adds two flags, both of which run the same preflight checks
main.py always runs before starting the server (see
app/core/startup.py::run_preflight_checks()) and then exit without
starting anything:

    python main.py --check     # print the full startup diagnostic report and exit
    python main.py --version   # print the version and exit
"""
from __future__ import annotations

import asyncio
import os
import socket
import sys
import threading
import time
import webbrowser

import uvicorn

from app.core.config import settings
from app.core.logging_setup import get_logger
from app.core.startup import run_preflight_checks
from app.core.version import __version__

logger = get_logger("main")


_browser_opened = False
_browser_launch_lock = threading.Lock()


def open_dashboard_browser_once(url: str) -> bool:
    """Ensures the browser is only opened ONCE per process run."""
    # When supervised (start_cyber.bat auto-restart), skip re-opening the
    # browser on every restart -- the already-open dashboard/avatar tab
    # reconnects on its own, so a crash loop never spawns new tabs.
    if os.getenv("CYBER_NO_BROWSER"):
        logger.info("CYBER_NO_BROWSER set; skipping browser auto-launch.")
        return False
    global _browser_opened
    with _browser_launch_lock:
        if _browser_opened:
            logger.info("Dashboard browser already opened; skipping duplicate launch.")
            return False
        _browser_opened = True

    try:
        webbrowser.open(url)
        logger.info("Auto-launched browser to %s", url)
        return True
    except Exception as exc:
        logger.warning("Could not auto-launch browser: %s", exc)
        return False


def reset_browser_launch_guard() -> None:
    """Reset the browser launch guard (used in unit tests)."""
    global _browser_opened
    with _browser_launch_lock:
        _browser_opened = False


def wait_for_port(host: str, port: int, timeout: float = 12.0) -> bool:
    """Wait until the socket on host:port accepts TCP connections."""
    deadline = time.monotonic() + timeout
    connect_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((connect_host, port), timeout=0.5):
                return True
        except (OSError, ConnectionRefusedError):
            time.sleep(0.1)
    return False


class DashboardServer:
    """Manages the FastAPI/Uvicorn server running in a dedicated background thread."""

    def __init__(self, host: str | None = None, port: int | None = None, log_level: str = "warning"):
        self.host = host or settings.host
        self.port = port or settings.port
        self.config = uvicorn.Config(
            "app.dashboard.server:app",
            host=self.host,
            port=self.port,
            reload=False,
            log_level=log_level,
            loop="asyncio",
        )
        self.server = uvicorn.Server(self.config)
        self.thread: threading.Thread | None = None
        self.startup_error: Exception | None = None

    def start(self) -> None:
        def _target():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                loop.run_until_complete(self.server.serve())
            except Exception as exc:
                self.startup_error = exc
                logger.exception("Dashboard server startup / runtime error: %s", exc)
            finally:
                try:
                    loop.close()
                except Exception:
                    pass

        self.thread = threading.Thread(target=_target, name="cyber-dashboard-server", daemon=True)
        self.thread.start()

    def wait_until_ready(self, timeout: float = 15.0) -> bool:
        ready = wait_for_port(self.host, self.port, timeout=timeout)
        if not ready and self.startup_error:
            raise RuntimeError(
                f"Dashboard server failed to start on {self.host}:{self.port}: {self.startup_error}"
            ) from self.startup_error
        return ready

    def stop(self) -> None:
        self.server.should_exit = True
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=3.0)


def start_dashboard_background(
    host: str | None = None, port: int | None = None, timeout: float = 15.0
) -> DashboardServer:
    """Convenience helper to start the dashboard server in the background and wait until ready."""
    server = DashboardServer(host=host, port=port)
    server.start()
    if not server.wait_until_ready(timeout=timeout):
        server.stop()
        raise RuntimeError(f"Dashboard failed to bind and listen on {server.host}:{server.port}")
    return server


def _print_banner() -> None:
    print("=" * 60, flush=True)
    print(f" CYBER AI — v{__version__}", flush=True)
    print("=" * 60, flush=True)
    print(f" Dashboard:  http://{settings.host}:{settings.port}", flush=True)
    if sys.stdout.isatty():
        print(f" Token (private): {settings.dashboard_token}", flush=True)
    else:
        print(" Token: use CYBER_DASHBOARD_TOKEN from your private configuration.", flush=True)
    print("=" * 60, flush=True)


def run_preflight_and_report() -> bool:
    """Runs every startup check, prints the report, and returns whether
    it's safe to start the server (False only on a CRITICAL failure —
    see app/core/startup.py). Used by both `--check` and the normal
    startup path, so the two can never drift apart."""
    print("=" * 60, flush=True)
    print(" CYBER AI — Startup Checks", flush=True)
    print("=" * 60, flush=True)
    report = run_preflight_checks()
    print(report.render(), flush=True)
    print("=" * 60, flush=True)
    if not report.ok:
        print(" One or more CRITICAL checks failed — see [FAIL] lines above.", flush=True)
        print("=" * 60, flush=True)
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

    server = DashboardServer(host=settings.host, port=settings.port)
    server.start()

    logger.info("Waiting for dashboard to bind to %s:%s...", settings.host, settings.port)
    if not server.wait_until_ready(timeout=15.0):
        if server.startup_error:
            logger.error("Dashboard server failed with error: %s", server.startup_error)
        else:
            logger.error("Timed out waiting for dashboard to listen on %s:%s", settings.host, settings.port)
        return 1

    url = f"http://{settings.host}:{settings.port}"
    print(f"Dashboard ready at {url}", flush=True)
    logger.info("Dashboard verified listening and accepting connections at %s", url)

    # Auto-launch browser once port 8756 is confirmed open and accepting connections
    # Guaranteed to open exactly once per process execution.
    open_dashboard_browser_once(url)

    try:
        while server.thread and server.thread.is_alive():
            server.thread.join(timeout=1.0)
    except KeyboardInterrupt:
        print("\nShutting down Cyber...")
        server.stop()

    return 0


if __name__ == "__main__":
    sys.exit(main())
