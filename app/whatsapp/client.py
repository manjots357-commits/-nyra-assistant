"""
WhatsApp integration for Cyber via WhatsApp Business Cloud API.

Uses the official Meta WhatsApp Business API (free tier: 1000 conversations/month).
Requires a Meta Business account and WhatsApp Business API setup.

Setup:
  1. Go to https://developers.facebook.com → Create App → Business type
  2. Add WhatsApp product → Get WhatsApp Business Account ID
  3. Generate a permanent access token (System User token recommended)
  4. Set in .env:
       WHATSAPP_ACCESS_TOKEN=<your-token>
       WHATSAPP_PHONE_ID=<your-phone-number-id>
       WHATSAPP_BUSINESS_ID=<your-business-account-id>
  5. Register your phone number and verify it

Features:
  - Send text messages
  - Send template messages
  - Check message status
  - Read incoming messages (via webhook, separate setup)

All user-facing strings are in Punjabi (Majha dialect).

NOTE: For personal WhatsApp (non-business), you can also use the
WhatsApp Web approach via pywhatkit, but the official API is more
reliable and doesn't require WhatsApp Web to be open.
"""
from __future__ import annotations

import json
import urllib.request
import urllib.parse
from typing import Optional

from app.core.config import settings
from app.core.logging_setup import get_logger

logger = get_logger("whatsapp.client")

WHATSAPP_API = "https://graph.facebook.com/v18.0"


class WhatsAppError(Exception):
    """Raised when a WhatsApp API call fails."""
    pass


# ---------------------------------------------------------------------------
# Configuration checks
# ---------------------------------------------------------------------------

def is_configured() -> bool:
    """True when WhatsApp API credentials are present in .env."""
    token = (getattr(settings, "whatsapp_access_token", "") or "").strip()
    phone_id = (getattr(settings, "whatsapp_phone_id", "") or "").strip()
    return bool(token and phone_id)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _whatsapp_request(
    endpoint: str,
    method: str = "GET",
    body: Optional[dict] = None,
) -> dict:
    """
    Make an authenticated request to the WhatsApp Business API.
    Returns the parsed JSON response.
    """
    token = (getattr(settings, "whatsapp_access_token", "") or "").strip()
    if not token:
        raise WhatsAppError(
            "WhatsApp access token set nai hoya. .env vich WHATSAPP_ACCESS_TOKEN paa deyi."
        )

    url = f"{WHATSAPP_API}{endpoint}"

    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            if not raw:
                return {}
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        error_body = exc.read().decode("utf-8", errors="replace")
        logger.error("WhatsApp API %s %s -> %s: %s", method, endpoint, exc.code, error_body)
        raise WhatsAppError(f"WhatsApp API error ({exc.code}): {error_body}") from exc
    except Exception as exc:
        raise WhatsAppError(f"WhatsApp request fail: {exc}") from exc


def _normalize_phone(phone: str) -> str:
    """
    Normalize phone number to international format (no + prefix).
    E.g. "+91 86991 51586" → "918699151586"
    """
    # Remove spaces, dashes, parentheses
    cleaned = phone.replace(" ", "").replace("-", "").replace("(", "").replace(")", "")
    # Remove leading +
    if cleaned.startswith("+"):
        cleaned = cleaned[1:]
    # Indian trunk prefix: "0" + 10-digit mobile (11 digits) -> 91 + mobile.
    # (Was checking len == 10, so "08699151586" was never converted.)
    if cleaned.startswith("0") and len(cleaned) == 11:
        cleaned = "91" + cleaned[1:]
    # If 10 digits, assume Indian
    if len(cleaned) == 10 and cleaned[0] in "6789":
        cleaned = "91" + cleaned
    return cleaned


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def send_message(to: str, message: str) -> str:
    """
    Send a text message via WhatsApp Business API.

    Args:
        to: Phone number (any format, will be normalized)
        message: Text message to send

    Returns Punjabi confirmation string.
    """
    if not is_configured():
        return (
            "WhatsApp set nai hoya. .env vich WHATSAPP_ACCESS_TOKEN te "
            "WHATSAPP_PHONE_ID paa deyi."
        )

    phone_id = (getattr(settings, "whatsapp_phone_id", "") or "").strip()
    to_number = _normalize_phone(to)

    body = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to_number,
        "type": "text",
        "text": {"preview_url": False, "body": message},
    }

    result = _whatsapp_request(
        f"/{phone_id}/messages",
        method="POST",
        body=body,
    )

    msg_id = ""
    messages = result.get("messages", [])
    if messages:
        msg_id = messages[0].get("id", "")

    return f"WhatsApp message bhej ditta {to} nu! (ID: {msg_id[:12]}...)"


def send_template_message(
    to: str,
    template_name: str = "hello_world",
    language_code: str = "en_US",
) -> str:
    """
    Send a template message (approved templates only).
    Useful for initiating conversations (24-hour window rule).

    Returns Punjabi confirmation.
    """
    if not is_configured():
        return "WhatsApp set nai hoya."

    phone_id = (getattr(settings, "whatsapp_phone_id", "") or "").strip()
    to_number = _normalize_phone(to)

    body = {
        "messaging_product": "whatsapp",
        "to": to_number,
        "type": "template",
        "template": {
            "name": template_name,
            "language": {"code": language_code},
        },
    }

    result = _whatsapp_request(
        f"/{phone_id}/messages",
        method="POST",
        body=body,
    )

    return f"WhatsApp template '{template_name}' bhej ditta {to} nu!"


def get_status() -> str:
    """
    Check WhatsApp Business API status/configuration.
    Returns Punjabi status string.
    """
    if not is_configured():
        return (
            "WhatsApp set nai hoya. .env vich eh values chahidiyan:\n"
            "  WHATSAPP_ACCESS_TOKEN=<token>\n"
            "  WHATSAPP_PHONE_ID=<phone-number-id>\n\n"
            "Meta Developer Console to lao: https://developers.facebook.com"
        )

    phone_id = (getattr(settings, "whatsapp_phone_id", "") or "").strip()

    try:
        # Check phone number status
        result = _whatsapp_request(f"/{phone_id}")
        display_number = result.get("display_phone_number", "unknown")
        quality = result.get("quality_rating", "unknown")
        status = result.get("verified_name", "Not verified")

        return (
            f"WhatsApp Business connected aa!\n"
            f"  Phone: {display_number}\n"
            f"  Name: {status}\n"
            f"  Quality: {quality}"
        )
    except WhatsAppError:
        return "WhatsApp configured aa par API check fail ho gayi. Token verify karo."


def send_message_pywhatkit(to: str, message: str) -> str:
    """
    Fallback: Send WhatsApp message via pywhatkit (opens WhatsApp Web).
    Requires WhatsApp Web to be logged in on the default browser.

    This is the FREE alternative that doesn't need Business API.
    """
    try:
        import pywhatkit
    except ImportError:
        return (
            "pywhatkit install nai hoya. Terminal vich chalao:\n"
            "  pip install pywhatkit\n"
            "Te WhatsApp Web te login hona chahida."
        )

    to_number = to.strip()
    if not to_number.startswith("+"):
        to_number = "+91" + _normalize_phone(to_number)
        if not to_number.startswith("+"):
            to_number = "+" + to_number

    try:
        # sendwhatmsg_instantly sends right away (needs WhatsApp Web open)
        pywhatkit.sendwhatmsg_instantly(to_number, message, wait_time=15, tab_close=True)
        return f"WhatsApp message bhej ditta {to} nu (WhatsApp Web raahi)!"
    except Exception as exc:
        return f"WhatsApp message nai bhej hoyi: {exc}"
