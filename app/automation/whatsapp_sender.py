"""
WhatsApp Image, File & Message Sender for NYRA.

Provides seamless personal WhatsApp Web automation:
- Contacts mapping (data/contacts.json) with phone number normalization (e.g. prefixing 91 for 10-digit Indian numbers).
- Automatic resolution of 'ਇਹ ਇਮੇਜ' / 'this image' / 'this file' from DeepLaptopIndexer session state.
- Native Windows Clipboard file copying (`Set-Clipboard -Path '<file>'`) so pressing Ctrl+V in WhatsApp Web immediately pastes the image/file!
- Chrome profile launching via chrome_bridge.py so logged-in WhatsApp sessions open directly without needing QR code re-scan.
- Optional background keystroke helper (Ctrl+V) after chat load.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Optional

from app.automation.chrome_bridge import launch_url_in_chrome
from app.core.logging_setup import get_logger

logger = get_logger("automation.whatsapp_sender")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DATA_DIR = PROJECT_ROOT / "data"
CONTACTS_PATH = DATA_DIR / "contacts.json"

DEFAULT_CONTACTS = {
    "Param": "919876543210",
    "Manjot": "919876543210",
    "Self": "919876543210",
    "Home": "919876543210",
    "Client": "919876543210",
    "Team": "919876543210",
}

WORD_DIGIT_MAP = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
    "ਸਿਫਰ": "0", "ਇੱਕ": "1", "ਦੋ": "2", "ਤਿੰਨ": "3", "ਚਾਰ": "4",
    "ਪੰਜ": "5", "ਛੇ": "6", "ਸੱਤ": "7", "ਅੱਠ": "8", "ਨੌਂ": "9", "ਨੌ": "9",
    "शून्य": "0", "एक": "1", "दो": "2", "तीन": "3", "चार": "4",
    "पांच": "5", "छह": "6", "सात": "7", "आठ": "8", "नौ": "9",
}


def get_contacts() -> dict[str, str]:
    """Loads contacts dictionary from data/contacts.json, creating defaults if missing."""
    if not CONTACTS_PATH.exists():
        try:
            CONTACTS_PATH.parent.mkdir(parents=True, exist_ok=True)
            CONTACTS_PATH.write_text(json.dumps(DEFAULT_CONTACTS, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:
            logger.debug("Could not write default contacts.json: %s", exc)
            return dict(DEFAULT_CONTACTS)

    try:
        data = json.loads(CONTACTS_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items()}
    except Exception as exc:
        logger.warning("Failed to load contacts.json: %s; using defaults.", exc)
    return dict(DEFAULT_CONTACTS)


def save_contact(name: str, phone: str) -> dict[str, str]:
    """Adds or updates a contact in data/contacts.json."""
    contacts = get_contacts()
    clean_phone = normalize_phone_number(phone)
    contacts[name.strip()] = clean_phone
    try:
        CONTACTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        CONTACTS_PATH.write_text(json.dumps(contacts, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception as exc:
        logger.error("Failed to save contact %s: %s", name, exc)
    return contacts


def normalize_phone_number(raw: str) -> str:
    """
    Normalizes a spoken or typed phone number:
    - Replaces number words ("nine eight seven...") with digits
    - Strips spaces, dashes, parentheses, plus signs
    - If 10 digits, prepends Indian country code '91'
    """
    text = (raw or "").strip().lower()
    for word, digit in WORD_DIGIT_MAP.items():
        text = re.sub(rf"\b{word}\b", digit, text)

    digits = "".join(ch for ch in text if ch.isdigit())
    if len(digits) == 10:
        return f"91{digits}"
    return digits


def resolve_recipient_phone(name_or_number: str) -> tuple[str, str]:
    """
    Resolves recipient from contact book name or spoken phone number.
    Returns (clean_phone_number, display_name).
    """
    clean = (name_or_number or "").strip()
    contacts = get_contacts()

    # 1. Exact contact match
    for c_name, c_phone in contacts.items():
        if clean.lower() == c_name.lower():
            return normalize_phone_number(c_phone), c_name

    # 2. Substring contact match
    for c_name, c_phone in contacts.items():
        if clean.lower() in c_name.lower() or c_name.lower() in clean.lower():
            return normalize_phone_number(c_phone), c_name

    # 3. Direct phone number
    normalized = normalize_phone_number(clean)
    if normalized:
        return normalized, normalized

    return "", clean


def copy_file_to_windows_clipboard(file_path: str | Path) -> bool:
    """
    Copies a file to the Windows clipboard via PowerShell Set-Clipboard.
    This registers CF_HDROP format so WhatsApp Web, Explorer, Slack, etc.
    accept direct Ctrl+V pasting of the image/file!
    """
    p = Path(file_path).resolve()
    if not p.exists():
        logger.warning("File does not exist for clipboard copying: %s", p)
        return False

    cmd = f"Set-Clipboard -Path '{str(p)}'"
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0:
            logger.info("Successfully copied file to Windows clipboard: %s", p.name)
            return True
        logger.warning("PowerShell Set-Clipboard returned code %d: %s", res.returncode, res.stderr)
    except Exception as exc:
        logger.error("Error setting clipboard path for %s: %s", p, exc)
    return False


def send_whatsapp_media_or_message(
    target_phone_or_name: str,
    file_path: str | Path | None = None,
    message: str | None = None,
    auto_paste: bool = False,
) -> dict[str, Any]:
    """
    Main WhatsApp sender automation:
    1. Resolves recipient phone and name.
    2. Resolves file_path (if None or 'this', retrieves last_found_image / last_found_file from DeepLaptopIndexer).
    3. Copies file to Windows Clipboard (CF_HDROP).
    4. Opens WhatsApp Web chat directly in Google Chrome profile.
    5. Optionally triggers background Ctrl+V paste helper.
    """
    phone, recipient_label = resolve_recipient_phone(target_phone_or_name)
    if not phone:
        return {
            "ok": False,
            "message": f"ਮਾਫ਼ ਕਰਨਾ, '{target_phone_or_name}' ਲਈ ਕੋਈ ਵੈਲਿਡ ਫ਼ੋਨ ਨੰਬਰ ਜਾਂ ਕਾਂਟੈਕਟ ਨਹੀਂ ਮਿਲਿਆ।",
            "phone": "",
            "recipient": recipient_label,
        }

    # Resolve file if requested
    actual_file_path: Optional[Path] = None
    from app.files.deep_indexer import get_deep_indexer
    indexer = get_deep_indexer()

    if file_path is None or str(file_path).strip().lower() in ("this", "this image", "this file", "ਇਹ ਇਮੇਜ", "ਇਹ ਫਾਈਲ", "eh image", "eh file"):
        # Check last found image first, then file
        last_img = indexer.get_last_found_image()
        last_file = indexer.get_last_found_file()
        target_info = last_img or last_file
        if target_info and target_info.get("path"):
            cand = Path(target_info["path"])
            if cand.exists():
                actual_file_path = cand
    elif file_path:
        cand = Path(str(file_path).strip().strip('"\'')).resolve()
        if cand.exists():
            actual_file_path = cand
        else:
            # Search indexer for the filename
            results = indexer.search(str(file_path), limit=3)
            if results:
                top_p = Path(results[0]["full_path"])
                if top_p.exists():
                    actual_file_path = top_p

    # Copy to clipboard if file found
    clipboard_ok = False
    if actual_file_path:
        clipboard_ok = copy_file_to_windows_clipboard(actual_file_path)

    # Build WhatsApp Web URL
    base_url = f"https://web.whatsapp.com/send?phone={phone}"
    if message:
        base_url += f"&text={urllib.parse.quote(message)}"

    # Launch in Chrome
    chrome_ok, chrome_msg = launch_url_in_chrome(base_url)

    # Optional auto-paste thread
    if auto_paste and actual_file_path:
        def _delayed_paste():
            try:
                time.sleep(7.0)  # Wait for WhatsApp Web to load chat DOM
                import pyautogui
                pyautogui.hotkey("ctrl", "v")
            except Exception as exc:
                logger.debug("Auto-paste keystroke helper skipped: %s", exc)
        t = threading.Thread(target=_delayed_paste, daemon=True)
        t.start()

    # Build spoken Punjabi response
    if actual_file_path and clipboard_ok:
        punjabi_msg = (
            f"ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, '{actual_file_path.name}' ਇਮੇਜ ਕਲਿੱਪਬੋਰਡ 'ਤੇ ਕਾਪੀ ਕਰ ਲਈ ਹੈ "
            f"ਅਤੇ WhatsApp Web ({recipient_label}) ਖੋਲ੍ਹ ਦਿੱਤਾ ਗਿਆ ਹੈ। "
            f"ਤੁਸੀਂ ਸਿੱਧਾ Ctrl+V ਦਬਾ ਕੇ ਫ਼ੋਟੋ ਭੇਜ ਸਕਦੇ ਹੋ!"
        )
    elif actual_file_path and not clipboard_ok:
        punjabi_msg = (
            f"WhatsApp Web ({recipient_label}) ਖੋਲ੍ਹ ਦਿੱਤਾ ਗਿਆ ਹੈ, ਪਰ ਫ਼ਾਈਲ ਕਲਿੱਪਬੋਰਡ 'ਤੇ ਕਾਪੀ ਨਹੀਂ ਹੋ ਸਕੀ: {actual_file_path.name}"
        )
    elif message:
        punjabi_msg = f"ਹਾਂਜੀ, {recipient_label} ਲਈ WhatsApp Web ਮੈਸੇਜ ਨਾਲ ਖੋਲ੍ਹ ਦਿੱਤਾ ਗਿਆ ਹੈ।"
    else:
        punjabi_msg = f"ਹਾਂਜੀ, {recipient_label} ਨਾਲ WhatsApp Web ਚੈਟ ਖੋਲ੍ਹ ਦਿੱਤੀ ਗਈ ਹੈ।"

    return {
        "ok": True,
        "phone": phone,
        "recipient": recipient_label,
        "file_path": str(actual_file_path) if actual_file_path else None,
        "file_name": actual_file_path.name if actual_file_path else None,
        "clipboard_copied": clipboard_ok,
        "chrome_opened": chrome_ok,
        "url": base_url,
        "message": punjabi_msg,
    }
