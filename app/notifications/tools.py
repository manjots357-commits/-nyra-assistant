"""
Phase 9/10: local desktop notifications for the CYBER SINGH EPISODES
workflow.

LOCAL ONLY -- no external service, no network call, no credentials
anywhere in this module. Uses Windows' own classic system-tray balloon
notification API (Shell_NotifyIcon) via pywin32, which is already a
hard dependency of this project (see requirements.txt) -- no new
package is needed.

Never a security bypass: notify() only ever displays text the caller
already has -- it cannot execute anything, open a file, or navigate
anywhere. A notification failure (no display attached, pywin32
unavailable, running headless, ...) is always caught and logged, never
raised up to break whatever workflow step triggered it -- see notify().
"""
from __future__ import annotations

import time
import uuid

from app.core.logging_setup import get_logger

logger = get_logger("notifications.tools")


class NotificationError(Exception):
    """A notification could not be displayed. Callers are not required
    to handle this -- notify() itself already catches everything and
    returns False instead of raising, by design (see notify())."""


# The fixed set of episode-workflow events this module recognizes,
# matching the master workflow's pipeline stages exactly (see
# app/core/episodes.py::STATE_NOTIFICATION_EVENTS for which state
# transitions fire which of these automatically). notify() accepts any
# other string too -- it's just used as the title verbatim -- this list
# exists so callers have a canonical, typo-proof name to reach for.
EPISODE_EVENTS = (
    "episode_analysis_complete",
    "scene_breakdown_complete",
    "image_prompts_ready",
    "images_generated",
    "image_qc_complete",
    "videos_generated",
    "video_qc_complete",
    "davinci_edit_ready",
    "sound_color_complete",
    "thumbnail_ready",
    "caption_ready",
    "mp4_export_complete",
    "episode_ready_to_upload",
    "upload_started",
    "upload_completed",
    "upload_failed",
)

_EVENT_TITLES: dict[str, str] = {
    "episode_analysis_complete": "Episode analysis complete",
    "scene_breakdown_complete": "Scene breakdown complete",
    "image_prompts_ready": "Image prompts ready",
    "images_generated": "Images generated",
    "image_qc_complete": "Image quality check complete",
    "videos_generated": "Videos generated",
    "video_qc_complete": "Video quality check complete",
    "davinci_edit_ready": "DaVinci edit ready",
    "sound_color_complete": "Sound and color complete",
    "thumbnail_ready": "Thumbnail ready",
    "caption_ready": "Caption ready",
    "mp4_export_complete": "MP4 export complete",
    "episode_ready_to_upload": "Episode ready to upload",
    "upload_started": "Upload started",
    "upload_completed": "Upload completed",
    "upload_failed": "Upload failed",
}

# How long the balloon stays visible, milliseconds. Windows treats this
# as a maximum/hint (modern versions may show it for a fixed system
# duration instead), never a guarantee.
_BALLOON_TIMEOUT_MS = 10_000


def notify(event: str, detail: str = "") -> bool:
    """
    Show a local Windows notification for `event` (one of
    EPISODE_EVENTS, or any other short string -- used as-is as the
    title if not recognized). Returns True if a notification was
    actually shown, False if it silently couldn't be (no display,
    pywin32 missing, running in a session with no desktop, ...) --
    NEVER raises, so a notification failure can never break the
    workflow step that triggered it.
    """
    title = _EVENT_TITLES.get(event, event)
    try:
        _show_balloon(title, detail or title)
        logger.info("Notification shown: %s -- %s", title, detail)
        return True
    except Exception as exc:
        logger.warning("Could not show notification %r: %s", title, exc)
        return False


def _show_balloon(title: str, message: str) -> None:
    """
    The one place this module touches the real Windows notification
    API -- a hidden message-only window plus a transient tray icon,
    torn down immediately after the balloon is queued. Tests fake this
    function directly rather than mocking win32 internals -- see
    tests/test_phase10.py.
    """
    import win32api
    import win32con
    import win32gui

    wc = win32gui.WNDCLASS()
    wc.hInstance = win32api.GetModuleHandle(None)
    wc.lpszClassName = f"CyberAINotify_{uuid.uuid4().hex[:8]}"
    wc.lpfnWndProc = {}
    class_atom = win32gui.RegisterClass(wc)
    hwnd = win32gui.CreateWindow(
        class_atom, "CyberAINotifyWindow", 0, 0, 0, 0, 0, 0, 0, wc.hInstance, None
    )
    try:
        hicon = win32gui.LoadIcon(0, win32con.IDI_APPLICATION)
        flags = win32gui.NIF_ICON | win32gui.NIF_MESSAGE | win32gui.NIF_TIP | win32gui.NIF_INFO
        nid = (hwnd, 0, flags, win32con.WM_USER + 20, hicon, "CYBER AI", message, _BALLOON_TIMEOUT_MS, title)
        win32gui.Shell_NotifyIcon(win32gui.NIM_ADD, nid)
        # Give the shell a moment to register the balloon before the
        # tray icon (and its window) are torn down.
        time.sleep(0.1)
    finally:
        try:
            win32gui.Shell_NotifyIcon(win32gui.NIM_DELETE, (hwnd, 0))
        except Exception:
            pass
        win32gui.DestroyWindow(hwnd)
