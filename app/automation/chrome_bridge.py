"""
Google Chrome Profile Bridge for NYRA.

Launches URLs specifically inside the user's real Google Chrome
with their authenticated profile (`--profile-directory="Default"`)
so that sessions (WhatsApp Web, Instagram, YouTube Studio, Gmail,
LinkedIn, GitHub, Fiverr, Vercel, Replit) open already logged in.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Optional

from app.core.logging_setup import get_logger

logger = get_logger("automation.chrome_bridge")

_CHROME_CANDIDATE_PATHS = [
    Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    Path(os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe")),
    Path(os.path.expandvars(r"%PROGRAMFILES%\Google\Chrome\Application\chrome.exe")),
    Path(os.path.expandvars(r"%PROGRAMFILES(X86)%\Google\Chrome\Application\chrome.exe")),
]

SOCIAL_SHORTCUTS: dict[str, str] = {
    "whatsapp": "https://web.whatsapp.com/",
    "instagram": "https://www.instagram.com/cyber_singh.official/",
    "instagram_canva": "https://www.instagram.com/canva_by_mr.writer/",
    "youtube_studio": "https://studio.youtube.com/",
    "youtube": "https://www.youtube.com/@cybersinghai",
    "gmail": "https://mail.google.com/",
    "linkedin": "https://www.linkedin.com/feed/",
    "github": "https://github.com/",
    "fiverr": "https://www.fiverr.com/",
    "vercel": "https://vercel.com/",
    "replit": "https://replit.com/",
    "x": "https://x.com/home",
    "twitter": "https://x.com/home",
    "pinterest": "https://www.pinterest.com/",
    "cybersingh": "https://cybersingh.in/",
}


def get_chrome_executable() -> Optional[Path]:
    """Finds the real google chrome.exe on this system."""
    for p in _CHROME_CANDIDATE_PATHS:
        if p.is_file():
            return p
    which_path = shutil.which("chrome") or shutil.which("chrome.exe")
    if which_path:
        p = Path(which_path)
        if p.is_file():
            return p
    return None


def launch_url_in_chrome(url: str, profile_directory: str = "Default") -> tuple[bool, str]:
    """
    Launches a URL specifically in Google Chrome with the user's default logged-in profile.
    Falls back to webbrowser.open(url) if Chrome binary is not detected.
    """
    chrome_path = get_chrome_executable()
    clean_url = (url or "").strip()
    if not clean_url:
        return False, "No URL provided."

    if not clean_url.startswith(("http://", "https://")):
        clean_url = f"https://{clean_url}"

    if chrome_path and chrome_path.is_file():
        try:
            logger.info("Launching %s in Chrome via profile '%s'", clean_url, profile_directory)
            subprocess.Popen([
                str(chrome_path),
                f"--profile-directory={profile_directory}",
                clean_url,
            ])
            return True, f"Google Chrome ਵਿੱਚ ਖੋਲ੍ਹ ਦਿੱਤਾ ਗਿਆ ਹੈ: {clean_url}"
        except Exception as exc:
            logger.warning("Failed to launch Chrome binary directly (%s); falling back to webbrowser: %s", chrome_path, exc)

    # Fallback to system default browser
    try:
        webbrowser.open(clean_url)
        return True, f"ਬ੍ਰਾਊਜ਼ਰ ਵਿੱਚ ਖੋਲ੍ਹ ਦਿੱਤਾ ਗਿਆ ਹੈ: {clean_url}"
    except Exception as exc:
        logger.error("Failed to open URL in browser: %s", exc)
        return False, f"ਬ੍ਰਾਊਜ਼ਰ ਖੋਲ੍ਹਣ ਵਿੱਚ ਸਮੱਸਿਆ ਆਈ: {exc}"


def open_whatsapp_web(phone: str | None = None, message: str | None = None) -> tuple[bool, str]:
    """Opens WhatsApp Web in Chrome, optionally directly to a chat and message."""
    base = "https://web.whatsapp.com/"
    if phone:
        digits = "".join(ch for ch in str(phone) if ch.isdigit())
        url = f"https://web.whatsapp.com/send?phone={digits}"
        if message:
            url += f"&text={urllib.parse.quote(message)}"
    else:
        url = base
    return launch_url_in_chrome(url)


def open_social_platform(name: str) -> tuple[bool, str]:
    """Opens an allowlisted social media or developer platform in Chrome."""
    key = (name or "").lower().replace(" ", "_")
    target_url = SOCIAL_SHORTCUTS.get(key)
    if not target_url:
        # Check partial
        for k, v in SOCIAL_SHORTCUTS.items():
            if key in k:
                target_url = v
                break
    if not target_url:
        target_url = f"https://{name}.com"
    return launch_url_in_chrome(target_url)
