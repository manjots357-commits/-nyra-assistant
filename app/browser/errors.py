"""Errors for CYBER AI's browser automation (Phase 6)."""
from __future__ import annotations


class BrowserError(Exception):
    """
    A browser automation action failed or was refused (disallowed site,
    Playwright not installed, no page open yet, ...). Caught by
    app/ai/orchestrator.py's generic error handler exactly like
    app.windows.launcher.LaunchError -- never a crash, never silent.
    """
