"""
Phase 4/5 safe application/URL/folder launchers.

These are the ONLY ways a voice command can cause CYBER AI to open
anything on the machine — there is no shell, PowerShell, or `os.system`
call reachable from voice input anywhere in this module or in
app/ai/commands.py. Each function does exactly one narrowly-scoped OS
operation, with a fixed argv list (never an interpolated shell string):

- open_application(): launches ONE of a small, explicit allowlist of
  known apps (APP_ALLOWLIST) via `subprocess.Popen(argv, shell=False)`
  — an unknown name is rejected outright, never passed through to the
  OS as-is.
- open_url(): hands off to the standard library's `webbrowser` module,
  which opens the OS's registered browser handler and never invokes a
  shell itself. Only `http://`/`https://` URLs are allowed.
- open_folder(): opens an existing folder in Explorer via
  `os.startfile` (Windows) — again a fixed API call, not a shell
  command — with `subprocess.Popen(["open"/"xdg-open", path])` as the
  macOS/Linux equivalent for development/testing on those platforms.

Every function here is deliberately synchronous, side-effecting, and
easy to fake in tests (app/ai/commands.py's CommandContext takes these
as plain injectable callables) — nothing about this module needs
mocking at the subprocess/OS level to be tested; tests just substitute
the whole function.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

from app.core.config import settings
from app.core.logging_setup import get_logger

logger = get_logger("windows.launcher")


class LaunchError(Exception):
    """A launch action failed (app not found, path missing, bad URL, ...)."""


# Standard, fixed (never voice-derived) install locations for Chrome on
# Windows, checked in order. A per-machine install under Program Files
# (system-wide) or the current user's LOCALAPPDATA (per-user install,
# the default when Chrome is installed without admin rights) covers the
# two ways the Chrome installer places it.
_CHROME_INSTALL_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]


def _local_appdata_chrome_path() -> str | None:
    local_appdata = os.environ.get("LOCALAPPDATA")
    if not local_appdata:
        return None
    return str(Path(local_appdata) / "Google" / "Chrome" / "Application" / "chrome.exe")


def _resolve_chrome_executable() -> str:
    """
    Deterministically resolve a real Chrome executable path so
    `subprocess.Popen([...], shell=False)` can find it directly, instead
    of relying on "chrome" being on PATH (it usually isn't on Windows,
    which is exactly what caused `[WinError 2] The system cannot find
    the file specified` in real-hardware testing). Nothing here is ever
    derived from voice input -- only from `.env` config values and a
    fixed list of standard Windows install paths.

    Resolution order:
      1. `CHROME_PATH` from `.env` (`settings.chrome_path`) -- an
         explicit override, used if it points to a file that exists.
      2. `DEFAULT_BROWSER` from `.env` (`settings.default_browser`), but
         only if it's an actual path to an existing file -- the bare
         word "chrome" (the setting's own default) is not treated as a
         path here, since that's the exact string that used to fail.
      3. The standard per-machine Chrome install path under
         `Program Files` / `Program Files (x86)`.
      4. The standard per-user install path under the current user's
         `LOCALAPPDATA` (used when Chrome was installed without admin
         rights).
      5. Falls back to the bare configured name ("chrome" by default)
         as a last resort, so non-Windows dev/test environments (or a
         Windows machine where "chrome" genuinely is on PATH) still get
         a best-effort attempt rather than a hard failure here -- any
         launch failure is still caught and reported by
         `open_application()` below.
    """
    configured = (settings.chrome_path or "").strip()
    if configured and Path(configured).is_file():
        return configured

    default_browser = (settings.default_browser or "").strip()
    if default_browser and default_browser.lower() != "chrome" and Path(default_browser).is_file():
        return default_browser

    for candidate in _CHROME_INSTALL_CANDIDATES:
        if Path(candidate).is_file():
            return candidate

    local_appdata_candidate = _local_appdata_chrome_path()
    if local_appdata_candidate and Path(local_appdata_candidate).is_file():
        return local_appdata_candidate

    return default_browser or "chrome"


def _chrome_argv() -> list[str]:
    # Every value used here comes from settings (.env) or a fixed list
    # of standard OS install paths -- never from voice input, which can
    # only ever select the fixed key "chrome" in APP_ALLOWLIST below.
    return [_resolve_chrome_executable()]


def _vscode_argv() -> list[str]:
    # settings.vscode_path is a config VALUE (default "code"), same
    # pattern as _chrome_argv() above — never derived from voice input.
    return [settings.vscode_path or "code"]


def _notepad_argv() -> list[str]:
    return ["notepad"]


def _calculator_argv() -> list[str]:
    return ["calc"]


def _file_explorer_argv() -> list[str]:
    return ["explorer.exe"]


def _terminal_argv() -> list[str]:
    return ["wt"]


def _settings_argv() -> list[str]:
    # A fixed, hard-coded URI ("ms-settings:") handed to explorer.exe —
    # not a shell command and never built from voice input. Windows
    # resolves ms-settings: URIs to the Settings app.
    return ["explorer.exe", "ms-settings:"]


# Standard Windows install location for DaVinci Resolve. Deliberately
# separate from app/core/davinci.py's DAVINCI_SCRIPT_API -- that module
# only ever talks to an ALREADY-RUNNING Resolve via its scripting API
# (read-only status); this is purely about starting the .exe, the same
# concern _resolve_chrome_executable() above handles for Chrome.
_DAVINCI_INSTALL_CANDIDATES = [
    r"C:\Program Files\Blackmagic Design\DaVinci Resolve\Resolve.exe",
]


_DAVINCI_FALLBACK_NAME = "Resolve.exe"


def _resolve_davinci_executable() -> str:
    configured = (settings.davinci_app_path or "").strip()
    if configured and Path(configured).is_file():
        return configured
    for candidate in _DAVINCI_INSTALL_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    if configured:
        return configured
    return _DAVINCI_INSTALL_CANDIDATES[0] if _DAVINCI_INSTALL_CANDIDATES else _DAVINCI_FALLBACK_NAME


def _davinci_argv() -> list[str]:
    return [_resolve_davinci_executable()]


def _spotify_argv() -> list[str]:
    candidates = [
        Path(os.environ.get("APPDATA", "")) / "Spotify" / "Spotify.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WindowsApps" / "Spotify.exe",
        Path(r"C:\Program Files\Spotify\Spotify.exe"),
        Path(r"C:\Program Files (x86)\Spotify\Spotify.exe"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return [str(candidate)]
    return ["spotify"]


# Explicit allowlist: a voice command can only ever reach one of these
# keys, never an arbitrary path or executable name typed/spoken by the
# user. Add new apps here deliberately, one at a time.
APP_ALLOWLIST: dict[str, "callable[[], list[str]]"] = {
    "chrome": _chrome_argv,
    "vscode": _vscode_argv,
    "notepad": _notepad_argv,
    "calculator": _calculator_argv,
    "file_explorer": _file_explorer_argv,
    "explorer": _file_explorer_argv,
    "terminal": _terminal_argv,
    "settings": _settings_argv,
    "davinci": _davinci_argv,
    "spotify": _spotify_argv,
}

# The real OS process name for each allowlisted app that has one worth
# checking (a fixed, hand-verified mapping -- never derived from voice
# input or from APP_ALLOWLIST's own argv, since argv[0] may be a full
# path while the OS process name is always just the bare exe name).
# Apps with no meaningful "is it running" concept (Explorer/Settings,
# which are OS shell surfaces, not standalone processes a user thinks
# of as "running or not") are deliberately omitted.
_PROCESS_NAME_BY_APP: dict[str, str] = {
    "chrome": "chrome.exe",
    "vscode": "Code.exe",
    "davinci": "Resolve.exe",
    "notepad": "notepad.exe",
    "calculator": "CalculatorApp.exe",
    "terminal": "WindowsTerminal.exe",
    "spotify": "Spotify.exe",
}


def open_application(name: str) -> None:
    key = (name or "").strip().lower()
    factory = APP_ALLOWLIST.get(key)
    if factory is None:
        raise LaunchError(f"'{name}' is not in the allowed application list.")
    argv = factory()
    logger.info("Launching allowlisted application %r: %r", key, argv)
    try:
        subprocess.Popen(argv, shell=False)
    except Exception as exc:
        raise LaunchError(f"Could not start '{key}': {exc}") from exc


_SCHEME_RE = re.compile(r"^https?://", re.IGNORECASE)
_DANGEROUS_SCHEMES = ("javascript:", "file:", "data:", "vbscript:", "about:", "blob:", "shell:")


def open_url(url: str) -> None:
    url = (url or "").strip()
    if not url:
        raise LaunchError("No URL given.")
    low = url.lower()
    for scheme in _DANGEROUS_SCHEMES:
        if low.startswith(scheme):
            raise LaunchError(f"Refusing to open dangerous scheme: {url}")
    if not _SCHEME_RE.match(url):
        url = f"https://{url}"
    if not _SCHEME_RE.match(url):
        # Defensive — should be unreachable given the prepend above, but
        # never hand webbrowser.open() anything but http(s).
        raise LaunchError(f"Refusing to open non-http(s) URL: {url}")

    logger.info("Opening URL: %s", url)
    # Prefer the user's real, visible Google Chrome (their active profile
    # picks up the logged-in session). Never the headless automation browser.
    chrome = _resolve_chrome_executable()
    if chrome and Path(chrome).is_file():
        try:
            subprocess.Popen([chrome, url], shell=False)
            return
        except Exception as exc:
            logger.warning("Chrome launch for %s failed (%s); falling back to default browser.", url, exc)
    try:
        opened = webbrowser.open(url)
    except Exception as exc:
        raise LaunchError(f"Could not open '{url}': {exc}") from exc
    if not opened:
        raise LaunchError(f"Could not open '{url}' — no browser handler available.")


def open_folder(path: str) -> None:
    folder = Path(path)
    if not folder.exists():
        raise LaunchError(f"Folder not found: {folder}")
    if not folder.is_dir():
        raise LaunchError(f"Not a folder: {folder}")

    logger.info("Opening folder: %s", folder)
    try:
        if sys.platform.startswith("win"):
            import os

            os.startfile(str(folder))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(folder)], shell=False)
        else:
            subprocess.Popen(["xdg-open", str(folder)], shell=False)
    except Exception as exc:
        raise LaunchError(f"Could not open folder '{folder}': {exc}") from exc


def downloads_path() -> str:
    """Where 'open Downloads' points — the current user's Downloads
    folder. A plain function (not a hard-coded constant) so it's easy
    to fake in tests and easy to change later (e.g. a configurable
    override) without touching app/ai/commands.py."""
    return str(Path.home() / "Downloads")


# --------------------------------------------------------------------
# Real-world JARVIS control layer: process-running detection + a
# launch that actually verifies its own result before claiming
# success, instead of only reporting "I called Popen and it didn't
# immediately raise" (which is all open_application() above promises —
# left completely unchanged, since Phase 1-26 tests assert its exact
# behavior/response text for open_chrome/open_vscode/etc.).
# --------------------------------------------------------------------

def is_app_running(key: str) -> bool:
    """
    True only if a REAL OS process matching this allowlisted app's
    known process name is currently running -- reuses psutil (already a
    hard project dependency, see app/core/system_status.py), never a
    shell command (`tasklist`, `wmic`, ...). An app with no entry in
    _PROCESS_NAME_BY_APP (or not in APP_ALLOWLIST at all) always
    reports False -- never guesses.
    """
    process_name = _PROCESS_NAME_BY_APP.get((key or "").strip().lower())
    if not process_name:
        return False
    try:
        import psutil
    except Exception:  # pragma: no cover - psutil is a hard dependency
        return False
    target = process_name.lower()
    try:
        for proc in psutil.process_iter(["name"]):
            try:
                if (proc.info.get("name") or "").lower() == target:
                    return True
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
    except Exception:
        return False
    return False


def launch_application_verified(
    key: str, poll_seconds: float = 3.0, poll_interval: float = 0.3,
) -> dict:
    """
    The verified-result counterpart to open_application() above, for
    callers that need to know -- for real, not just "Popen didn't
    raise" -- whether an allowlisted app actually started, and that
    skip re-launching an app that's already running (never creates a
    duplicate session/process). Reuses open_application() unchanged for
    the actual launch; adds nothing to APP_ALLOWLIST's own security
    boundary (an unknown key still raises LaunchError, from
    open_application() itself).

    Returns one of:
      {"outcome": "already_running"}
      {"outcome": "launched_verified"}      -- process confirmed present within poll_seconds
      {"outcome": "launched_unverified"}    -- Popen succeeded, but the process wasn't
                                                observed within poll_seconds (slow-starting
                                                app, or it exited immediately after -- either
                                                way, honestly NOT claimed as verified)
      {"outcome": "error", "error": "<message>"} -- LaunchError from open_application()
    """
    key = (key or "").strip().lower()
    if is_app_running(key):
        return {"outcome": "already_running"}

    try:
        open_application(key)
    except LaunchError as exc:
        return {"outcome": "error", "error": str(exc)}

    if key not in _PROCESS_NAME_BY_APP:
        # No known process name to verify against -- launch itself
        # didn't raise, which is the most this app can honestly confirm.
        return {"outcome": "launched_unverified"}

    deadline = time.monotonic() + poll_seconds
    while time.monotonic() < deadline:
        if is_app_running(key):
            return {"outcome": "launched_verified"}
        time.sleep(poll_interval)
    return {"outcome": "launched_unverified"}


# --------------------------------------------------------------------
# Verified YouTube opening (real, visible Chrome -- not Playwright).
#
# The previous mechanism (webbrowser.open()/os.startfile(), still used
# by open_url() below for every OTHER destination) is fire-and-forget:
# on Windows it returns True as soon as the OS accepts the request,
# with no way to confirm anything actually opened. This function
# replaces that indirection for YouTube specifically with a
# deterministic direct launch of the SAME real Chrome executable
# open_application("chrome") already resolves
# (_resolve_chrome_executable(), unchanged, reused as-is), passing the
# URL as a normal Chrome command-line argument -- the standard,
# well-established way to open a URL in a specific browser. Chrome's
# own single-instance mechanism means this never creates a duplicate
# window/process if Chrome is already running; it hands the URL to the
# existing instance exactly the way manually running "chrome.exe
# <url>" a second time would.
#
# Hard-coded to exactly this one URL -- this is NOT a generic
# "open any URL, verified" utility (that remains open_url() below,
# unchanged, still used by the generic open_url command and "meri
# website kholo").
# --------------------------------------------------------------------

YOUTUBE_URL = "https://www.youtube.com/"


def launch_youtube_verified(poll_seconds: float = 3.0, poll_interval: float = 0.3) -> dict:
    """
    Opens YOUTUBE_URL in the user's real, visible Chrome. Never claims
    success merely because the launch call didn't raise -- see the
    three success-shaped outcomes below, each an honestly different
    strength of confirmation.

    Returns one of:
      {"outcome": "launched_verified"} -- Chrome was NOT already running;
                                           a real chrome.exe process was
                                           confirmed present within
                                           poll_seconds after launching it
                                           with the YouTube URL.
      {"outcome": "request_sent"}      -- Chrome was ALREADY running; the
                                           launch was handed to Chrome's
                                           own existing instance via its
                                           single-instance mechanism. This
                                           is the strongest confirmation
                                           realistically available without
                                           attaching to Chrome's DevTools
                                           protocol (out of scope for this
                                           fix) -- it does NOT confirm a
                                           new tab actually navigated to
                                           YouTube, only that a real,
                                           running Chrome process received
                                           the request.
      {"outcome": "launched_unverified"} -- the launch call itself didn't
                                             raise, but no chrome.exe
                                             process was observed within
                                             poll_seconds (slow-starting
                                             machine, or it exited right
                                             after) -- never claimed as
                                             success either way.
      {"outcome": "error", "error": "<message>"} -- the launch itself
                                                      failed (e.g. Chrome
                                                      executable not found
                                                      at any known path).
    """
    was_running = is_app_running("chrome")
    argv = _chrome_argv() + [YOUTUBE_URL]
    logger.info("Launching Chrome with YouTube URL: %r", argv)
    try:
        subprocess.Popen(argv, shell=False)
    except Exception as exc:
        return {"outcome": "error", "error": f"Could not open YouTube: {exc}"}

    if was_running:
        return {"outcome": "request_sent"}

    deadline = time.monotonic() + poll_seconds
    while time.monotonic() < deadline:
        if is_app_running("chrome"):
            return {"outcome": "launched_verified"}
        time.sleep(poll_interval)
    return {"outcome": "launched_unverified"}


def close_application(key: str) -> bool:
    """
    Safely close an allowlisted application by terminating its process.
    Never closes arbitrary/unallowlisted process names.
    Returns True if a process was found and closed; False otherwise.
    """
    app_key = (key or "").strip().lower()
    if app_key not in APP_ALLOWLIST:
        raise LaunchError(f"'{key}' is not in the allowed application list.")

    proc_name = _PROCESS_NAME_BY_APP.get(app_key) or f"{app_key}.exe"
    target = proc_name.lower()
    terminated = False

    try:
        import psutil
        for proc in psutil.process_iter(["pid", "name"]):
            try:
                if (proc.info.get("name") or "").lower() == target:
                    proc.terminate()
                    terminated = True
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
    except Exception as exc:
        logger.warning("Error closing application %r: %s", app_key, exc)
        return False

    return terminated


def focus_application(key: str) -> bool:
    """
    Bring an allowlisted running application's window to the foreground.
    Returns True if a window was found and focused; False otherwise.
    """
    app_key = (key or "").strip().lower()
    if app_key not in APP_ALLOWLIST:
        raise LaunchError(f"'{key}' is not in the allowed application list.")

    if not sys.platform.startswith("win"):
        return is_app_running(app_key)

    try:
        import psutil
        import win32con
        import win32gui
        import win32process

        proc_name = _PROCESS_NAME_BY_APP.get(app_key) or f"{app_key}.exe"
        target_name = proc_name.lower()

        target_pids = set()
        for proc in psutil.process_iter(["pid", "name"]):
            try:
                if (proc.info.get("name") or "").lower() == target_name:
                    target_pids.add(proc.info["pid"])
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        if not target_pids:
            return False

        found_hwnd = []

        def enum_window_callback(hwnd, _):
            if win32gui.IsWindowVisible(hwnd):
                _, win_pid = win32process.GetWindowThreadProcessId(hwnd)
                if win_pid in target_pids:
                    title = win32gui.GetWindowText(hwnd)
                    if title and title.strip():
                        found_hwnd.append(hwnd)
            return True

        win32gui.EnumWindows(enum_window_callback, None)

        if found_hwnd:
            target_hwnd = found_hwnd[0]
            win32gui.ShowWindow(target_hwnd, win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(target_hwnd)
            return True

        return False
    except Exception as exc:
        logger.warning("Could not focus application %r: %s", app_key, exc)
        return False


def get_active_window_title() -> str:
    """
    Returns the title of the current foreground/active window on Windows.
    Returns 'Unknown' on non-Windows or if no active window is identified.
    """
    if not sys.platform.startswith("win"):
        return "Unknown"
    try:
        import win32gui
        hwnd = win32gui.GetForegroundWindow()
        if hwnd:
            title = win32gui.GetWindowText(hwnd)
            if title and title.strip():
                return title.strip()
    except Exception:
        pass
    return "Unknown"

