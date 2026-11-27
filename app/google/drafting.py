"""Voice-approved email drafting: Gemini writes the draft, NYRA reads it aloud,
and it is sent ONLY after the user says "yes" (see app/security/confirmation.py).

Sending uses SMTP with the Gmail app password (GMAIL_ADDRESS / GMAIL_APP_PASSWORD)
when configured, otherwise the OAuth Gmail path (app.google.gmail.send_email).
"""
from __future__ import annotations

import logging
import os
import re
import smtplib
from email.mime.text import MIMEText

logger = logging.getLogger("google.drafting")

_SYSTEM = (
    "Tu Manjot da email assistant hain. Dite topic te ik chhota, politely likhiya email draft kar, "
    "usi bhasha vich jis vich topic hai (default English). Sirf is format vich jawab de:\n"
    "SUBJECT: <ik line>\nBODY: <email di body, 'Regards, Manjot' naal>"
)


# Preview of the draft awaiting a spoken/clicked "yes" (read-only; the dashboard's
# Pending Email card shows it). Keyed by the PendingConfirmation id; latest only.
_DRAFT_PREVIEW: dict = {}


def remember_draft(pending_id: str, to: str, subject: str, body: str) -> None:
    _DRAFT_PREVIEW.clear()
    _DRAFT_PREVIEW[pending_id] = {"to": to, "subject": subject, "body": body}


def get_draft_preview(pending_id: str) -> dict | None:
    return _DRAFT_PREVIEW.get(pending_id)


def parse_draft(text: str, topic: str) -> tuple[str, str]:
    m = re.search(r"SUBJECT:\s*(.+?)\s*\n+\s*BODY:\s*(.+)", text, re.S | re.I)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return topic[:60], text.strip()


def draft_email(to: str, topic: str) -> tuple[str, str] | None:
    """(subject, body) from Gemini, or None if it could not draft."""
    try:
        from app.ai.providers import GeminiProvider
        res = GeminiProvider().generate(
            f"Recipient: {to}\nTopic: {topic}", system_instruction=_SYSTEM, max_tokens=500
        )
        if res.ok and res.message.strip():
            return parse_draft(res.message, topic)
    except Exception as exc:
        logger.warning("draft failed: %s", exc)
    return None


def send_approved(to: str, subject: str, body: str) -> str:
    """Actually send. Call only after explicit voice confirmation."""
    user = os.getenv("GMAIL_ADDRESS", "").strip()
    password = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "")
    if not (user and password):
        from app.google.gmail import send_email
        return send_email(to, subject, body)
    msg = MIMEText(body)
    msg["From"], msg["To"], msg["Subject"] = user, to, subject
    try:
        with smtplib.SMTP_SSL(os.getenv("GMAIL_SMTP_HOST", "smtp.gmail.com"), 465, timeout=15) as s:
            s.login(user, password)
            s.send_message(msg)
    except Exception as exc:
        logger.warning("SMTP send failed: %s", exc)
        return f"Email nahi gayi: {exc}"
    return f"Email bhej ditti {to} nu. Subject: {subject}"
