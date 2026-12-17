"""
Focused regression tests for the verified-YouTube-open fix.

Background (full diagnostic done in a prior turn, not repeated here):
"YouTube kholo" already routed correctly to the open_youtube command,
but the underlying open action (webbrowser.open()/os.startfile()) was
fire-and-forget -- it returned True as soon as the OS accepted the
request, with no way to confirm anything actually opened.

This fix replaces ONLY that one command's underlying mechanism with
app.windows.launcher.launch_youtube_verified() -- a direct launch of
the SAME real Chrome executable open_application("chrome") already
resolves (_resolve_chrome_executable(), unchanged, reused as-is), with
the YouTube URL as a command-line argument, followed by a real
psutil-backed process check. It does NOT create a new browser
subsystem, does NOT touch Playwright/browser_navigate, and does NOT
change open_url() (still used, unchanged, by the generic "open <url>"
command and "meri website kholo").

No real subprocess is launched by any test in this file -- every
Popen-reaching path is monkeypatched. No login/click/publish/upload
ever happens; only a homepage-open is modeled.

Run with:
    pytest -q
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.ai.commands import COMMAND_REGISTRY  # noqa: E402
from app.ai.orchestrator import default_context, execute_command, find_command  # noqa: E402
from app.security.permissions import PermissionLevel  # noqa: E402
import app.windows.launcher as launcher  # noqa: E402


# =====================================================================
# 1. All three command phrasings still route to open_youtube
# =====================================================================

@pytest.mark.parametrize("phrase", [
    "Cyber, YouTube kholo.",
    "Cyber, YouTube kholo.",
    "YouTube kholo.",
    "open youtube",
    "please open YouTube for me",
    "launch youtube",
])
def test_all_youtube_phrasings_route_to_open_youtube(phrase):
    command, _ = find_command(phrase)
    assert command is not None, phrase
    assert command.name == "open_youtube"


def test_open_youtube_permission_unchanged():
    registry = {c.name: c for c in COMMAND_REGISTRY}
    assert registry["open_youtube"].permission == PermissionLevel.LOW_RISK
    assert not registry["open_youtube"].permission.requires_confirmation


# =====================================================================
# 2. Successful launch path -- both real sub-outcomes (Chrome not
# running yet vs. already running) must produce the same honest,
# unchanged success response.
# =====================================================================

def test_open_youtube_success_when_launched_and_verified(monkeypatch):
    ctx = default_context()
    monkeypatch.setattr(ctx, "youtube_open_verified", lambda: {"outcome": "launched_verified"})
    result = execute_command("YouTube kholo", context=ctx)
    assert result.ok is True
    assert result.response == "Opening YouTube."


def test_open_youtube_success_when_chrome_already_running(monkeypatch):
    ctx = default_context()
    monkeypatch.setattr(ctx, "youtube_open_verified", lambda: {"outcome": "request_sent"})
    result = execute_command("YouTube kholo", context=ctx)
    assert result.ok is True
    assert result.response == "Opening YouTube."


# =====================================================================
# 3. Launch failure -- never a fabricated success
# =====================================================================

def test_open_youtube_reports_real_launch_failure(monkeypatch):
    ctx = default_context()
    monkeypatch.setattr(
        ctx, "youtube_open_verified",
        lambda: {"outcome": "error", "error": "Chrome executable not found."},
    )
    result = execute_command("YouTube kholo", context=ctx)
    assert result.ok is True  # the COMMAND ran; it just honestly reports the failure
    assert "Chrome executable not found." in result.response
    assert result.response != "Opening YouTube."


def test_open_youtube_never_claims_success_when_unverified(monkeypatch):
    """The core requirement: do NOT claim "YouTube opened" merely
    because the underlying call didn't raise."""
    ctx = default_context()
    monkeypatch.setattr(ctx, "youtube_open_verified", lambda: {"outcome": "launched_unverified"})
    result = execute_command("YouTube kholo", context=ctx)
    assert result.ok is True
    assert result.response != "Opening YouTube."
    assert "could not confirm" in result.response.lower()


def test_open_youtube_handler_never_swallows_an_unexpected_exception(monkeypatch):
    """If youtube_open_verified() itself raises unexpectedly, the
    orchestrator's existing generic safety net (never a crash) still
    applies -- and the result must be ok=False, never a fabricated
    "Opening YouTube." success."""
    ctx = default_context()

    def _raise():
        raise RuntimeError("boom")

    monkeypatch.setattr(ctx, "youtube_open_verified", _raise)
    result = execute_command("YouTube kholo", context=ctx)
    assert result.ok is False
    assert result.response is None or result.response == ""


# =====================================================================
# 4. launch_youtube_verified() itself -- real logic, psutil/subprocess
# mocked (no real process ever launched by this test file)
# =====================================================================

def test_launch_youtube_verified_hardcoded_url_only():
    """Not a generic "open any URL" utility -- takes no url argument at
    all, matching the requirement to keep this allowlisted to exactly
    youtube.com."""
    import inspect

    sig = inspect.signature(launcher.launch_youtube_verified)
    assert "url" not in sig.parameters
    assert launcher.YOUTUBE_URL == "https://www.youtube.com/"


def test_launch_youtube_verified_already_running_reports_request_sent(monkeypatch):
    monkeypatch.setattr(launcher, "is_app_running", lambda key: True)
    called = []
    monkeypatch.setattr(launcher.subprocess, "Popen", lambda argv, shell=False: called.append(argv))

    result = launcher.launch_youtube_verified()

    assert result == {"outcome": "request_sent"}
    assert called and called[0][-1] == launcher.YOUTUBE_URL


def test_launch_youtube_verified_not_running_then_verified(monkeypatch):
    calls = {"n": 0}

    def _fake_is_running(key):
        calls["n"] += 1
        return calls["n"] > 1  # not running before launch, running after

    monkeypatch.setattr(launcher, "is_app_running", _fake_is_running)
    monkeypatch.setattr(launcher.subprocess, "Popen", lambda argv, shell=False: None)

    result = launcher.launch_youtube_verified(poll_seconds=1.0, poll_interval=0.05)

    assert result == {"outcome": "launched_verified"}


def test_launch_youtube_verified_not_running_never_appears(monkeypatch):
    monkeypatch.setattr(launcher, "is_app_running", lambda key: False)
    monkeypatch.setattr(launcher.subprocess, "Popen", lambda argv, shell=False: None)

    result = launcher.launch_youtube_verified(poll_seconds=0.2, poll_interval=0.05)

    assert result == {"outcome": "launched_unverified"}


def test_launch_youtube_verified_popen_failure_is_reported_honestly(monkeypatch):
    monkeypatch.setattr(launcher, "is_app_running", lambda key: False)

    def _raise(argv, shell=False):
        raise OSError("chrome.exe not found")

    monkeypatch.setattr(launcher.subprocess, "Popen", _raise)

    result = launcher.launch_youtube_verified()

    assert result["outcome"] == "error"
    assert "chrome.exe not found" in result["error"]


def test_launch_youtube_verified_uses_the_same_chrome_resolution_as_open_application(monkeypatch):
    """Reuses _resolve_chrome_executable()/_chrome_argv() -- never a
    second, independently-maintained Chrome path resolver."""
    monkeypatch.setattr(launcher, "_resolve_chrome_executable", lambda: r"C:\fake\chrome.exe")
    monkeypatch.setattr(launcher, "is_app_running", lambda key: True)
    called = []
    monkeypatch.setattr(launcher.subprocess, "Popen", lambda argv, shell=False: called.append(argv))

    launcher.launch_youtube_verified()

    assert called == [[r"C:\fake\chrome.exe", launcher.YOUTUBE_URL]]


# =====================================================================
# 5. No arbitrary shell execution / security regression
# =====================================================================

def test_launch_youtube_verified_never_uses_shell_true():
    import inspect

    source = inspect.getsource(launcher.launch_youtube_verified)
    assert "shell=True" not in source
    assert "shell=False" in source
    assert "os.system" not in source
    assert "eval(" not in source
    assert "exec(" not in source


def test_open_youtube_handler_never_reaches_subprocess_or_eval_exec():
    import inspect

    from app.ai import commands as commands_mod

    source = inspect.getsource(commands_mod._handle_open_youtube)
    assert "subprocess" not in source
    assert "eval(" not in source
    assert "exec(" not in source
    assert "os.system" not in source


def test_open_youtube_never_bypasses_permission_gate():
    """open_youtube stays LOW_RISK/SAFE-class (not CONFIRM_REQUIRED/
    HIGH_RISK) -- the fix does not touch the permission model at all."""
    registry = {c.name: c for c in COMMAND_REGISTRY}
    assert not registry["open_youtube"].permission.requires_confirmation


# =====================================================================
# 6. Existing Fiverr / browser commands remain unaffected
# =====================================================================

def test_fiverr_kholo_still_routes_to_browser_navigate_unaffected():
    command, match = find_command("Fiverr kholo")
    assert command.name == "browser_navigate"
    assert match.group("target2") == "fiverr"


def test_fiverr_kholo_still_dispatches_to_the_playwright_browser_tool(monkeypatch):
    ctx = default_context()
    navigated = []
    monkeypatch.setattr(ctx, "browser_navigate", lambda target: navigated.append(target) or "https://www.fiverr.com")
    result = execute_command("Fiverr kholo", context=ctx)
    assert result.ok
    assert navigated == ["fiverr"]


def test_browser_kholo_still_routes_to_browser_open_unaffected():
    command, _ = find_command("browser kholo")
    assert command.name == "browser_open"


def test_go_to_youtube_still_uses_the_automated_playwright_browser_unaffected():
    """"go to youtube" (Phase 6's browser_navigate phrasing) is a
    DIFFERENT command from "YouTube kholo" (open_youtube) and must stay
    that way -- this fix only changes open_youtube's own internal
    mechanism, nothing about browser_navigate's routing or behavior."""
    command, match = find_command("go to youtube")
    assert command.name == "browser_navigate"
    assert match.group("target") == "youtube"


def test_open_youtube_still_does_not_touch_the_playwright_browser(monkeypatch):
    ctx = default_context()
    browser_calls = []
    monkeypatch.setattr(ctx, "browser_navigate", lambda target: browser_calls.append(target))
    monkeypatch.setattr(ctx, "browser_open", lambda: browser_calls.append("OPEN"))
    monkeypatch.setattr(ctx, "youtube_open_verified", lambda: {"outcome": "request_sent"})

    result = execute_command("YouTube kholo", context=ctx)

    assert result.ok
    assert browser_calls == []  # never touched the automated browser


def test_generic_open_url_command_still_uses_the_unchanged_open_url_path(monkeypatch):
    """The generic "open <url>" command (and "meri website kholo") must
    keep using the original, unmodified ctx.open_url() -- only
    open_youtube's mechanism changed."""
    ctx = default_context()
    opened = []
    monkeypatch.setattr(ctx, "open_url", lambda url: opened.append(url))
    result = execute_command("open wikipedia.org", context=ctx)
    assert result.ok
    assert opened == ["wikipedia.org"]
