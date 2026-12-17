"""
Social Media Upload Assistant & Post Publisher for Cyber.

Handles 1-click & voice-driven social post uploads for:
- Instagram (https://www.instagram.com/)
- YouTube Studio (https://studio.youtube.com/)
- LinkedIn (https://www.linkedin.com/feed/)
- X / Twitter (https://x.com/compose/post)
- Pinterest (https://www.pinterest.com/pin-builder/)

Workflow:
1. Copies caption, script, and hashtags to Windows Clipboard (Ctrl+V).
2. Opens local drafts/media folder in Windows Explorer for drag-and-drop.
3. Launches the target platform's composer/uploader in the default browser.
4. Speaks aloud in Gurmukhi Punjabi via TTS.
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import webbrowser
from pathlib import Path
from typing import Any

from app.core.config import PROJECT_ROOT
from app.core.logging_setup import get_logger

logger = get_logger("agents.social_publisher")

DRAFTS_DIR = PROJECT_ROOT / "data" / "social_team" / "drafts"

PLATFORM_URLS: dict[str, str] = {
    "instagram": "https://www.instagram.com/",
    "youtube": "https://studio.youtube.com/",
    "linkedin": "https://www.linkedin.com/feed/",
    "twitter": "https://x.com/compose/post",
    "x": "https://x.com/compose/post",
    "pinterest": "https://www.pinterest.com/pin-builder/",
}

PLATFORM_NAMES_PUNJABI: dict[str, str] = {
    "instagram": "ਇੰਸਟਾਗ੍ਰਾਮ (Instagram)",
    "youtube": "ਯੂਟਿਊਬ ਸਟੂਡੀਓ (YouTube Studio)",
    "linkedin": "ਲਿੰਕਡਇਨ (LinkedIn)",
    "twitter": "ਟਵਿੱਟਰ / X",
    "x": "ਟਵਿੱਟਰ / X",
    "pinterest": "ਪਿਨਟਰੈਸਟ (Pinterest)",
}


def set_windows_clipboard(text: str) -> bool:
    """
    Sets text on the Windows Clipboard using fast in-process 64-bit ctypes
    with fallback to PowerShell Set-Clipboard.
    """
    if not text:
        return False
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        kernel32.GlobalAlloc.restype = ctypes.c_void_p
        kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
        user32.OpenClipboard.argtypes = [ctypes.c_void_p]

        if not user32.OpenClipboard(None):
            raise OSError("Could not open clipboard")
        user32.EmptyClipboard()
        encoded = text.encode("utf-16le") + b"\x00\x00"
        h_mem = kernel32.GlobalAlloc(0x0042, len(encoded))  # GMEM_MOVEABLE | GMEM_ZEROINIT
        if not h_mem:
            user32.CloseClipboard()
            raise OSError("GlobalAlloc failed")
        p_mem = kernel32.GlobalLock(h_mem)
        ctypes.memmove(p_mem, encoded, len(encoded))
        kernel32.GlobalUnlock(h_mem)
        user32.SetClipboardData(13, h_mem)  # 13 = CF_UNICODETEXT
        user32.CloseClipboard()
        logger.info("Windows clipboard updated successfully via ctypes.")
        return True
    except Exception as exc:
        logger.debug("ctypes clipboard error (%s); falling back to powershell", exc)
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-Command", "$input | Set-Clipboard"],
                input=text,
                encoding="utf-8",
                timeout=3,
                check=False,
            )
            return True
        except Exception as p_exc:
            logger.warning("PowerShell clipboard failed: %s", p_exc)
            return False


class SocialMediaPublisher:
    """Orchestrates clipboard copy, folder opening, browser launch, and TTS narration."""

    def __init__(self, drafts_dir: Path | None = None) -> None:
        self.drafts_dir = drafts_dir or DRAFTS_DIR
        self.drafts_dir.mkdir(parents=True, exist_ok=True)

    def prepare_post_upload(
        self,
        platform: str = "instagram",
        draft_id: str | None = None,
        caption: str | None = None,
        open_folder: bool = True,
        open_browser_url: bool = True,
    ) -> dict[str, Any]:
        """
        Prepares a post for immediate upload:
        - Copies text/caption to clipboard
        - Opens media folder in Windows Explorer
        - Opens target upload URL in browser
        """
        p_key = (platform or "instagram").strip().lower()
        if p_key in ("insta", "ig", "instagram"):
            p_key = "instagram"
        elif p_key in ("yt", "youtube"):
            p_key = "youtube"
        elif p_key in ("in", "linkedin"):
            p_key = "linkedin"
        elif p_key in ("tweet", "twitter", "x"):
            p_key = "x"
        elif p_key in ("pin", "pinterest"):
            p_key = "pinterest"

        target_url = PLATFORM_URLS.get(p_key, "https://www.instagram.com/")
        punjabi_name = PLATFORM_NAMES_PUNJABI.get(p_key, p_key.title())

        # 1. Resolve text to copy
        copied_text = ""
        if caption and caption.strip():
            copied_text = caption.strip()
        else:
            copied_text = self._extract_draft_text(p_key, draft_id)

        if not copied_text:
            copied_text = (
                "Cyber Singh - The Future of AI & Digital Storytelling.\n\n"
                "Visit: https://cybersingh.in\n"
                "Instagram: @cyber_singh.official\n\n"
                "#CyberSingh #AIAgent #FutureTech #DigitalCreator #AIStorytelling"
            )

        # 2. Copy to clipboard
        clip_ok = set_windows_clipboard(copied_text)

        # 3. Open local media/drafts folder in Windows Explorer
        folder_opened = False
        folder_path = str(self.drafts_dir)
        if open_folder:
            try:
                # Open drafts directory so user can drag image/video
                if self.drafts_dir.exists():
                    os.startfile(str(self.drafts_dir))
                    folder_opened = True
            except Exception as exc:
                logger.warning("Could not open drafts folder: %s", exc)

        # 4. Open upload URL in default browser
        browser_opened = False
        if open_browser_url:
            try:
                webbrowser.open(target_url)
                browser_opened = True
            except Exception as exc:
                logger.warning("Could not open browser URL %s: %s", target_url, exc)

        # 5. Build Gurmukhi Punjabi spoken message
        spoken_message = (
            f"ਕੈਪਸ਼ਨ ਅਤੇ ਹੈਸ਼ਟੈਗ ਕਲਿੱਪਬੋਰਡ 'ਤੇ ਕਾਪੀ ਹੋ ਗਏ ਹਨ (Ctrl+V ਦਬਾਓ)। "
            f"ਮੀਡੀਆ ਫ਼ੋਲਡਰ ਅਤੇ {punjabi_name} ਅਪਲੋਡ ਪੇਜ ਖੋਲ੍ਹ ਦਿੱਤਾ ਗਿਆ ਹੈ — ਹੁਣ ਤੁਸੀਂ ਫ਼ਾਈਲ ਅਪਲੋਡ ਕਰਕੇ ਪੋਸਟ ਪਾ ਸਕਦੇ ਹੋ!"
        )

        return {
            "ok": True,
            "platform": p_key,
            "url": target_url,
            "copied_text": copied_text,
            "clipboard_copied": clip_ok,
            "folder_opened": folder_opened,
            "folder_path": folder_path,
            "browser_opened": browser_opened,
            "message": spoken_message,
        }

    upload_post = prepare_post_upload

    def _extract_draft_text(self, platform: str, draft_id: str | None = None) -> str:
        """Finds caption from social team state or latest markdown draft on disk."""
        try:
            from app.agents.social_team import get_social_agent_team
            team = get_social_agent_team()
            state = team.get_state()
            queue = state.get("approval_queue", [])

            # Match by id or take latest
            target_item = None
            if draft_id:
                for it in queue:
                    if str(it.get("id")) == str(draft_id):
                        target_item = it
                        break
            if not target_item and queue:
                target_item = queue[0]

            if target_item:
                if platform == "instagram":
                    return (
                        target_item.get("instagram_caption")
                        or target_item.get("reel_script_30s")
                        or target_item.get("hook")
                        or ""
                    )
                if platform == "linkedin":
                    return target_item.get("linkedin_post") or target_item.get("hook") or ""
                if platform == "youtube":
                    script = target_item.get("reel_script_30s", "")
                    hook = target_item.get("hook", "")
                    return f"{hook}\n\n{script}\n\nSubscribe to Cyber Singh: https://cybersingh.in"
                if platform in ("x", "twitter"):
                    hook = target_item.get("hook", "")
                    post = target_item.get("linkedin_post", "")
                    return (hook + "\n\n" + post)[:280]
                if platform == "pinterest":
                    return target_item.get("instagram_caption") or target_item.get("visual_prompt", "")
        except Exception as exc:
            logger.debug("Could not extract from state queue: %s", exc)

        # Fallback to reading disk markdown drafts
        try:
            draft_files = sorted(self.drafts_dir.glob("*.md"), key=os.path.getmtime, reverse=True)
            if draft_files:
                text = draft_files[0].read_text(encoding="utf-8", errors="ignore")
                # Remove yaml frontmatter if present
                if text.startswith("---"):
                    parts = text.split("---", 2)
                    if len(parts) >= 3:
                        text = parts[2].strip()
                return text[:800]
        except Exception as exc:
            logger.debug("Could not read disk draft: %s", exc)

        return ""


# Singleton
_PUBLISHER: SocialMediaPublisher | None = None


def get_social_publisher() -> SocialMediaPublisher:
    global _PUBLISHER
    if _PUBLISHER is None:
        _PUBLISHER = SocialMediaPublisher()
    return _PUBLISHER
