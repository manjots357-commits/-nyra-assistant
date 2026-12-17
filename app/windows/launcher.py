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
import shutil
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


# Standard Windows install locations for VS Code, checked in order when
# VSCODE_PATH is left at the default bare "code". On Windows, "code" on PATH
# is typically a `code.cmd` batch script, which `subprocess.Popen(["code"],
# shell=False)` cannot launch directly (raising WinError 2). Resolving the
# real `Code.exe` fixes launching without ever launching through a shell.
_VSCODE_INSTALL_CANDIDATES = [
    r"C:\Program Files\Microsoft VS Code\Code.exe",
    r"C:\Program Files (x86)\Microsoft VS Code\Code.exe",
]


def _local_appdata_vscode_path() -> str | None:
    local_appdata = os.environ.get("LOCALAPPDATA")
    if not local_appdata:
        return None
    return str(Path(local_appdata) / "Programs" / "Microsoft VS Code" / "Code.exe")


def _resolve_vscode_executable() -> str:
    """Resolve VS Code's real executable path on Windows (and PATH fallback)."""
    configured = (settings.vscode_path or "").strip()
    if configured and configured.lower() not in ("code", "code.cmd", "code.exe"):
        return configured
    if configured and Path(configured).is_file():
        return configured

    local_candidate = _local_appdata_vscode_path()
    if local_candidate and Path(local_candidate).is_file():
        return local_candidate

    for candidate in _VSCODE_INSTALL_CANDIDATES:
        if Path(candidate).is_file():
            return candidate

    for name in ("code.exe", "code"):
        found = shutil.which(name)
        if found:
            # Prefer sibling Code.exe if PATH points to ...\bin\code.cmd
            if found.lower().endswith((".cmd", ".bat")):
                sibling_exe = Path(found).resolve().parent.parent / "Code.exe"
                if sibling_exe.is_file():
                    return str(sibling_exe)
            return found

    return configured or "code"


def _vscode_argv() -> list[str]:
    # Never derived from voice input -- only settings (.env), standard Windows
    # install paths, or PATH lookup.
    return [_resolve_vscode_executable()]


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
        before = snapshot_windows()
        subprocess.Popen(argv, shell=False)
        focus_new_window_async(before)
    except Exception as exc:
        raise LaunchError(f"Could not start '{key}': {exc}") from exc


_SCHEME_RE = re.compile(r"^https?://", re.IGNORECASE)
_DANGEROUS_SCHEMES = ("javascript:", "file:", "data:", "vbscript:", "about:", "blob:", "shell:")


# --------------------------------------------------------------------
# Foreground forcing. Windows' foreground lock stops a background process
# (Cyber) from activating windows, so Chrome tabs / Explorer folders opened
# BEHIND the Cyber dashboard. These helpers find the window that a launch
# created and push it to the front (AttachThreadInput + topmost flip, with
# an Alt-tap fallback). Off in tests (conftest) so nothing real is focused.
# --------------------------------------------------------------------
_FOREGROUND_ENABLED = sys.platform.startswith("win")
_FOCUS_TIMEOUT_SECONDS = 6.0
# After the new window is in front, keep guarding it this long: the
# launched app, or the Cyber HUD window it opened over, can still take the
# foreground back (live run: Chrome opened, then fell behind the HUD).
_FOCUS_GUARD_SECONDS = 4.0


def _user32():
    import ctypes
    from ctypes import wintypes

    u = ctypes.WinDLL("user32", use_last_error=True)
    u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                               ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    u.GetWindowThreadProcessId.restype = wintypes.DWORD
    u.GetForegroundWindow.restype = wintypes.HWND
    for name in ("ShowWindow", "IsIconic", "BringWindowToTop", "SetForegroundWindow",
                 "SetFocus", "SetActiveWindow"):
        getattr(u, name).argtypes = [wintypes.HWND] + ([ctypes.c_int] if name == "ShowWindow" else [])
    u.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    return u


def bring_window_to_front(hwnd) -> bool:
    """Force `hwnd` to the foreground. Returns True if it ended up in front."""
    if not sys.platform.startswith("win") or not hwnd:
        return False
    import ctypes

    try:
        u = _user32()
        kernel32 = ctypes.WinDLL("kernel32")
        try:
            u.AllowSetForegroundWindow(-1)  # ASFW_ANY
        except Exception:
            pass
        # Restore only when minimized: SW_RESTORE would un-maximize a maximized window.
        u.ShowWindow(hwnd, 9 if u.IsIconic(hwnd) else 5)  # SW_RESTORE / SW_SHOW

        def _attempt(alt_tap: bool) -> bool:
            cur_tid = kernel32.GetCurrentThreadId()
            fg_tid = u.GetWindowThreadProcessId(u.GetForegroundWindow(), None)
            tgt_tid = u.GetWindowThreadProcessId(hwnd, None)
            attached = []
            for tid in {fg_tid, tgt_tid}:
                if tid and tid != cur_tid and u.AttachThreadInput(cur_tid, tid, True):
                    attached.append(tid)
            try:
                if alt_tap:
                    # A synthetic Alt press lifts the foreground lock.
                    u.keybd_event(0x12, 0, 0x1, 0)        # VK_MENU down (extended)
                flags = 0x0001 | 0x0002 | 0x0040          # NOSIZE | NOMOVE | SHOWWINDOW
                u.SetWindowPos(hwnd, -1, 0, 0, 0, 0, flags)  # HWND_TOPMOST
                u.SetWindowPos(hwnd, -2, 0, 0, 0, 0, flags)  # HWND_NOTOPMOST
                u.BringWindowToTop(hwnd)
                u.SetForegroundWindow(hwnd)
                u.SetActiveWindow(hwnd)
                u.SetFocus(hwnd)
                if alt_tap:
                    u.keybd_event(0x12, 0, 0x1 | 0x2, 0)  # VK_MENU up
            finally:
                for tid in attached:
                    u.AttachThreadInput(cur_tid, tid, False)
            return u.GetForegroundWindow() == hwnd

        ok = _attempt(alt_tap=False) or _attempt(alt_tap=True)
        if not ok:
            try:
                u.SwitchToThisWindow(hwnd, True)  # last resort (Alt-Tab style)
                time.sleep(0.05)
                ok = u.GetForegroundWindow() == hwnd
            except Exception:
                pass
        if not ok:
            logger.warning("Foreground: window %s could not be brought to front.", hwnd)
        return ok
    except Exception as exc:
        logger.warning("Foreground: bring_window_to_front(%s) failed: %s", hwnd, exc)
        return False


def _visible_windows() -> list[tuple[int, str, str, str]]:
    """(hwnd, process_name, class_name, title) for visible, titled top-level
    windows, in Z-order (topmost first)."""
    import psutil
    import win32gui
    import win32process

    names: dict[int, str] = {}
    out: list[tuple[int, str, str, str]] = []

    def _cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return True
        title = win32gui.GetWindowText(hwnd)
        if not title or not title.strip():
            return True
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if pid not in names:
            try:
                names[pid] = (psutil.Process(pid).name() or "").lower()
            except Exception:
                names[pid] = ""
        out.append((hwnd, names[pid], win32gui.GetClassName(hwnd), title))
        return True

    win32gui.EnumWindows(_cb, None)
    return out


# ---- Close ONE website tab (never chrome.exe, never the Cyber HUD) ----------
# Chrome's window title is "<active tab title> - Google Chrome"; open_url opens
# each site in its own window, so the site's tab is that window's active tab.
WEBSITE_TITLE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "youtube": ("youtube",),
    "facebook": ("facebook",),
    "instagram": ("instagram",),
    "chatgpt": ("chatgpt",),
    "gmail": ("gmail",),
    "google": ("google search", "- google"),
    "github": ("github",),
    "linkedin": ("linkedin",),
    "twitter": ("twitter", "/ x"),
    "whatsapp": ("whatsapp",),
}
_PROTECTED_TAB_MARKERS = ("cyber — ai assistant", "cyber - ai assistant", "cyber ai", "127.0.0.1:8756", "localhost:8756")
_BROWSER_PROCESSES = ("chrome.exe",)


def is_protected_window_title(title: str) -> bool:
    low = (title or "").lower()
    return any(marker in low for marker in _PROTECTED_TAB_MARKERS)


def _tab_keywords(site: str) -> tuple[str, ...]:
    key = (site or "").strip().lower()
    key = re.sub(r"^(?:https?://)?(?:www\.)?", "", key).split("/")[0]
    key = re.sub(r"\.(?:com|org|net|in|io|ai)$", "", key).strip()
    if key in WEBSITE_TITLE_KEYWORDS:
        return WEBSITE_TITLE_KEYWORDS[key]
    return (key,) if len(key) >= 3 else ()


def _title_matches_site(title: str, keywords: tuple[str, ...]) -> bool:
    low = (title or "").lower()
    if low.endswith(" - google chrome"):
        low = low[: -len(" - google chrome")]
    return any(k in low for k in keywords)


def find_website_tab_windows(site: str, windows=None) -> list[tuple[int, str]]:
    """Chrome windows whose active tab is `site`, topmost first. Cyber's own
    HUD (title "Cyber" / 127.0.0.1:8756) is NEVER returned."""
    keywords = _tab_keywords(site)
    if not keywords:
        return []
    if windows is None:
        windows = _visible_windows() if _FOREGROUND_ENABLED else []
    return [(hwnd, title) for hwnd, proc, _cls, title in windows
            if proc in _BROWSER_PROCESSES and not is_protected_window_title(title)
            and _title_matches_site(title, keywords)]


def _foreground_title() -> tuple[int, str]:
    import win32gui
    hwnd = win32gui.GetForegroundWindow()
    return hwnd, win32gui.GetWindowText(hwnd) or ""


def _send_ctrl_w() -> None:
    u = _user32()
    u.keybd_event(0x11, 0, 0, 0)        # VK_CONTROL down
    u.keybd_event(0x57, 0, 0, 0)        # 'W' down
    u.keybd_event(0x57, 0, 0x2, 0)      # 'W' up
    u.keybd_event(0x11, 0, 0x2, 0)      # VK_CONTROL up


VK_MEDIA_PLAY_PAUSE = 0xB3


def send_media_play_pause() -> None:
    """Press the Windows media Play/Pause key (works for Chrome/YouTube,
    Spotify, VLC... whatever owns the media session). Never mutes audio."""
    if not sys.platform.startswith("win"):
        raise LaunchError("Media keys only work on Windows.")
    u = _user32()
    u.keybd_event(VK_MEDIA_PLAY_PAUSE, 0, 0, 0)    # key down
    u.keybd_event(VK_MEDIA_PLAY_PAUSE, 0, 0x2, 0)  # key up (KEYEVENTF_KEYUP)


def close_website_tab(site: str) -> str | None:
    """Close the ONE Chrome tab showing `site` with Ctrl+W. Returns the closed
    window title, or None when no such tab was found. Never terminates
    chrome.exe and never touches a Cyber/127.0.0.1:8756 window: the foreground
    title is re-checked right before the keystroke."""
    keywords = _tab_keywords(site)
    if not keywords:
        raise LaunchError(f"'{site}' is not a website name.")
    for hwnd, title in find_website_tab_windows(site):
        if not bring_window_to_front(hwnd):
            continue
        fg, fg_title = _foreground_title()
        if fg != hwnd or is_protected_window_title(fg_title) or not _title_matches_site(fg_title, keywords):
            logger.warning("close_website_tab: foreground changed (%r); not sending Ctrl+W.", fg_title)
            continue
        _send_ctrl_w()
        logger.info("close_website_tab: closed %r", fg_title)
        return fg_title
    return None


def snapshot_windows() -> set[int]:
    """Handles of the windows visible right now (taken before a launch)."""
    if not _FOREGROUND_ENABLED:
        return set()
    try:
        return {w[0] for w in _visible_windows()}
    except Exception:
        return set()


def focus_new_window(before: set[int], process_names=(), class_names=(),
                     title_hint: str = "", timeout: float = _FOCUS_TIMEOUT_SECONDS) -> bool:
    """Wait for the window a launch created (not in `before`) and force it
    to the front. If none appears (e.g. Explorer reused a window), focus the
    best existing match instead. Returns True if a window was focused."""
    procs = {p.lower() for p in process_names}
    classes = set(class_names)
    hint = (title_hint or "").strip().lower()

    def _matches(w) -> bool:
        return (not procs or w[1] in procs) and (not classes or w[2] in classes)

    import win32gui

    deadline = time.monotonic() + timeout
    first_seen = None
    hold_until = None
    target = None
    while time.monotonic() < deadline:
        now = time.monotonic()
        try:
            new = [w for w in _visible_windows() if w[0] not in before and _matches(w)]
        except Exception:
            new = []
        if new:
            first_seen = first_seen or now
            hinted = [w for w in new if hint and hint in w[3].lower()]
            # Explorer first shows a bare "File Explorer" title, then navigates
            # and may re-activate; wait (max 1s) for the real folder title.
            if hint and not hinted and now - first_seen < 1.0:
                time.sleep(0.1)
                continue
            pick = (hinted or new)[0]
            if target != pick[0]:
                target = pick[0]
                logger.info("Foreground: focusing new window %r", pick[3])
            fg = win32gui.GetForegroundWindow()
            # Re-assert while guarding if an older window (e.g. the Cyber HUD)
            # took the foreground back; a window that is new since the launch
            # (a dialog of the opened app) is left alone.
            if fg != target and (hold_until is None or fg in before or not fg):
                if hold_until is not None:
                    logger.info("Foreground: %r lost focus; bringing it back.", pick[3])
                bring_window_to_front(target)
            if hold_until is None:
                hold_until = now + _FOCUS_GUARD_SECONDS
                deadline = max(deadline, hold_until + 0.5)
            if now >= hold_until:
                ok = win32gui.GetForegroundWindow() == target
                if ok:
                    logger.info("Foreground: %r is in front.", pick[3])
                else:
                    logger.warning("Foreground: %r did not stay in front.", pick[3])
                return ok
        time.sleep(0.15)
    if target is not None:
        return bring_window_to_front(target)
    try:
        candidates = [w for w in _visible_windows() if _matches(w)]
    except Exception:
        candidates = []
    if hint:
        named = [w for w in candidates if hint in w[3].lower()]
        candidates = named or candidates
    if candidates:
        logger.info("Foreground: no new window; focusing existing %r", candidates[0][3])
        return bring_window_to_front(candidates[0][0])
    logger.warning("Foreground: no window found to focus (procs=%s).", sorted(procs))
    return False


def focus_new_window_async(before: set[int], **kwargs) -> None:
    """focus_new_window() on a daemon thread, so Cyber speaks immediately."""
    if not _FOREGROUND_ENABLED:
        return
    import threading

    threading.Thread(target=focus_new_window, args=(before,), kwargs=kwargs,
                     name="cyber-foreground", daemon=True).start()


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
    # --new-window + a forced foreground: a background Python process is
    # otherwise refused focus by Windows and the page opens BEHIND Cyber.
    chrome = _resolve_chrome_executable()
    if chrome and Path(chrome).is_file():
        try:
            before = snapshot_windows()
            subprocess.Popen([chrome, "--new-window", url], shell=False)
            focus_new_window_async(before, process_names=("chrome.exe",))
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
            # explorer.exe <path> + forced foreground (os.startfile opened
            # the window behind the Cyber dashboard).
            before = snapshot_windows()
            subprocess.Popen(["explorer.exe", str(folder)], shell=False)
            focus_new_window_async(
                before,
                process_names=("explorer.exe",),
                class_names=("CabinetWClass",),
                title_hint=folder.name or str(folder),
            )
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
            bring_window_to_front(found_hwnd[0])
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

