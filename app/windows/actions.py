"""
Cyber Phase 4: Typed Computer Action Abstraction Layer

Defines typed actions, parameters, permission levels, validation,
and truthful execution results for safe Windows PC control.
Arbitrary shell/script execution is strictly prohibited.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from app.core.logging_setup import get_logger
from app.security.permissions import PermissionLevel

logger = get_logger("windows.actions")


class ComputerActionType(str, Enum):
    OPEN_APP = "OPEN_APP"
    CLOSE_APP = "CLOSE_APP"
    OPEN_FOLDER = "OPEN_FOLDER"
    OPEN_FILE = "OPEN_FILE"
    OPEN_URL = "OPEN_URL"
    FOCUS_APP = "FOCUS_APP"
    SYSTEM_STATUS = "SYSTEM_STATUS"
    BROWSER_ACTION = "BROWSER_ACTION"


@dataclass
class ComputerAction:
    action_type: ComputerActionType
    target: str
    parameters: dict[str, Any] = field(default_factory=dict)
    permission_level: PermissionLevel = PermissionLevel.SAFE
    description: str = ""


@dataclass
class ComputerActionResult:
    ok: bool
    action_type: ComputerActionType
    target: str
    message: str
    detail: dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "action_type": self.action_type.value if hasattr(self.action_type, "value") else str(self.action_type),
            "target": self.target,
            "message": self.message,
            "detail": self.detail,
            "error": self.error,
        }


class ComputerActionExecutor:
    """
    Executes typed ComputerAction instances safely by routing to
    explicitly allowlisted existing launchers and tools.
    Never executes arbitrary commands or raw strings.
    """

    def __init__(self) -> None:
        self._last_action: Optional[ComputerActionResult] = None
        self._history: list[ComputerActionResult] = []

    def get_last_action(self) -> Optional[ComputerActionResult]:
        return self._last_action

    def get_history(self) -> list[ComputerActionResult]:
        return list(self._history)

    def _record_result(self, res: ComputerActionResult) -> ComputerActionResult:
        self._last_action = res
        self._history.append(res)
        if len(self._history) > 50:
            self._history.pop(0)
        return res

    def validate_action(self, action: ComputerAction) -> tuple[bool, str]:
        """
        Validates target against strict allowlists before execution.
        Returns (is_valid, error_reason).
        """
        from app.windows.launcher import APP_ALLOWLIST
        from app.browser.tools import BROWSER_SITE_ALLOWLIST, _allowed_domains, _registrable_domain
        import urllib.parse

        target = (action.target or "").strip().lower()

        if action.action_type in (ComputerActionType.OPEN_APP, ComputerActionType.CLOSE_APP, ComputerActionType.FOCUS_APP):
            if target not in APP_ALLOWLIST:
                return False, f"Application '{action.target}' is not in the approved application allowlist."
            return True, ""

        if action.action_type == ComputerActionType.OPEN_URL:
            # Check site key or allowlisted domain
            if target in BROWSER_SITE_ALLOWLIST:
                return True, ""
            # Check if domain in allowlist
            host = urllib.parse.urlparse(target if "://" in target else f"https://{target}").netloc
            reg_domain = _registrable_domain(host)
            if reg_domain in _allowed_domains():
                return True, ""
            return False, f"URL or site '{action.target}' is not in the approved browser allowlist."

        if action.action_type in (ComputerActionType.OPEN_FOLDER, ComputerActionType.OPEN_FILE):
            from app.files.tools import _approved_folders
            approved = _approved_folders()
            location = action.parameters.get("location", target).strip().lower()
            if location not in approved and location not in ("cyber_singh", "project", "cyber", "downloads", "desktop", "documents"):
                return False, f"Folder location '{location}' is not in approved folders list."
            return True, ""

        if action.action_type == ComputerActionType.SYSTEM_STATUS:
            return True, ""

        if action.action_type == ComputerActionType.BROWSER_ACTION:
            sub = (action.parameters.get("sub_action") or action.parameters.get("action") or target).strip().lower()
            if sub in ("navigate", "goto", "new_tab"):
                u = action.parameters.get("url") or action.parameters.get("target") or action.target
                if u and u not in ("blank", "new_tab", "tab"):
                    if u in BROWSER_SITE_ALLOWLIST:
                        return True, ""
                    host = urllib.parse.urlparse(u if "://" in u else f"https://{u}").netloc
                    reg_domain = _registrable_domain(host)
                    if reg_domain in _allowed_domains():
                        return True, ""
                    return False, f"URL or site '{u}' is not in the approved browser allowlist."
            if sub in ("fill", "safe_fill"):
                sel = (action.parameters.get("selector") or "").lower()
                if any(k in sel for k in ("password", "pass", "pwd", "otp", "pin", "cvv", "card", "token", "secret")):
                    return False, "Sensitive input fields like passwords, OTPs, or credit cards cannot be automated."
            if sub in ("click", "safe_click"):
                txt = (action.parameters.get("text") or "").lower()
                sel = (action.parameters.get("selector") or "").lower()
                if any(k in (txt + " " + sel) for k in ("delete account", "buy now", "confirm purchase", "pay now", "checkout")):
                    return False, "Sensitive actions like purchases or account deletions cannot be automated."
            return True, ""

        return False, f"Unknown action type: {action.action_type}"

    def execute(self, action: ComputerAction) -> ComputerActionResult:
        """
        Executes the validated computer action truthfully.
        Returns ComputerActionResult with explicit success/failure message.
        """
        is_valid, reason = self.validate_action(action)
        if not is_valid:
            return self._record_result(
                ComputerActionResult(
                    ok=False,
                    action_type=action.action_type,
                    target=action.target,
                    message=reason,
                    error="ValidationFailed",
                )
            )
        res = self._execute_internal(action)
        return self._record_result(res)

    def _execute_internal(self, action: ComputerAction) -> ComputerActionResult:
        valid, reason = self.validate_action(action)
        if not valid:
            logger.warning("Computer action rejected: %s", reason)
            return ComputerActionResult(
                ok=False,
                action_type=action.action_type,
                target=action.target,
                message=f"Eh action allow nahi hai: {reason}",
                error=reason,
            )

        target = action.target.strip().lower()

        # 1. OPEN_APP
        if action.action_type == ComputerActionType.OPEN_APP:
            from app.windows.launcher import launch_application_verified, open_application, is_app_running
            try:
                res = launch_application_verified(target)
                outcome = res.get("outcome", "")
                if outcome == "already_running":
                    return ComputerActionResult(
                        ok=True,
                        action_type=action.action_type,
                        target=action.target,
                        message=f"{action.target.capitalize()} pehla hi open hai.",
                        detail=res,
                    )
                elif outcome in ("launched_verified", "launched_unverified"):
                    return ComputerActionResult(
                        ok=True,
                        action_type=action.action_type,
                        target=action.target,
                        message=f"{action.target.capitalize()} open ho gaya.",
                        detail=res,
                    )
                else:
                    err = res.get("error", "Launch failed")
                    return ComputerActionResult(
                        ok=False,
                        action_type=action.action_type,
                        target=action.target,
                        message=f"{action.target.capitalize()} open nahi ho sakya: {err}",
                        detail=res,
                        error=err,
                    )
            except Exception as exc:
                return ComputerActionResult(
                    ok=False,
                    action_type=action.action_type,
                    target=action.target,
                    message=f"{action.target.capitalize()} open nahi ho sakya.",
                    error=str(exc),
                )

        # 2. CLOSE_APP
        if action.action_type == ComputerActionType.CLOSE_APP:
            from app.windows.launcher import close_application, is_app_running
            if not is_app_running(target):
                return ComputerActionResult(
                    ok=True,
                    action_type=action.action_type,
                    target=action.target,
                    message=f"{action.target.capitalize()} pehla hi band hai.",
                    detail={"outcome": "not_running"},
                )
            closed = close_application(target)
            if closed:
                return ComputerActionResult(
                    ok=True,
                    action_type=action.action_type,
                    target=action.target,
                    message=f"{action.target.capitalize()} band ho gaya.",
                    detail={"outcome": "closed"},
                )
            else:
                return ComputerActionResult(
                    ok=False,
                    action_type=action.action_type,
                    target=action.target,
                    message=f"{action.target.capitalize()} close nahi ho sakya.",
                    error="Process termination failed",
                )

        # 3. FOCUS_APP
        if action.action_type == ComputerActionType.FOCUS_APP:
            from app.windows.launcher import focus_application, is_app_running
            if not is_app_running(target):
                return ComputerActionResult(
                    ok=False,
                    action_type=action.action_type,
                    target=action.target,
                    message=f"{action.target.capitalize()} open nahi hai.",
                    error="App not running",
                )
            focused = focus_application(target)
            if focused:
                return ComputerActionResult(
                    ok=True,
                    action_type=action.action_type,
                    target=action.target,
                    message=f"{action.target.capitalize()} screen te le aandi hai.",
                    detail={"outcome": "focused"},
                )
            else:
                return ComputerActionResult(
                    ok=False,
                    action_type=action.action_type,
                    target=action.target,
                    message=f"{action.target.capitalize()} di window focus nahi ho saki.",
                    error="Window not found or could not focus",
                )

        # 4. OPEN_FOLDER
        if action.action_type == ComputerActionType.OPEN_FOLDER:
            from app.windows.launcher import open_folder, downloads_path
            from app.files.tools import _approved_folders
            try:
                approved = _approved_folders()
                if target == "downloads":
                    fpath = downloads_path()
                elif target in ("cyber_singh", "cybersingh"):
                    from app.image.references import reference_root
                    fpath = str(reference_root())
                elif target in ("project", "cyber"):
                    from app.core.config import PROJECT_ROOT
                    fpath = str(PROJECT_ROOT)
                elif target in approved:
                    fpath = str(approved[target])
                else:
                    return ComputerActionResult(
                        ok=False,
                        action_type=action.action_type,
                        target=action.target,
                        message=f"Folder '{action.target}' approved folders vich nahi mili.",
                        error="Folder not approved",
                    )
                open_folder(fpath)
                return ComputerActionResult(
                    ok=True,
                    action_type=action.action_type,
                    target=action.target,
                    message=f"{action.target.capitalize()} folder open ho gaya.",
                    detail={"path": fpath},
                )
            except Exception as exc:
                return ComputerActionResult(
                    ok=False,
                    action_type=action.action_type,
                    target=action.target,
                    message=f"{action.target.capitalize()} folder open nahi ho sakya.",
                    error=str(exc),
                )

        # 5. OPEN_FILE
        if action.action_type == ComputerActionType.OPEN_FILE:
            from app.files.tools import resolve_safe_path
            location = action.parameters.get("location", "downloads")
            filename = action.parameters.get("filename", action.target)
            try:
                resolved = resolve_safe_path(location, filename)
                if not resolved.exists() or not resolved.is_file():
                    return ComputerActionResult(
                        ok=False,
                        action_type=action.action_type,
                        target=action.target,
                        message=f"File '{filename}' location '{location}' vich nahi mili.",
                        error="File not found",
                    )
                import sys
                if sys.platform.startswith("win"):
                    os.startfile(str(resolved))
                else:
                    import subprocess
                    subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(resolved)])
                return ComputerActionResult(
                    ok=True,
                    action_type=action.action_type,
                    target=action.target,
                    message=f"File '{filename}' open ho gayi.",
                    detail={"path": str(resolved)},
                )
            except Exception as exc:
                return ComputerActionResult(
                    ok=False,
                    action_type=action.action_type,
                    target=action.target,
                    message=f"File open nahi ho saki: {exc}",
                    error=str(exc),
                )

        # 6. OPEN_URL
        if action.action_type == ComputerActionType.OPEN_URL:
            from app.windows.launcher import open_url, launch_youtube_verified
            from app.browser.tools import BROWSER_SITE_ALLOWLIST, resolve_allowed_url
            try:
                if target == "youtube":
                    res = launch_youtube_verified()
                    return ComputerActionResult(
                        ok=True,
                        action_type=action.action_type,
                        target="youtube",
                        message="YouTube open ho gaya.",
                        detail=res,
                    )
                url = BROWSER_SITE_ALLOWLIST.get(target) or resolve_allowed_url(target)
                open_url(url)
                return ComputerActionResult(
                    ok=True,
                    action_type=action.action_type,
                    target=action.target,
                    message=f"{action.target.capitalize()} open ho gaya.",
                    detail={"url": url},
                )
            except Exception as exc:
                return ComputerActionResult(
                    ok=False,
                    action_type=action.action_type,
                    target=action.target,
                    message=f"{action.target.capitalize()} open nahi ho sakya: {exc}",
                    error=str(exc),
                )

        # 7. SYSTEM_STATUS
        if action.action_type == ComputerActionType.SYSTEM_STATUS:
            from app.core.system_status import get_system_status
            from app.windows.launcher import get_active_window_title
            try:
                st = get_system_status()
                active_win = get_active_window_title()
                st["active_window"] = active_win

                cpu = st.get("cpu_percent", 0)
                ram = st.get("ram_percent", 0)
                disk = st.get("disk_percent", 0)
                bat = st.get("battery")
                bat_str = f"te battery {bat['percent']} percent hai" if bat else ""

                msg = f"System status: CPU {cpu} percent, memory {ram} percent, disk {disk} percent use ho rahi hai {bat_str}. Current window: {active_win}."
                return ComputerActionResult(
                    ok=True,
                    action_type=action.action_type,
                    target="system",
                    message=msg,
                    detail=st,
                )
            except Exception as exc:
                return ComputerActionResult(
                    ok=False,
                    action_type=action.action_type,
                    target="system",
                    message=f"System status check nahi ho sakya: {exc}",
                    error=str(exc),
                )

        # 8. BROWSER_ACTION
        if action.action_type == ComputerActionType.BROWSER_ACTION:
            from app.browser.tools import (
                open_browser, close_browser, navigate, search, read_page,
                get_page_info, browser_go_back, browser_go_forward,
                browser_open_new_tab, browser_switch_to_tab,
                browser_close_current_tab, browser_list_all_tabs,
                browser_safe_click_element, browser_safe_fill_field,
                browser_get_session_status
            )
            sub = (action.parameters.get("sub_action") or action.parameters.get("action") or action.target).strip().lower()
            try:
                if sub in ("open", "start", "launch"):
                    open_browser()
                    return ComputerActionResult(
                        ok=True, action_type=action.action_type, target="browser",
                        message="Automated browser open ho gaya.",
                        detail=browser_get_session_status(),
                    )
                elif sub in ("close", "quit", "exit"):
                    close_browser()
                    return ComputerActionResult(
                        ok=True, action_type=action.action_type, target="browser",
                        message="Automated browser close ho gaya.",
                        detail=browser_get_session_status(),
                    )
                elif sub in ("navigate", "goto"):
                    dest = action.parameters.get("url") or action.target
                    res_url = navigate(dest)
                    return ComputerActionResult(
                        ok=True, action_type=action.action_type, target=dest,
                        message=f"{dest.capitalize()} open ho gaya.",
                        detail={"url": res_url},
                    )
                elif sub in ("search", "find"):
                    q = action.parameters.get("query") or action.target
                    eng = action.parameters.get("engine", "google")
                    res_url = search(q, engine=eng)
                    return ComputerActionResult(
                        ok=True, action_type=action.action_type, target=q,
                        message=f"Browser vich '{q}' search ho gaya.",
                        detail={"query": q, "engine": eng, "url": res_url},
                    )
                elif sub in ("read", "read_page"):
                    content = read_page()
                    return ComputerActionResult(
                        ok=True, action_type=action.action_type, target="page",
                        message=content,
                        detail={"length": len(content)},
                    )
                elif sub in ("info", "page_info", "current_page"):
                    info = get_page_info()
                    title = info.get("title", "Unknown")
                    url = info.get("url", "Unknown")
                    return ComputerActionResult(
                        ok=True, action_type=action.action_type, target="info",
                        message=f"Current page: {title} ({url}).",
                        detail=info,
                    )
                elif sub in ("back", "go_back"):
                    ok = browser_go_back()
                    return ComputerActionResult(
                        ok=ok, action_type=action.action_type, target="back",
                        message="Browser piche chala gaya." if ok else "Piche jan lai koi page nahi hai.",
                        detail={"history_back": ok},
                    )
                elif sub in ("forward", "go_forward"):
                    ok = browser_go_forward()
                    return ComputerActionResult(
                        ok=ok, action_type=action.action_type, target="forward",
                        message="Browser agge chala gaya." if ok else "Agge jan lai koi page nahi hai.",
                        detail={"history_forward": ok},
                    )
                elif sub in ("new_tab", "open_tab"):
                    u = action.parameters.get("url")
                    tab_info = browser_open_new_tab(u)
                    return ComputerActionResult(
                        ok=True, action_type=action.action_type, target="tab",
                        message=f"Nava tab {tab_info['index'] + 1} open ho gaya.",
                        detail=tab_info,
                    )
                elif sub in ("switch_tab", "select_tab"):
                    idx = int(action.parameters.get("index", 0))
                    tab_info = browser_switch_to_tab(idx)
                    return ComputerActionResult(
                        ok=True, action_type=action.action_type, target=str(idx),
                        message=f"Tab {idx + 1} te switch ho gaya: {tab_info.get('title', '')}.",
                        detail=tab_info,
                    )
                elif sub in ("close_tab",):
                    idx = action.parameters.get("index")
                    res = browser_close_current_tab(int(idx) if idx is not None else None)
                    return ComputerActionResult(
                        ok=True, action_type=action.action_type, target="tab",
                        message="Tab close ho gaya.",
                        detail=res,
                    )
                elif sub in ("list_tabs", "tabs"):
                    tabs = browser_list_all_tabs()
                    msg = f"Currently {len(tabs)} tabs open ne." if tabs else "Koi tab open nahi hai."
                    return ComputerActionResult(
                        ok=True, action_type=action.action_type, target="tabs",
                        message=msg,
                        detail={"tabs": tabs, "count": len(tabs)},
                    )
                elif sub in ("click", "safe_click"):
                    sel = action.parameters.get("selector")
                    txt = action.parameters.get("text")
                    res = browser_safe_click_element(selector=sel, text=txt)
                    return ComputerActionResult(
                        ok=True, action_type=action.action_type, target=str(sel or txt),
                        message="Element click ho gaya.",
                        detail=res,
                    )
                elif sub in ("fill", "safe_fill"):
                    sel = action.parameters.get("selector", "")
                    val = action.parameters.get("value", "")
                    res = browser_safe_fill_field(selector=sel, value=val)
                    return ComputerActionResult(
                        ok=True, action_type=action.action_type, target=sel,
                        message="Field fill ho gaya.",
                        detail=res,
                    )
                elif sub in ("status", "session_status"):
                    stat = browser_get_session_status()
                    return ComputerActionResult(
                        ok=True, action_type=action.action_type, target="session",
                        message=f"Browser session status: {stat['status']}.",
                        detail=stat,
                    )
                else:
                    return ComputerActionResult(
                        ok=False, action_type=action.action_type, target=sub,
                        message=f"Unsupported browser action: {sub}",
                        error="Unknown sub_action",
                    )
            except Exception as exc:
                return ComputerActionResult(
                    ok=False, action_type=action.action_type, target=action.target,
                    message=f"Browser action '{sub}' fail ho gaya: {exc}",
                    error=str(exc),
                )

        return ComputerActionResult(
            ok=False,
            action_type=action.action_type,
            target=action.target,
            message="Unsupported action.",
            error="Not implemented",
        )


_EXECUTOR = ComputerActionExecutor()


def get_action_executor() -> ComputerActionExecutor:
    return _EXECUTOR
