"""Cyber Gemini function-calling OS agent (Windows 11).

Every voice command (after yes/no confirmations, voice-lock controls and the
capability intro) is sent here first. Gemini (google-genai SDK, default model
``gemini-3.5-flash-lite`` with ``gemini-3.8-flash`` fallback) picks one or more of a small set of real Windows
tools, we run them, feed the results back, and Gemini answers in short Roman
Punjabi. Natural Punjabi / Hinglish / English works without memorised phrases.

Safety:
  * Destructive actions (delete, install/uninstall, shutdown/restart, sending an
    email) never run directly: they are parked in the existing
    ``app.security.confirmation`` store, exactly like legacy CONFIRM_REQUIRED
    commands, and only run after a spoken "yes" (the glass UI card works too).
  * No shell strings: every subprocess call uses an argv list, shell=False.
  * System folders (C:\\Windows, Program Files, ...) cannot be modified.

If Gemini is unavailable (no key, network, quota) ``run_agent`` returns None and
the orchestrator falls back to the legacy regex commands in commands.py.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote_plus

from app.core.logging_setup import get_logger

logger = get_logger("ai.gemini_agent")

DEFAULT_AGENT_MODEL = "gemini-3.5-flash-lite"
FALLBACK_AGENT_MODELS = ("gemini-3.8-flash",)
MAX_AGENT_STEPS = 6
AGENT_TIMEOUT_SECONDS = 15.0
NO_ACTION_MARKER = "NO_ACTION"

# Strip leading wake/address words before routing or searching (never strip
# "Cyber" when it is part of the brand name "Cyber Singh").
_AGENT_WAKE_PREFIX_RE = re.compile(
    r"^(?:(?:hey|hi|hello|oye|ji|cyber(?!\s+singh\b)|saiber(?!\s+singh\b)|siber|syber|ਸਾਈਬਰ(?!\s+ਸਿੰਘ)|ਸਾਇਬਰ(?!\s+ਸਿੰਘ)|साइबर(?!\s+सिंह))(?:[\s,.:;!?]+|$))+",
    re.IGNORECASE,
)


def _strip_wake_words(text: str) -> str:
    """Remove leading wake words ('Cyber', 'Hey Cyber', ...) while
    preserving 'Cyber Singh'. Returns '' if only wake words were present."""
    return _AGENT_WAKE_PREFIX_RE.sub("", (text or "").strip()).strip(" \t,.:;!?")


def _prepare_agent_transcript(transcript: str) -> str:
    """Normalize common STT mishears and remove leading wake words before
    sending a voice transcript to Gemini."""
    from app.voice.stt import normalize_stt_transcript

    cleaned = normalize_stt_transcript(transcript)
    return _strip_wake_words(cleaned)

# --------------------------------------------------------------------------
# Injectable OS boundaries (tests monkeypatch these; nothing real runs).
# --------------------------------------------------------------------------
_startfile: Callable[[str], Any] = getattr(os, "startfile", lambda p: subprocess.Popen(["xdg-open", p]))
_popen = subprocess.Popen
_run = subprocess.run


def _launch_focused(launch: Callable[[], Any], **focus: Any) -> Any:
    """Run `launch`, then force the window it opens to the front (Windows
    opens it BEHIND the Cyber dashboard otherwise). The focus wait runs on a
    background thread, so the spoken reply is not delayed."""
    from app.windows import launcher
    before = launcher.snapshot_windows()
    result = launch()
    launcher.focus_new_window_async(before, **focus)
    return result


def _spawn_background(fn: Callable[[], None]) -> None:
    threading.Thread(target=fn, daemon=True, name="cyber-agent-bg").start()


def _announce(text: str) -> None:
    """Speak a late result (e.g. winget finished). Best-effort."""
    try:
        from app.core.playback_controller import get_playback_controller
        get_playback_controller().speak_async(text)
    except Exception as exc:  # pragma: no cover - audio is optional
        logger.info("agent announce (not spoken: %s): %s", exc, text)


# --------------------------------------------------------------------------
# Path helpers
# --------------------------------------------------------------------------
_KNOWN_FOLDERS = {
    "desktop": "Desktop", "downloads": "Downloads", "download": "Downloads",
    "documents": "Documents", "document": "Documents", "docs": "Documents",
    "pictures": "Pictures", "photos": "Pictures", "images": "Pictures",
    "music": "Music", "songs": "Music", "videos": "Videos", "video": "Videos",
}
_HOME_WORDS = {"home", "user", "users", "profile", "hp", "user folder", "home folder"}

_SKIP_DIRS = {
    "windows", "program files", "program files (x86)", "programdata", "appdata",
    "$recycle.bin", "system volume information", "node_modules", ".git", "__pycache__",
    ".venv", "venv", "site-packages", "recovery", "perflogs", "msocache", "winsxs",
}


def _home() -> Path:
    return Path.home()


def _norm(s: str) -> str:
    return re.sub(r"[\s_\-\.]+", "", (s or "").lower())


def _existing_drives() -> list[str]:
    return [f"{c}:\\" for c in "CDEFGHIJKLMNOPQRSTUVWXYZ" if Path(f"{c}:\\").exists()]


def _known_folder_path(key: str) -> Path | None:
    name = _KNOWN_FOLDERS.get(key)
    if not name:
        return None
    for cand in (_home() / name, _home() / "OneDrive" / name):
        if cand.is_dir():
            return cand
    return _home() / name


def resolve_location(text: str | None) -> Path | None:
    """'D', 'D:', 'd drive', 'Downloads', 'C:\\Users\\hp\\x' -> Path (or None)."""
    if not text:
        return None
    s = str(text).strip().strip('"').strip()
    low = s.lower().rstrip("\\/ ")
    m = re.fullmatch(r"([a-z])\s*(?::)?\s*(?:drive|ਡਰਾਈਵ)?", low)
    if m:
        return Path(f"{m.group(1).upper()}:\\")
    if low in _HOME_WORDS:
        return _home()
    key = low.replace(" folder", "").strip()
    if key in _KNOWN_FOLDERS:
        return _known_folder_path(key)
    p = Path(os.path.expandvars(os.path.expanduser(s)))
    if p.is_absolute():
        return p
    # "Desktop/Projects" style relative to a known folder
    head, _, rest = s.replace("\\", "/").partition("/")
    base = _known_folder_path(head.lower())
    if base is not None and rest:
        return base / rest
    return None


def _protected(path: Path) -> bool:
    """True for paths Cyber must never modify (system dirs, drive roots, home)."""
    try:
        p = path.resolve()
    except Exception:
        p = path
    if p.parent == p:  # drive root
        return True
    if p == _home().resolve():
        return True
    parts = [x.lower() for x in p.parts]
    if len(parts) >= 2 and parts[1] in {"windows", "program files", "program files (x86)", "programdata"}:
        return True
    return any(x in {"system32", "syswow64", "$recycle.bin", "system volume information"} for x in parts)


def search_path(query: str, roots: list[Path], *, max_depth: int = 5,
                max_visits: int = 40000, time_budget: float = 6.0) -> Path | None:
    """Breadth-first search for a file/folder named like `query` under roots.
    Exact (case/space-insensitive) name or stem match wins; else the shortest
    name containing the query. Skips system / dependency folders."""
    target = _norm(query)
    if not target:
        return None
    deadline = time.monotonic() + time_budget
    partial: list[Path] = []
    visits = 0
    queue: deque[tuple[Path, int]] = deque((r, 0) for r in roots if r and r.exists())
    seen: set[str] = set()
    while queue and visits < max_visits and time.monotonic() < deadline:
        folder, depth = queue.popleft()
        key = str(folder).lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            entries = list(os.scandir(folder))
        except (PermissionError, FileNotFoundError, NotADirectoryError, OSError):
            continue
        for entry in entries:
            visits += 1
            name = entry.name
            lname = name.lower()
            if lname in _SKIP_DIRS or lname.startswith(("$", ".")):
                continue
            n = _norm(name)
            stem = _norm(Path(name).stem)
            if n == target or stem == target:
                return Path(entry.path)
            if target in n:
                partial.append(Path(entry.path))
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError:
                is_dir = False
            if is_dir and depth + 1 < max_depth:
                queue.append((Path(entry.path), depth + 1))
    if partial:
        return min(partial, key=lambda p: (len(p.name), len(p.parts)))
    return None


def _default_roots() -> list[Path]:
    roots = [_home()]
    roots += [Path(d) for d in _existing_drives() if not d.upper().startswith("C")]
    roots.append(Path("C:\\"))
    return roots


# --------------------------------------------------------------------------
# Confirmation gate (reuses the legacy PendingConfirmation store)
# --------------------------------------------------------------------------
def _gate(tool: str, args: dict, description: str, prompt: str) -> dict:
    from app.ai.commands import Command, CommandError
    from app.security.confirmation import PendingConfirmation, audit_log_entry, get_confirmation_store
    from app.security.permissions import PermissionLevel

    def _handle(_m, _ctx) -> str:
        res = execute_tool(tool, args, confirmed=True)
        if not res.get("ok"):
            raise CommandError(res.get("message", "ਇਹ ਕੰਮ ਨਹੀਂ ਹੋ ਸਕਿਆ।"))
        return res.get("message", "")

    cmd = Command(
        name=f"agent_{tool}",
        permission=PermissionLevel.CONFIRM_REQUIRED,
        pattern=re.compile(r"(?!)"),
        handle=_handle,
        description=description,
    )
    pending = PendingConfirmation(command=cmd, match=None, context=None, transcript=f"{tool} {args}")
    previous = get_confirmation_store().set(pending)
    if previous is not None:
        audit_log_entry(previous.command.name, previous.command.permission,
                        confirmed=False, result="superseded", detail=previous.transcript)
    audit_log_entry(cmd.name, cmd.permission, confirmed=False, result="pending", detail=description)
    return {"ok": True, "needs_confirmation": True,
            "message": f'{prompt} ਪੱਕਾ ਕਰਨਾ? "ਹਾਂ" ਜਾਂ "yes" ਬੋਲੋ, cancel ਲਈ "no".'}


def _ok(msg: str, **extra) -> dict:
    return {"ok": True, "message": msg, **extra}


def _err(msg: str) -> dict:
    return {"ok": False, "message": msg}


# --------------------------------------------------------------------------
# Tools
# --------------------------------------------------------------------------
_GURMUKHI_DRIVE_LETTERS = {"ਏ": "A", "ਬੀ": "B", "ਸੀ": "C", "ਡੀ": "D", "ਈ": "E", "ਐਫ": "F", "ਜੀ": "G"}
_DRIVE_REQUEST_RE = re.compile(
    r"(?:(?:mere|meri|my|ਮੇਰੀ|ਮੇਰੇ)\s+)?(?:(?:laptop|pc|computer|ਲੈਪਟਾਪ)\s+(?:di|de|ਦੀ|ਦੇ)\s+)?"
    r"(?P<letter>[a-z]|ਏ|ਬੀ|ਸੀ|ਡੀ|ਈ|ਐਫ|ਜੀ)\s*:?\s*\\?\s*(?:drive|folder|ਡਰਾਈਵ|ਫੋਲਡਰ|ड्राइव)?"
    r"(?:\s+(?:nu|ਨੂੰ))?"
    r"(?:\s+(?:kholo|khol|khol\s+de|open|open\s+karo|open\s+kro|kro|karo|ਖੋਲ੍ਹੋ|ਖੋਲ੍ਹ|ਖੋਲ੍ਹ\s+ਦਿਓ|ਖੋਲੋ))*[.!?।]*")


def drive_letter_in(text: str | None) -> str | None:
    """'D', 'D:', 'D:\\', 'D drive', 'D drive kholo', 'ਡੀ ਡਰਾਈਵ' -> 'D'. A whole
    request that is ONLY a drive letter (plus drive/open words) -- never a
    folder name that merely starts with that letter ('data', 'Downloads')."""
    s = re.sub(r"\s+", " ", str(text or "")).strip().strip('"').strip().lower()
    m = _DRIVE_REQUEST_RE.fullmatch(s) if s else None
    if not m:
        return None
    letter = m.group("letter")
    return _GURMUKHI_DRIVE_LETTERS.get(letter, letter.upper())


def _open_drive_root(letter: str) -> dict:
    root = Path(f"{letter}:\\")
    if not root.exists():
        return _err(f"{letter} ਡਰਾਈਵ laptop ਤੇ ਨਹੀਂ ਲੱਭੀ।")
    try:
        _launch_focused(lambda: _startfile(str(root)), process_names=("explorer.exe",),
                        class_names=("CabinetWClass",), title_hint=f"({letter}:)")
    except Exception as exc:
        return _err(f"{letter} ਡਰਾਈਵ ਖੋਲ੍ਹ ਨਹੀਂ ਸਕੀ: {exc}")
    return _ok(f"{letter} ਡਰਾਈਵ ਖੋਲ੍ਹ ਦਿੱਤੀ।", path=str(root), kind="drive")


def find_and_open_path(query: str, drive_or_root: str | None = None) -> dict:
    query = (query or "").strip()
    if not query and not drive_or_root:
        return _err("ਕੀ ਖੋਲ੍ਹਣਾ? Folder ਜਾਂ file ਦਾ ਨਾਮ ਦੱਸੋ।")
    # "D drive kholo" -> D:\ itself. Never fuzzy-search a 'D' query (it would
    # match a 'data' folder inside the drive).
    q_drive = drive_letter_in(query) if query else None
    r_drive = drive_letter_in(drive_or_root) if drive_or_root else None
    if q_drive and (r_drive is None or r_drive == q_drive):
        return _open_drive_root(q_drive)
    if not query and r_drive:
        return _open_drive_root(r_drive)
    direct = resolve_location(query) if query else None
    root = resolve_location(drive_or_root) if drive_or_root else None
    if direct is not None and direct.exists() and (root is None or not query):
        target = direct
    elif not query and root is not None:
        target = root
    else:
        if root is not None and not root.exists():
            return _err(f"{drive_or_root} laptop ਤੇ ਨਹੀਂ ਲੱਭਿਆ।")
        roots = [root] if root is not None else _default_roots()
        target = search_path(query, roots)
        if target is None:
            where = f" {drive_or_root} vich" if drive_or_root else ""
            return _err(f'"{query}"{where} ਨਹੀਂ ਲੱਭਿਆ।')
    if not target.exists():
        return _err(f"{target} laptop ਤੇ ਨਹੀਂ ਲੱਭਿਆ।")
    try:
        if target.is_dir():
            _launch_focused(lambda: _startfile(str(target)), process_names=("explorer.exe",),
                            class_names=("CabinetWClass",), title_hint=target.name or str(target))
        else:
            _launch_focused(lambda: _startfile(str(target)))
    except Exception as exc:
        return _err(f"{target} ਖੋਲ੍ਹ ਨਹੀਂ ਸਕੀ: {exc}")
    kind = "folder" if target.is_dir() else "file"
    return _ok(f"{target.name or str(target)} {kind} ਖੋਲ੍ਹ ਦਿੱਤਾ।", path=str(target), kind=kind)


def list_directory(path: str) -> dict:
    p = resolve_location(path)
    if p is None or not p.exists():
        return _err(f"{path} ਨਹੀਂ ਲੱਭਿਆ।")
    if not p.is_dir():
        return _err(f"{p} folder ਨਹੀਂ, file ਹੈ।")
    try:
        entries = sorted(os.scandir(p), key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.lower()))
    except OSError as exc:
        return _err(f"{p} ਪੜ੍ਹ ਨਹੀਂ ਸਕੀ: {exc}")
    names = [e.name + ("\\" if e.is_dir(follow_symlinks=False) else "") for e in entries
             if not e.name.startswith(("$", "."))]
    return _ok(f"{p} ਵਿੱਚ {len(names)} items ਨੇ।", path=str(p), entries=names[:80], truncated=len(names) > 80)


_APP_ALIASES = {
    "chrome": "chrome", "google chrome": "chrome", "vscode": "vscode", "vs code": "vscode",
    "versus code": "vscode", "v.s. code": "vscode", "v s code": "vscode", "ms code": "vscode",
    "microsoft vs code": "vscode", "visual studio code": "vscode", "code": "vscode",
    "notepad": "notepad", "calculator": "calculator", "calc": "calculator",
    "file explorer": "file_explorer", "explorer": "file_explorer", "settings": "settings",
    "terminal": "terminal", "cmd": "terminal", "command prompt": "terminal", "spotify": "spotify",
}
_PROCESS_NAMES = {
    "chrome": ["chrome.exe"], "google chrome": ["chrome.exe"], "vscode": ["code.exe"],
    "vs code": ["code.exe"], "versus code": ["code.exe"], "v.s. code": ["code.exe"],
    "v s code": ["code.exe"], "visual studio code": ["code.exe"], "word": ["winword.exe"],
    "microsoft word": ["winword.exe"], "excel": ["excel.exe"], "powerpoint": ["powerpnt.exe"],
    "edge": ["msedge.exe"], "microsoft edge": ["msedge.exe"], "calculator": ["calculatorapp.exe", "calc.exe"],
    "notepad": ["notepad.exe"], "spotify": ["spotify.exe"], "whatsapp": ["whatsapp.exe", "whatsapp.root.exe"],
    "teams": ["ms-teams.exe", "teams.exe"], "vlc": ["vlc.exe"], "telegram": ["telegram.exe"],
    "zoom": ["zoom.exe"], "discord": ["discord.exe"], "obs": ["obs64.exe"], "firefox": ["firefox.exe"],
    "brave": ["brave.exe"], "davinci": ["resolve.exe"], "davinci resolve": ["resolve.exe"],
}
_NEVER_KILL = {
    "system", "csrss.exe", "winlogon.exe", "lsass.exe", "services.exe", "smss.exe", "wininit.exe",
    "svchost.exe", "dwm.exe", "explorer.exe", "python.exe", "pythonw.exe", "py.exe", "conhost.exe",
    "fontdrvhost.exe", "registry", "memcompression", "sihost.exe", "ctfmon.exe",
}


def _start_menu_dirs() -> list[Path]:
    dirs = []
    for env in ("ProgramData", "APPDATA"):
        base = os.environ.get(env)
        if base:
            dirs.append(Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    return dirs


def _find_shortcut(app_name: str) -> Path | None:
    target = _norm(app_name)
    exact, partial = [], []
    for d in _start_menu_dirs():
        if not d.exists():
            continue
        for lnk in list(d.rglob("*.lnk")) + list(d.rglob("*.url")):
            stem = _norm(lnk.stem)
            if "uninstall" in stem:
                continue
            if stem == target:
                exact.append(lnk)
            elif target and target in stem:
                partial.append(lnk)
    pool = exact or partial
    return min(pool, key=lambda p: len(p.stem)) if pool else None


def _find_store_app(app_name: str) -> str | None:
    """AppUserModelID of an installed Store/UWP app (Get-StartApps), or None."""
    try:
        res = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                    "Get-StartApps | ForEach-Object { $_.Name + '|' + $_.AppID }"],
                   capture_output=True, text=True, timeout=15, encoding="utf-8", errors="replace")
    except Exception as exc:
        logger.debug("Get-StartApps failed: %s", exc)
        return None
    target = _norm(app_name)
    best: tuple[int, str] | None = None
    for line in (getattr(res, "stdout", "") or "").splitlines():
        name, _, appid = line.partition("|")
        n = _norm(name)
        if not appid.strip() or not n:
            continue
        if n == target:
            return appid.strip()
        if target in n and (best is None or len(n) < best[0]):
            best = (len(n), appid.strip())
    return best[1] if best else None


def _open_app(app_name: str) -> dict:
    from app.voice.stt import normalize_stt_transcript

    display_name = normalize_stt_transcript(app_name).strip(" \t,.:;!?") or app_name.strip()
    low = re.sub(r"\s+", " ", display_name.lower()).strip()
    key = _APP_ALIASES.get(low)
    if key:
        try:
            from app.windows import launcher
            if key in getattr(launcher, "APP_ALLOWLIST", {}):
                launcher.open_application(key)
                return _ok(f"{display_name} ਖੋਲ੍ਹ ਦਿੱਤਾ।")
        except Exception as exc:
            logger.info("launcher.open_application(%s) failed: %s", key, exc)
        if key == "vscode":
            from app.windows import launcher

            exe = launcher._resolve_vscode_executable()
            if exe and (Path(exe).is_file() or shutil.which(exe)):
                _launch_focused(lambda: _popen([exe], shell=False), process_names=("code.exe",))
                return _ok("VS Code ਖੋਲ੍ਹ ਦਿੱਤਾ।")
            lnk = _find_shortcut("Visual Studio Code")
            if lnk is not None:
                _launch_focused(lambda: _startfile(str(lnk)), process_names=("code.exe",))
                return _ok(f"{lnk.stem} ਖੋਲ੍ਹ ਦਿੱਤਾ।")
    lnk = _find_shortcut(display_name)
    if lnk is not None:
        _launch_focused(lambda: _startfile(str(lnk)))
        return _ok(f"{lnk.stem} ਖੋਲ੍ਹ ਦਿੱਤਾ।")
    appid = _find_store_app(display_name)
    if appid:
        _launch_focused(lambda: _popen(["explorer.exe", f"shell:AppsFolder\\{appid}"], shell=False))
        return _ok(f"{display_name} ਖੋਲ੍ਹ ਦਿੱਤਾ।")
    exe = shutil.which(display_name) or shutil.which(display_name.replace(" ", "") + ".exe")
    if exe:
        _launch_focused(lambda: _popen([exe], shell=False))
        return _ok(f"{display_name} ਖੋਲ੍ਹ ਦਿੱਤਾ।")
    return _err(f"{display_name} laptop ਤੇ installed ਨਹੀਂ ਲੱਭੀ। Install ਕਰਨੀ ਹੈ ਤਾਂ ਦੱਸੋ।")


def _close_app(app_name: str) -> dict:
    try:
        import psutil
    except ImportError:
        return _err("Apps ਬੰਦ ਕਰਨ ਲਈ psutil ਨਹੀਂ ਹੈ।")
    low = app_name.lower().strip()
    names = {n.lower() for n in _PROCESS_NAMES.get(low, [])}
    target = _norm(low)
    me = os.getpid()
    killed: set[str] = set()
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            pname = (proc.info.get("name") or "").lower()
            if not pname or pname in _NEVER_KILL or proc.info.get("pid") == me:
                continue
            stem = _norm(pname[:-4] if pname.endswith(".exe") else pname)
            if pname in names or (not names and target and (stem == target or stem.startswith(target))):
                proc.terminate()
                killed.add(pname)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    if not killed:
        return _err(f"{app_name} ਚੱਲ ਨਹੀਂ ਰਹੀ ਸੀ।")
    return _ok(f"{app_name} ਬੰਦ ਕਰ ਦਿੱਤੀ।", processes=sorted(killed))


def _winget(args: list[str], timeout: int) -> tuple[int, str]:
    res = _run(["winget", *args], capture_output=True, text=True, timeout=timeout,
               encoding="utf-8", errors="replace")
    return getattr(res, "returncode", 1), (getattr(res, "stdout", "") or "") + (getattr(res, "stderr", "") or "")


def _winget_target(app: str) -> list[str]:
    app = app.strip()
    if re.fullmatch(r"[\w\-]+(?:\.[\w\-]+)+", app):  # looks like a winget id (Vendor.App)
        return ["--id", app, "-e"]
    return [app]


def manage_application(action: str, app_name: str, confirmed: bool = False) -> dict:
    action = (action or "").lower().strip()
    app_name = (app_name or "").strip()
    if not app_name:
        return _err("ਕਿਹੜੀ app? ਨਾਮ ਦੱਸੋ।")
    if action == "open":
        return _open_app(app_name)
    if action == "close":
        low = app_name.lower()
        if low in _SITE_DISPLAY and low != "whatsapp":
            return _close_website_tab(low)  # a website is a TAB, not an app
        said = getattr(_turn, "transcript", None)
        if low in _CHROME_APP_NAMES and said is not None:
            from app.ai.os_router import mentions_chrome, website_in
            if not mentions_chrome(said):
                site = website_in(said)
                if site:
                    return _close_website_tab(site)
                return _err("ਪੂਰਾ Chrome ਬੰਦ ਕਰਨਾ ਹੈ ਤਾਂ “Chrome ਬੰਦ ਕਰੋ” ਬੋਲੋ।")
        return _close_app(app_name)
    if action == "search":
        try:
            code, out = _winget(["search", app_name, "--accept-source-agreements"], timeout=45)
        except Exception as exc:
            return _err(f"winget search ਨਹੀਂ ਚੱਲਿਆ: {exc}")
        lines = [ln for ln in out.splitlines() if ln.strip() and not set(ln.strip()) <= set("-\\|/ ")]
        return _ok(f"winget ਤੇ {app_name} ਦੇ results।", results=lines[:8])
    if action in ("install", "uninstall"):
        if not confirmed:
            word = "install" if action == "install" else "uninstall"
            return _gate("manage_application", {"action": action, "app_name": app_name},
                         f"{word} {app_name} (winget)", f"ਮੈਂ {app_name} {word} ਕਰਨ ਲੱਗੀ ਆਂ।")
        if action == "install":
            argv = ["install", *_winget_target(app_name), "--silent",
                    "--accept-package-agreements", "--accept-source-agreements"]
        else:
            argv = ["uninstall", *_winget_target(app_name), "--silent"]

        def _job() -> None:
            try:
                code, out = _winget(argv, timeout=1800)
                ok = code == 0
            except Exception as exc:
                ok, out = False, str(exc)
            logger.info("winget %s %s -> ok=%s %s", action, app_name, ok, out[-300:])
            _announce(f"{app_name} {action} {'ਪੂਰੀ ਹੋ ਗਈ' if ok else 'ਨਹੀਂ ਹੋ ਸਕੀ'}।")

        _spawn_background(_job)
        return _ok(f"{app_name} {action} ਸ਼ੁਰੂ ਕਰ ਦਿੱਤੀ, ਪੂਰੀ ਹੋਣ ਤੇ ਦੱਸ ਦਿਆਂਗੀ।")
    return _err(f"App action '{action}' ਨਹੀਂ ਸਮਝੀ।")


def _recycle(path: Path) -> None:
    """Send to Recycle Bin (recoverable). Windows SHFileOperationW with FOF_ALLOWUNDO."""
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT),
                    ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
                    ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]

    FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 4, 16, 64, 1024
    op = SHFILEOPSTRUCTW(None, FO_DELETE, str(path) + "\0", None,
                         FOF_SILENT | FOF_NOCONFIRMATION | FOF_ALLOWUNDO | FOF_NOERRORUI, False, None, None)
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))  # type: ignore[attr-defined]
    if rc != 0:
        raise OSError(f"SHFileOperation error {rc}")


_recycle_fn: Callable[[Path], None] = _recycle


def _resolve_existing(text: str) -> Path | None:
    p = resolve_location(text)
    if p is not None and p.exists():
        return p
    found = search_path(text, [_home()]) if text else None
    return found


def file_operation(action: str, source: str, destination: str | None = None, confirmed: bool = False) -> dict:
    action = (action or "").lower().strip()
    if action in ("create_folder", "mkdir", "new_folder"):
        dest = resolve_location(source)
        if dest is None:
            base = resolve_location(destination) if destination else _known_folder_path("desktop")
            dest = (base or _home()) / source
        if _protected(dest):
            return _err("ਇਸ ਜਗ੍ਹਾ folder ਨਹੀਂ ਬਣਾ ਸਕਦੀ (system folder)।")
        dest.mkdir(parents=True, exist_ok=True)
        return _ok(f"{dest.name} folder ਬਣਾ ਦਿੱਤਾ।", path=str(dest))

    src = _resolve_existing(source)
    if src is None:
        return _err(f'"{source}" ਨਹੀਂ ਲੱਭਿਆ।')
    if _protected(src):
        return _err(f"{src} system/protected location ਹੈ, ਮੈਂ ਇਸਨੂੰ ਨਹੀਂ ਛੇੜ ਸਕਦੀ।")

    if action == "delete":
        if not confirmed:
            return _gate("file_operation", {"action": "delete", "source": str(src)},
                         f"Delete (Recycle Bin) {src}", f"ਮੈਂ {src.name} ਨੂੰ Recycle Bin ਵਿੱਚ ਭੇਜਣ ਲੱਗੀ ਆਂ।")
        _recycle_fn(src)
        return _ok(f"{src.name} Recycle Bin ਵਿੱਚ ਭੇਜ ਦਿੱਤਾ।")

    if action not in ("rename", "copy", "move"):
        return _err(f"File action '{action}' ਨਹੀਂ ਸਮਝੀ।")
    if not destination:
        return _err("ਕਿੱਥੇ? Destination ਜਾਂ ਨਵਾਂ ਨਾਮ ਦੱਸੋ।")
    if action == "rename":
        dest = src.with_name(Path(destination).name)
    else:
        d = resolve_location(destination)
        if d is None:
            return _err(f'"{destination}" location ਨਹੀਂ ਸਮਝੀ।')
        dest = d / src.name if d.is_dir() else d
    if dest.exists():
        return _err(f"{dest} ਪਹਿਲਾਂ ਹੀ ਮੌਜੂਦ ਹੈ, overwrite ਨਹੀਂ ਕਰਦੀ।")
    if _protected(dest.parent) and dest.parent.parent != dest.parent:
        return _err("Destination system folder ਹੈ।")
    if action == "copy":
        if src.is_dir():
            shutil.copytree(src, dest)
        else:
            shutil.copy2(src, dest)
        return _ok(f"{src.name} copy ਕਰ ਦਿੱਤਾ {dest.parent} ਵਿੱਚ।", path=str(dest))
    shutil.move(str(src), str(dest))
    verb = "rename" if action == "rename" else "move"
    return _ok(f"{src.name} {verb} ਕਰ ਦਿੱਤਾ: {dest}।", path=str(dest))


_SITES = {
    "youtube": "https://www.youtube.com/", "gmail": "https://mail.google.com/", "email": "https://mail.google.com/",
    "google": "https://www.google.com/", "facebook": "https://www.facebook.com/",
    "instagram": "https://www.instagram.com/", "whatsapp": "https://web.whatsapp.com/",
    "whatsapp web": "https://web.whatsapp.com/", "github": "https://github.com/",
    "linkedin": "https://www.linkedin.com/", "chatgpt": "https://chatgpt.com/",
    "google drive": "https://drive.google.com/", "drive": "https://drive.google.com/",
    "twitter": "https://x.com/", "x": "https://x.com/", "fiverr": "https://www.fiverr.com/",
    "netflix": "https://www.netflix.com/", "amazon": "https://www.amazon.in/", "maps": "https://maps.google.com/",
}


def _first_youtube_video(query: str) -> str | None:
    try:
        import requests
        html = requests.get("https://www.youtube.com/results?search_query=" + quote_plus(query),
                            headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"}, timeout=6).text
        m = re.search(r'"videoId":"([\w-]{11})"', html)
        return f"https://www.youtube.com/watch?v={m.group(1)}" if m else None
    except Exception as exc:
        logger.debug("youtube first video lookup failed: %s", exc)
        return None


_YOUTUBE_HOMEPAGE_TARGETS = {
    "youtube", "you tube", "yt", "youtube.com", "www.youtube.com",
    "https://youtube.com", "https://youtube.com/", "https://www.youtube.com", "https://www.youtube.com/",
}


_SITE_DISPLAY = {
    "youtube": "YouTube", "facebook": "Facebook", "instagram": "Instagram", "chatgpt": "ChatGPT",
    "gmail": "Gmail", "google": "Google", "github": "GitHub", "linkedin": "LinkedIn", "twitter": "Twitter",
    "whatsapp": "WhatsApp",
}
_CHROME_APP_NAMES = {"chrome", "google chrome", "chrome.exe", "browser", "chrome browser"}
# The user's words for the agent call running on this thread (website-vs-Chrome guard).
_turn = threading.local()


def _site_key(target: str) -> str:
    from app.ai.os_router import website_in
    low = (target or "").strip().lower()
    low = re.sub(r"^(?:https?://)?(?:www\.)?", "", low).split("/")[0]
    low = re.sub(r"\.(?:com|org|net|in|io|ai)$", "", low).strip()
    return low if low in _SITE_DISPLAY else (website_in(low) or low)


def _close_website_tab(target: str) -> dict:
    """Close ONE Chrome tab for the site (Ctrl+W). Never kills chrome.exe and
    never touches Cyber's own HUD tab."""
    from app.windows import launcher
    site = _site_key(target)
    if not site or site in _CHROME_APP_NAMES:
        return _err("ਕਿਹੜੀ website ਦਾ ਟੈਬ ਬੰਦ ਕਰਨਾ ਹੈ? ਪੂਰਾ Chrome ਬੰਦ ਕਰਨਾ ਹੈ ਤਾਂ “Chrome ਬੰਦ ਕਰੋ” ਬੋਲੋ।")
    name = _SITE_DISPLAY.get(site, target.strip())
    try:
        closed = launcher.close_website_tab(site)
    except Exception as exc:
        logger.warning("close_website_tab(%r) failed: %s", site, exc)
        return _err(f"{name} ਟੈਬ ਬੰਦ ਨਹੀਂ ਹੋ ਸਕਿਆ।")
    if not closed:
        return _err(f"{name} ਦਾ ਕੋਈ ਖੁੱਲ੍ਹਾ ਟੈਬ ਨਹੀਂ ਲੱਭਿਆ।")
    return _ok(f"{name} ਟੈਬ ਬੰਦ ਕਰ ਦਿੱਤਾ।", final=True)


def browser_control(action: str, target: str) -> dict:
    from app.windows import launcher
    action = (action or "").lower().strip()
    target = (target or "").strip()
    if not target:
        return _err("ਕੀ ਖੋਲ੍ਹਣਾ ਜਾਂ search ਕਰਨਾ?")
    cleaned_target = _strip_wake_words(target)
    if action in ("close_tab", "close_website", "close"):
        return _close_website_tab(cleaned_target or target)
    if action in ("open", "open_website", "open_url"):
        site_target = cleaned_target or target
        url = _SITES.get(site_target.lower())
        if url is None:
            url = site_target if re.match(r"^https?://", site_target, re.I) else (
                f"https://{site_target}" if "." in site_target and " " not in site_target else
                f"https://www.google.com/search?btnI=1&q={quote_plus(site_target)}")
        launcher.open_url(url)
        return _ok(f"Chrome ਵਿੱਚ {site_target} ਖੋਲ੍ਹ ਦਿੱਤਾ।", url=url)
    if action in ("google_search", "search", "search_google"):
        if not cleaned_target:
            return _err("ਕੀ search ਕਰਨਾ?")
        launcher.open_url("https://www.google.com/search?q=" + quote_plus(cleaned_target))
        return _ok(f'Google ਤੇ "{cleaned_target}" search ਕਰ ਦਿੱਤਾ।')
    if action in ("youtube_search", "search_youtube"):
        if not cleaned_target or cleaned_target.lower() in _YOUTUBE_HOMEPAGE_TARGETS:
            launcher.open_url("https://www.youtube.com/")
            return _ok("Chrome ਵਿੱਚ YouTube ਖੋਲ੍ਹ ਦਿੱਤਾ।", url="https://www.youtube.com/")
        launcher.open_url("https://www.youtube.com/results?search_query=" + quote_plus(cleaned_target))
        return _ok(f'YouTube ਤੇ "{cleaned_target}" ਲੱਭ ਦਿੱਤਾ।')
    if action in ("youtube_play", "play", "play_youtube"):
        if not cleaned_target or cleaned_target.lower() in _YOUTUBE_HOMEPAGE_TARGETS:
            launcher.open_url("https://www.youtube.com/")
            return _ok("Chrome ਵਿੱਚ YouTube ਖੋਲ੍ਹ ਦਿੱਤਾ।", url="https://www.youtube.com/")
        url = _first_youtube_video(cleaned_target) or "https://www.youtube.com/results?search_query=" + quote_plus(cleaned_target)
        launcher.open_url(url)
        return _ok(f'YouTube ਤੇ "{cleaned_target}" ਚਲਾ ਦਿੱਤਾ।', url=url)
    return _err(f"Browser action '{action}' ਨਹੀਂ ਸਮਝੀ।")


def _screenshot() -> dict:
    from app.vision.capture import capture_screen_jpeg
    data = capture_screen_jpeg()
    folder = (_known_folder_path("pictures") or _home()) / "Screenshots"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / time.strftime("CYBER_%Y%m%d_%H%M%S.jpg")
    path.write_bytes(data)
    return _ok("Screenshot ਲੈ ਲਿਆ, Pictures\\Screenshots ਵਿੱਚ save ਹੈ।", path=str(path))


_SYSTEM_LAUNCH = {
    "open_settings": ("ms-settings:", "Settings"),
    "task_manager": ("taskmgr.exe", "Task Manager"),
    "control_panel": ("control.exe", "Control Panel"),
    "recycle_bin": ("shell:RecycleBinFolder", "Recycle Bin"),
    "file_explorer": ("explorer.exe", "File Explorer"),
}


def system_control(action: str, value: Any = None, confirmed: bool = False) -> dict:
    from app.system import hardware
    action = (action or "").lower().strip()
    num = None
    try:
        num = int(float(value)) if value not in (None, "") else None
    except (TypeError, ValueError):
        num = None
    if action in ("volume_up", "volume_down"):
        v = hardware.change_volume((num or 10) * (1 if action == "volume_up" else -1))
        return _ok(f"Volume {v} percent ਕਰ ਦਿੱਤੀ।") if v is not None else _err("Volume control ਨਹੀਂ ਮਿਲਿਆ।")
    if action == "volume_set":
        v = hardware.set_volume(max(0, min(100, num if num is not None else 50)))
        return _ok(f"Volume {v} percent ਕਰ ਦਿੱਤੀ।") if v is not None else _err("Volume control ਨਹੀਂ ਮਿਲਿਆ।")
    if action in ("mute", "unmute"):
        hardware.set_mute(action == "mute")
        return _ok("ਆਵਾਜ਼ ਬੰਦ ਕਰ ਦਿੱਤੀ।" if action == "mute" else "ਆਵਾਜ਼ ਚਾਲੂ ਕਰ ਦਿੱਤੀ।")
    if action in ("brightness_up", "brightness_down"):
        b = hardware.change_brightness((num or 10) * (1 if action == "brightness_up" else -1))
        return _ok(f"Brightness {b} percent ਕਰ ਦਿੱਤੀ।") if b is not None else _err("Brightness control ਨਹੀਂ ਮਿਲਿਆ।")
    if action == "brightness_set":
        b = hardware.set_brightness(max(0, min(100, num if num is not None else 50)))
        return _ok(f"Brightness {b} percent ਕਰ ਦਿੱਤੀ।") if b is not None else _err("Brightness control ਨਹੀਂ ਮਿਲਿਆ।")
    if action == "screenshot":
        return _screenshot()
    if action == "lock":
        import ctypes
        ctypes.windll.user32.LockWorkStation()  # type: ignore[attr-defined]
        return _ok("Laptop lock ਕਰ ਦਿੱਤਾ।")
    if action in _SYSTEM_LAUNCH:
        target, label = _SYSTEM_LAUNCH[action]
        _launch_focused(lambda: _startfile(target))
        return _ok(f"{label} ਖੋਲ੍ਹ ਦਿੱਤਾ।")
    if action in ("shutdown", "restart"):
        if not confirmed:
            word = "band (shutdown)" if action == "shutdown" else "restart"
            return _gate("system_control", {"action": action}, f"{action} the laptop",
                         f"ਮੈਂ laptop {word} ਕਰਨ ਲੱਗੀ ਆਂ।")
        flag = "/s" if action == "shutdown" else "/r"
        _popen(["shutdown", flag, "/t", "10"], shell=False)
        return _ok(f"Laptop 10 second ਵਿੱਚ {action} ਹੋ ਰਿਹਾ।")
    return _err(f"System action '{action}' ਨਹੀਂ ਸਮਝੀ।")


def _pending_id() -> str | None:
    from app.security.confirmation import get_confirmation_store
    p = get_confirmation_store().get()
    return getattr(p, "id", None) if p is not None else None


def daily_briefing() -> dict:
    from app.google.briefing import daily_briefing as _brief
    return _ok(_brief(), final=True)


class _GroupMatch:
    def __init__(self, groups: dict):
        self._g = groups

    def groupdict(self) -> dict:
        return dict(self._g)

    def group(self, name):  # pragma: no cover - compatibility
        return self._g.get(name)


def draft_email(to: str, topic: str = "", body: str | None = None, subject: str | None = None) -> dict:
    from app.ai.commands import _handle_email_draft
    from app.ai.orchestrator import default_context
    before = _pending_id()
    msg = _handle_email_draft(
        _GroupMatch({"to": to, "topic": topic or "", "body": body or "", "subject": subject or ""}),
        default_context(),
    )
    after = _pending_id()
    return {"ok": True, "message": msg, "needs_confirmation": bool(after and after != before)}


_NO_DRAFT_MSG = "ਕੋਈ ਈਮੇਲ ਡਰਾਫਟ ਭੇਜਣ ਲਈ ਤਿਆਰ ਨਹੀਂ ਹੈ। ਪਹਿਲਾਂ ਦੱਸੋ ਕਿਸ ਨੂੰ ਭੇਜਣੀ ਹੈ ਅਤੇ ਕੀ ਲਿਖਣਾ ਹੈ।"


def _pending_email():
    from app.ai.orchestrator import is_pending_email
    from app.security.confirmation import get_confirmation_store
    p = get_confirmation_store().get()
    return p if is_pending_email(p) else None


def send_pending_email() -> dict:
    """Send the email draft the user already heard and approved."""
    pending = _pending_email()
    if pending is None:
        return _err(_NO_DRAFT_MSG)
    from app.ai.orchestrator import resolve_pending_confirmation
    res = resolve_pending_confirmation(True, expected_id=pending.id)
    if not res.ok:
        return _err(res.error or "ਈਮੇਲ ਨਹੀਂ ਗਈ।")
    return _ok(res.response, final=True)


def cancel_pending_email() -> dict:
    pending = _pending_email()
    if pending is None:
        return _err(_NO_DRAFT_MSG)
    from app.ai.orchestrator import resolve_pending_confirmation
    res = resolve_pending_confirmation(False, expected_id=pending.id)
    return _ok(res.response, final=True) if res.ok else _err(res.error)


def cyber_feature(request: str) -> dict:
    """Run Cyber's existing built-in features (Cyber Singh, Spotify, WhatsApp
    messages, notes, tasks, reminders, inbox, Telegram, ...) via the legacy
    command registry, using the user's own words."""
    from app.ai.orchestrator import execute_command
    low = (request or "").lower()
    if ("@" not in low and _pending_email() is None and any(w in low for w in _EMAIL_WORDS)
            and any(w in low for w in ("send", "bhej", "ਭੇਜ", "भेज", "ਸੈਂਡ"))):
        return _ok(_ASK_EMAIL_MSG, final=True)  # no draft yet -> ask, don't guess
    before = _pending_id()
    res = execute_command(request, use_agent=False)
    after = _pending_id()
    if not res.ok:
        return _err(res.error or "ਇਹ ਕੰਮ ਨਹੀਂ ਹੋ ਸਕਿਆ।")
    return {"ok": True, "message": res.response, "needs_confirmation": bool(after and after != before),
            "final": True}


TOOL_FUNCS: dict[str, Callable[..., dict]] = {
    "find_and_open_path": find_and_open_path,
    "list_directory": list_directory,
    "manage_application": manage_application,
    "file_operation": file_operation,
    "browser_control": browser_control,
    "system_control": system_control,
    "daily_briefing": daily_briefing,
    "draft_email": draft_email,
    "send_pending_email": send_pending_email,
    "cancel_pending_email": cancel_pending_email,
    "cyber_feature": cyber_feature,
}
_GATED_TOOLS = {"manage_application", "file_operation", "system_control"}


def execute_tool(name: str, args: dict | None, confirmed: bool = False) -> dict:
    """Run one tool by name. Never raises; returns {"ok", "message", ...}."""
    fn = TOOL_FUNCS.get(name)
    if fn is None:
        return _err(f"Unknown tool {name}.")
    kwargs = {k: v for k, v in dict(args or {}).items() if v is not None}
    if name in _GATED_TOOLS:
        kwargs["confirmed"] = confirmed
    try:
        result = fn(**kwargs)
    except TypeError as exc:
        return _err(f"Tool {name} ਗਲਤ arguments: {exc}")
    except Exception as exc:
        logger.exception("agent tool %s failed", name)
        return _err(f"{name} fail ਹੋ ਗਿਆ: {exc}")
    try:
        from app.core.database import log_activity
        log_activity("ai", f"Agent tool: {name}", str(kwargs)[:300])
    except Exception:
        pass
    return result


# --------------------------------------------------------------------------
# Gemini declarations + loop
# --------------------------------------------------------------------------
def _s(desc: str, enum: list[str] | None = None) -> dict:
    d: dict[str, Any] = {"type": "string", "description": desc}
    if enum:
        d["enum"] = enum
    return d


TOOL_DECLARATIONS: list[dict] = [
    {"name": "find_and_open_path",
     "description": "Find and open any folder or file on the laptop (any drive C:, D:, E: or user folders "
                    "Desktop/Downloads/Documents/Pictures/Music/Videos). Searches nested folders by name. "
                    "To just open a drive or known folder, pass it as query (e.g. 'D', 'Downloads').",
     "parameters": {"type": "object", "properties": {
         "query": _s("Folder/file name to open, e.g. 'Projects', 'resume.pdf', 'D', 'Downloads', or a full path."),
         "drive_or_root": _s("Optional place to search in: drive letter 'C'/'D'/'E', a known folder like "
                             "'Desktop', or a full path.")}, "required": ["query"]}},
    {"name": "list_directory",
     "description": "List what is inside a folder or drive, to find exact names before opening/changing.",
     "parameters": {"type": "object", "properties": {
         "path": _s("Drive letter ('D'), known folder ('Downloads') or full path.")}, "required": ["path"]}},
    {"name": "manage_application",
     "description": "Open or close any installed Windows app; search, install or uninstall apps with winget "
                    "(install/uninstall ask the user for voice confirmation automatically).",
     "parameters": {"type": "object", "properties": {
         "action": _s("What to do.", ["open", "close", "search", "install", "uninstall"]),
         "app_name": _s("App name in English, e.g. 'Microsoft Word', 'VLC', 'WhatsApp', 'Chrome', or a winget id "
                        "like 'VideoLAN.VLC'.")}, "required": ["action", "app_name"]}},
    {"name": "file_operation",
     "description": "Create folder, rename, copy, move or delete (to Recycle Bin, asks confirmation) files/folders.",
     "parameters": {"type": "object", "properties": {
         "action": _s("Operation.", ["create_folder", "rename", "copy", "move", "delete"]),
         "source": _s("Path or name of the file/folder (for create_folder: the new folder name or full path)."),
         "destination": _s("Target folder for copy/move, new name for rename, parent for create_folder.")},
         "required": ["action", "source"]}},
    {"name": "browser_control",
     "description": "Open a website, Google search, search/play on YouTube in the user's visible Chrome, or "
                    "close ONE website's tab (close_tab) without closing Chrome.",
     "parameters": {"type": "object", "properties": {
         "action": _s("Browser action.", ["open_website", "google_search", "youtube_search", "youtube_play",
                                          "close_tab"]),
         "target": _s("Site name/URL (youtube, gmail, instagram, example.com) or the search text.")},
         "required": ["action", "target"]}},
    {"name": "system_control",
     "description": "Volume, brightness, screenshot, lock, open Settings/Task Manager/Control Panel/Recycle Bin/"
                    "File Explorer, shutdown/restart (asks confirmation).",
     "parameters": {"type": "object", "properties": {
         "action": _s("System action.", ["volume_up", "volume_down", "volume_set", "mute", "unmute",
                                          "brightness_up", "brightness_down", "brightness_set", "screenshot",
                                          "lock", "open_settings", "task_manager", "control_panel",
                                          "recycle_bin", "file_explorer", "shutdown", "restart"]),
         "value": _s("Optional number (percent or step) for volume/brightness.")}, "required": ["action"]}},
    {"name": "daily_briefing",
     "description": "Speak the user's daily Punjabi briefing (unread emails, tasks, notes).",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "draft_email",
     "description": "Draft an email, read it out, and wait for the user's spoken yes before sending. Use the "
                    "conversation history: the recipient and the content may come in different turns. Also "
                    "call it again (with the full updated draft) when the user wants to change a pending draft.",
     "parameters": {"type": "object", "properties": {
         "to": _s("Recipient email address."),
         "topic": _s("What the email is about (Cyber writes the text)."),
         "body": _s("Exact email text when the user dictated it (e.g. 'Hi Manjot Singh'); used verbatim."),
         "subject": _s("Optional subject line.")},
         "required": ["to"]}},
    {"name": "send_pending_email",
     "description": "Send the email draft that is waiting for approval. Call this whenever a draft is pending "
                    "and the user confirms in any words (yes, haan, hanji, bhej do, send karo, email send karo, "
                    "or STT mishears like 'guess'/'jess'). Never open Gmail or a website to send an email.",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "cancel_pending_email",
     "description": "Cancel the pending email draft (user says no / nahi bhejni / cancel).",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "cyber_feature",
     "description": "Use Cyber's other built-in features with the user's own words: Cyber Singh episodes/studio, "
                    "Spotify, WhatsApp/Telegram messages, notes, tasks, reminders, inbox/unread emails, "
                    "focus mode, scheduler, screen recording, weather, battery, etc.",
     "parameters": {"type": "object", "properties": {
         "request": _s("The user's request, as they said it.")}, "required": ["request"]}},
]

SYSTEM_INSTRUCTION = f"""You are Cyber, a Punjabi voice assistant that controls the user's Windows 11 laptop.
The user speaks Punjabi (Gurmukhi or Roman), Hindi, English or a mix; speech-to-text can be garbled.
Understand the intent and use the tools to actually do it. You may call several tools in a row
(e.g. list_directory then find_and_open_path).
- 'D folder/D drive kholo' means open drive D:. 'C drive vich X folder kholo' -> find_and_open_path(query='X', drive_or_root='C').
- Websites always open in Chrome via browser_control. Apps via manage_application.
- Closing a website ("YouTube band karo", "YOUTUBE BAND KRO", "Facebook band karo", "close Instagram",
  "ChatGPT band karo") -> browser_control(action='close_tab', target='<site>'). That closes only that tab.
  NEVER use manage_application(close, Chrome) for a website; only when the user names Chrome itself
  ("Chrome band karo", "close Chrome").
- Your name is Cyber. NEVER treat "Cyber" (or any stray wake word like "Cyber" alone) as a search query.
  When the user says "Cyber YouTube kholo", "YouTube open karo", or "open YouTube" without a real search topic,
  call browser_control(action='open_website', target='youtube') — NEVER call youtube_search with "Cyber".
  Only keep "Cyber Singh" when the user specifically mentions "Cyber Singh".
- Treat STT mishears like "versus code" / "vs code" as "VS Code" -> manage_application(action='open', app_name='VS Code').
- Pass English names for folders/apps (ਡਾਊਨਲੋਡ -> Downloads, ਡਾਕੂਮੈਂਟ -> Documents, ਕਰੋਮ -> Chrome).
- Never claim something was done unless a tool returned ok=true.
- Email: use draft_email (recipient + topic, or the user's exact words as body). Recipient and text may
  arrive in separate turns; take them from the earlier conversation. To send a pending draft call
  send_pending_email; NEVER say an email is being sent in plain text, and never use browser_control,
  open_url or cyber_feature to send an email.
- Address the user only as Manjot (or Manjot ji), or not by name at all. Never call them Param.
- If the user is only chatting or asking a general question (no laptop action, no Cyber feature),
  call no tool and reply exactly {NO_ACTION_MARKER}.
After the tools run, reply in ONE short sentence of natural Punjabi written in Gurmukhi script (keep app/site
names in English) saying exactly what you did
(or what failed). No markdown."""


@dataclass
class AgentReply:
    ok: bool
    text: str
    tool_calls: list[tuple[str, dict, dict]] = field(default_factory=list)
    needs_confirmation: bool = False


def agent_enabled() -> bool:
    if os.environ.get("CYBER_GEMINI_AGENT", "1").strip() == "0":
        return False
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    try:
        from app.core.config import settings
        return bool((settings.gemini_api_key or "").strip())
    except Exception:
        return False


def _client():
    from app.ai.providers import _genai_client
    from app.core.config import settings
    return _genai_client(settings.gemini_api_key.strip())


def _models() -> list[str]:
    env_model = (os.environ.get("CYBER_AGENT_MODEL") or "").strip()
    if env_model:
        first = env_model
    else:
        try:
            from app.core.config import settings
            first = (getattr(settings, "gemini_model", "") or DEFAULT_AGENT_MODEL).strip()
        except Exception:
            first = DEFAULT_AGENT_MODEL
    return [first] + [m for m in FALLBACK_AGENT_MODELS if m != first]


_model_cooldown: dict[str, float] = {}


def _system_instruction() -> str:
    """Base instruction plus the persona/tone picked in the dashboard."""
    try:
        from app.core.assistant_profile import profile_prompt_suffix
        return SYSTEM_INSTRUCTION + profile_prompt_suffix()
    except Exception as exc:  # the profile is optional
        logger.debug("assistant profile unavailable: %s", exc)
        return SYSTEM_INSTRUCTION


def _generate(client, contents, model_list: list[str]):
    from google.genai import types as gt
    tools = [gt.Tool(function_declarations=[
        gt.FunctionDeclaration(name=d["name"], description=d["description"],
                               parameters_json_schema=d["parameters"]) for d in TOOL_DECLARATIONS])]
    last_exc: Exception | None = None
    now = time.monotonic()
    live = [m for m in model_list if _model_cooldown.get(m, 0) <= now] or model_list
    for model in live:
        cfg: dict[str, Any] = dict(
            system_instruction=_system_instruction(), tools=tools, max_output_tokens=400, temperature=0.2,
            automatic_function_calling=gt.AutomaticFunctionCallingConfig(disable=True),
            http_options=gt.HttpOptions(timeout=int(AGENT_TIMEOUT_SECONDS * 1000)),
        )
        if model.startswith("gemini-3"):
            cfg["thinking_config"] = gt.ThinkingConfig(thinking_level="minimal")
        elif model.startswith("gemini-2.5-flash"):
            cfg["thinking_config"] = gt.ThinkingConfig(thinking_budget=0)
        try:
            return client.models.generate_content(model=model, contents=contents,
                                                  config=gt.GenerateContentConfig(**cfg))
        except Exception as exc:
            code = getattr(exc, "code", None)
            logger.warning("agent model %s failed (%s): %s", model, code, str(exc)[:200])
            _model_cooldown[model] = time.monotonic() + (3600 if code == 404 else 60)
            last_exc = exc
            if code in (400, 401, 403):
                break
    raise last_exc or RuntimeError("no agent model available")


def _function_calls(resp) -> list:
    calls = getattr(resp, "function_calls", None)
    if calls:
        return list(calls)
    out = []
    for cand in getattr(resp, "candidates", None) or []:
        for part in getattr(getattr(cand, "content", None), "parts", None) or []:
            if getattr(part, "function_call", None):
                out.append(part.function_call)
    return out


def _resp_text(resp) -> str:
    try:
        return (resp.text or "").strip()
    except Exception:
        return ""


# Short rolling memory so multi-turn requests work ("X@gmail.com te" ... next
# turn: "likhna wa: Hi Manjot Singh"). (timestamp, role, text); role user|model.
_HISTORY: list[tuple[float, str, str]] = []
HISTORY_TURNS = 8
HISTORY_TTL_SECONDS = 180.0


def clear_history() -> None:
    _HISTORY.clear()


def _remember_turn(role: str, text: str) -> None:
    text = (text or "").strip()
    if not text:
        return
    _HISTORY.append((time.monotonic(), role, text[:1200]))
    del _HISTORY[:-HISTORY_TURNS]


def _history_contents(gt) -> list:
    now = time.monotonic()
    fresh = [(r, t) for ts, r, t in _HISTORY if now - ts <= HISTORY_TTL_SECONDS]
    return [gt.Content(role=r, parts=[gt.Part.from_text(text=t)]) for r, t in fresh]


def _pending_email_note() -> str:
    pending = _pending_email()
    if pending is None:
        return ""
    try:
        from app.google.drafting import get_draft_preview
        d = get_draft_preview(pending.id) or {}
    except Exception:
        d = {}
    return (
        "[Cyber context, not said by the user: an email draft is waiting for approval. "
        f"To: {d.get('to', '?')}. Subject: {d.get('subject', '?')}. Body: {d.get('body', '?')}. "
        "If the user approves or says send in any words -> call send_pending_email. "
        "If they want a change -> call draft_email again with to, subject and the full updated body. "
        "If they cancel -> call cancel_pending_email.]\n"
    )


_EMAIL_WORDS = ("ਈਮੇਲ", "ਮੇਲ", "email", "e-mail", "mail", "ईमेल", "मेल")
_SEND_CLAIMS = ("ਭੇਜ ਰਹੀ", "ਭੇਜ ਦਿੱਤੀ", "ਭੇਜ ਦਿਤੀ", "ਭੇਜੀ ਗਈ", "ਭੇਜ ਰਿਹਾ", "ਭੇਜ ਦਿੱਤਾ", "sending", "sent",
                "bhej rahi", "bhej ditti", "bhej diti", "भेज रही", "भेज दी", "भेज दिया")
_ASK_EMAIL_MSG = "ਈਮੇਲ ਕਿਸ ਨੂੰ ਭੇਜਣੀ ਹੈ ਅਤੇ ਉਸ ਵਿੱਚ ਕੀ ਲਿਖਣਾ ਹੈ? ਈਮੇਲ ਐਡਰੈੱਸ ਅਤੇ ਗੱਲ ਦੱਸੋ।"
_CONFIRM_EMAIL_MSG = "ਈਮੇਲ ਦਾ ਡਰਾਫਟ ਤਿਆਰ ਹੈ। ਭੇਜਣ ਲਈ “ਹਾਂ” ਜਾਂ “ਭੇਜ ਦਿਓ” ਬੋਲੋ, ਰੱਦ ਕਰਨ ਲਈ “ਨਹੀਂ” ਬੋਲੋ।"


def _claims_email_send(text: str) -> bool:
    low = (text or "").lower()
    return any(w in low for w in _EMAIL_WORDS) and any(c in low for c in _SEND_CLAIMS)


def run_agent(transcript: str, *, client=None, models: list[str] | None = None) -> AgentReply | None:
    """Let Gemini pick and run tools for `transcript`. Returns None when the agent
    is disabled/unavailable or the utterance is plain chat (caller falls back)."""
    transcript = _prepare_agent_transcript(transcript)
    if not transcript:
        return None
    if client is None:
        if not agent_enabled():
            return None
        try:
            client = _client()
        except Exception as exc:
            logger.info("agent client unavailable: %s", exc)
            return None
    from google.genai import types as gt

    history = _history_contents(gt)
    _remember_turn("user", transcript)
    _turn.transcript = transcript
    try:
        reply = _agent_loop(transcript, client, models, gt, history)
    finally:
        _turn.transcript = None
    if reply is not None:
        _remember_turn("model", reply.text)
    return reply


def _agent_loop(transcript: str, client, models, gt, history: list) -> AgentReply | None:
    contents: list[Any] = history + [
        gt.Content(role="user", parts=[gt.Part.from_text(text=_pending_email_note() + transcript)])]
    executed: list[tuple[str, dict, dict]] = []
    started = time.perf_counter()
    for _step in range(MAX_AGENT_STEPS):
        try:
            resp = _generate(client, contents, models or _models())
        except Exception as exc:
            logger.warning("Gemini agent unavailable, falling back to legacy commands: %s", exc)
            if executed:
                last = executed[-1][2]
                return AgentReply(ok=bool(last.get("ok")), text=last.get("message", ""), tool_calls=executed)
            return None
        calls = _function_calls(resp)
        if not calls:
            text = _resp_text(resp)
            if not executed and (not text or NO_ACTION_MARKER in text.upper()):
                return None
            if not executed and _claims_email_send(text):
                # Plain-text "ਮੈਂ ਈਮੇਲ ਭੇਜ ਰਹੀ ਹਾਂ" with no tool call is a lie: never
                # let it through. Ask for the confirm (or the missing details).
                logger.warning("agent claimed an email send without a tool: %r", text)
                return AgentReply(ok=True, text=_CONFIRM_EMAIL_MSG if _pending_email() else _ASK_EMAIL_MSG)
            if not text or NO_ACTION_MARKER in text.upper():
                text = executed[-1][2].get("message", "")
            ok = all(r.get("ok") for _, _, r in executed) if executed else True
            logger.info("agent %r -> %s in %.2fs", transcript, [c[0] for c in executed], time.perf_counter() - started)
            return AgentReply(ok=ok, text=text, tool_calls=executed)
        cand_content = resp.candidates[0].content if getattr(resp, "candidates", None) else None
        if cand_content is not None:
            contents.append(cand_content)
        parts = []
        for call in calls:
            name = getattr(call, "name", "") or ""
            args = dict(getattr(call, "args", None) or {})
            result = execute_tool(name, args)
            executed.append((name, args, result))
            logger.info("agent tool %s(%s) -> %s", name, args, result.get("message", "")[:120])
            if result.get("needs_confirmation"):
                return AgentReply(ok=True, text=result.get("message", ""), tool_calls=executed,
                                  needs_confirmation=True)
            if result.get("final"):
                return AgentReply(ok=bool(result.get("ok")), text=result.get("message", ""), tool_calls=executed)
            safe = {k: v for k, v in result.items() if isinstance(v, (str, int, float, bool, list, type(None)))}
            parts.append(gt.Part.from_function_response(name=name, response=safe))
        contents.append(gt.Content(role="user", parts=parts))
    last = executed[-1][2] if executed else {"ok": False, "message": "ਕੰਮ ਪੂਰਾ ਨਹੀਂ ਹੋ ਸਕਿਆ।"}
    return AgentReply(ok=bool(last.get("ok")), text=last.get("message", ""), tool_calls=executed)
