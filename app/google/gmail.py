"""
Cyber Gmail integration — read, search, and send emails by voice.

Uses the Gmail REST API directly (no google-api-python-client needed)
with the OAuth2 token from app/google/auth.py.

Voice commands:
  - "email padh" / "inbox check kar" → list recent unread emails
  - "email bhej <to> <subject>" → compose and send
  - "email search <query>" → search inbox

Security:
  - Only the user's own Gmail account (authorized via OAuth).
  - No passwords, no credentials sent anywhere except Google's API.
  - All email content is summarized, never forwarded to Telegram or
    spoken in full (privacy).
"""
from __future__ import annotations

import base64
import json
import urllib.request
import urllib.parse
from email.mime.text import MIMEText
from typing import Optional

from app.core.logging_setup import get_logger

logger = get_logger("google.gmail")

GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"


class GmailError(Exception):
    """Raised when a Gmail API call fails."""
    pass


def _gmail_request(
    endpoint: str,
    access_token: str,
    method: str = "GET",
    body: Optional[bytes] = None,
    content_type: str = "application/json",
) -> dict:
    """Make an authenticated request to Gmail API."""
    url = f"{GMAIL_API}/{endpoint}"
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": content_type,
        },
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        error_body = exc.read().decode() if exc.fp else str(exc)
        logger.warning("Gmail API error %s: %s", exc.code, error_body)
        raise GmailError(f"Gmail API error ({exc.code}): {error_body}") from exc
    except Exception as exc:
        raise GmailError(f"Gmail request fail ho gyi: {exc}") from exc


def list_inbox(max_results: int = 5) -> str:
    """
    List recent unread emails from inbox.
    Returns a Punjabi-formatted summary string.
    """
    from app.google.auth import get_valid_token, GoogleAuthError

    try:
        token = get_valid_token()
    except GoogleAuthError as exc:
        return str(exc)

    try:
        params = urllib.parse.urlencode({
            "maxResults": max_results,
            "labelIds": "INBOX",
            "q": "is:unread",
        })
        result = _gmail_request(f"messages?{params}", token)

        messages = result.get("messages", [])
        if not messages:
            return "Inbox vich koi nayi unread email nai aa Sir."

        lines = [f"Tuhade inbox vich {len(messages)} nayi email(s) ne:\n"]

        for i, msg_stub in enumerate(messages[:max_results], 1):
            msg = _gmail_request(
                f"messages/{msg_stub['id']}?format=metadata"
                "&metadataHeaders=From&metadataHeaders=Subject&metadataHeaders=Date",
                token,
            )
            headers = {
                h["name"].lower(): h["value"]
                for h in msg.get("payload", {}).get("headers", [])
            }
            sender = headers.get("from", "Unknown")
            subject = headers.get("subject", "(No subject)")
            # Trim sender to just name if possible
            if "<" in sender:
                sender = sender.split("<")[0].strip().strip('"')
            lines.append(f"{i}. {sender} — {subject}")

        return "\n".join(lines)

    except GmailError as exc:
        return f"Inbox check nai ho saki: {exc}"
    except Exception as exc:
        logger.warning("Gmail list_inbox failed: %s", exc)
        return "Email check karn vich masla aa gya Sir. Fer try karo."


def read_email(message_id: str) -> str:
    """
    Read a specific email by ID.
    Returns a Punjabi-formatted summary (not full body for privacy).
    """
    from app.google.auth import get_valid_token, GoogleAuthError

    try:
        token = get_valid_token()
    except GoogleAuthError as exc:
        return str(exc)

    try:
        msg = _gmail_request(f"messages/{message_id}?format=full", token)
        headers = {
            h["name"].lower(): h["value"]
            for h in msg.get("payload", {}).get("headers", [])
        }
        sender = headers.get("from", "Unknown")
        subject = headers.get("subject", "(No subject)")
        date = headers.get("date", "Unknown date")
        snippet = msg.get("snippet", "")

        return (
            f"Email Details:\n"
            f"From: {sender}\n"
            f"Subject: {subject}\n"
            f"Date: {date}\n"
            f"Preview: {snippet}"
        )
    except GmailError as exc:
        return f"Email padh nai saki: {exc}"


def search_emails(query: str, max_results: int = 5) -> str:
    """
    Search emails by query string.
    Returns a Punjabi-formatted summary.
    """
    from app.google.auth import get_valid_token, GoogleAuthError

    try:
        token = get_valid_token()
    except GoogleAuthError as exc:
        return str(exc)

    try:
        params = urllib.parse.urlencode({
            "maxResults": max_results,
            "q": query,
        })
        result = _gmail_request(f"messages?{params}", token)

        messages = result.get("messages", [])
        if not messages:
            return f"'{query}' naal koi email nai mili Sir."

        lines = [f"'{query}' naal {len(messages)} email(s) miliyan:\n"]

        for i, msg_stub in enumerate(messages[:max_results], 1):
            msg = _gmail_request(
                f"messages/{msg_stub['id']}?format=metadata"
                "&metadataHeaders=From&metadataHeaders=Subject",
                token,
            )
            headers = {
                h["name"].lower(): h["value"]
                for h in msg.get("payload", {}).get("headers", [])
            }
            sender = headers.get("from", "Unknown")
            subject = headers.get("subject", "(No subject)")
            if "<" in sender:
                sender = sender.split("<")[0].strip().strip('"')
            lines.append(f"{i}. {sender} — {subject}")

        return "\n".join(lines)

    except GmailError as exc:
        return f"Email search fail ho gyi: {exc}"
    except Exception as exc:
        logger.warning("Gmail search failed: %s", exc)
        return "Email search vich masla aa gya Sir."


def send_email(to: str, subject: str, body: str) -> str:
    """
    Send an email.
    Returns a Punjabi success/error message.
    """
    from app.google.auth import get_valid_token, GoogleAuthError

    try:
        token = get_valid_token()
    except GoogleAuthError as exc:
        return str(exc)

    try:
        message = MIMEText(body)
        message["to"] = to
        message["subject"] = subject
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode()

        payload = json.dumps({"raw": raw}).encode()
        result = _gmail_request("messages/send", token, method="POST", body=payload)

        if result.get("id"):
            return f"Email bhej ditti {to} nu. Subject: {subject}"
        return "Email bhejn vich koi masla aa gya."

    except GmailError as exc:
        return f"Email bhej nai saki: {exc}"
    except Exception as exc:
        logger.warning("Gmail send failed: %s", exc)
        return "Email bhejn vich masla aa gya Sir."


def get_unread_count() -> str:
    """Get the count of unread emails — quick status check."""
    from app.google.auth import get_valid_token, GoogleAuthError

    try:
        token = get_valid_token()
    except GoogleAuthError as exc:
        return str(exc)

    try:
        params = urllib.parse.urlencode({
            "labelIds": "INBOX",
            "q": "is:unread",
            "maxResults": 1,
        })
        result = _gmail_request(f"messages?{params}", token)
        count = result.get("resultSizeEstimate", 0)
        if count == 0:
            return "Koi nayi email nai aa Sir. Inbox saaf aa."
        return f"Tuhade inbox vich lagbhag {count} unread email(s) ne."

    except GmailError as exc:
        return f"Email count check nai ho saki: {exc}"
    except Exception as exc:
        logger.warning("Gmail unread count failed: %s", exc)
        return "Email count check vich masla aa gya."
