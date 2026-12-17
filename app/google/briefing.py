"""Daily briefing: unread email (IMAP) + today's tasks + notes + calendar,
summarised by Gemini into a short spoken Punjabi briefing.

Read-only: IMAP uses BODY.PEEK so nothing is marked as read, and nothing is
ever sent. Credentials come from .env (GMAIL_ADDRESS, GMAIL_APP_PASSWORD);
if they're missing the briefing still covers tasks/notes/calendar and says
how to enable email.
"""
from __future__ import annotations

import email
import imaplib
import logging
import os
from datetime import date, datetime
from email.header import decode_header, make_header

logger = logging.getLogger("google.briefing")

IMAP_HOST_DEFAULT = "imap.gmail.com"
IMAP_TIMEOUT_SECONDS = 8
MAX_EMAILS = 8


def _decode(value: str | None) -> str:
    try:
        return str(make_header(decode_header(value or ""))).strip()
    except Exception:
        return (value or "").strip()


def fetch_unread_emails(limit: int = MAX_EMAILS) -> tuple[int, list[dict]] | None:
    """(total_unread, newest `limit` as {from, subject}) or None if IMAP isn't configured."""
    user = os.getenv("GMAIL_ADDRESS", "").strip()
    password = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "")
    if not user or not password:
        return None
    host = os.getenv("GMAIL_IMAP_HOST", IMAP_HOST_DEFAULT)
    conn = imaplib.IMAP4_SSL(host, timeout=IMAP_TIMEOUT_SECONDS)
    try:
        conn.login(user, password)
        conn.select("INBOX", readonly=True)
        _, data = conn.search(None, "UNSEEN")
        ids = data[0].split()
        items: list[dict] = []
        for mid in reversed(ids[-limit:]):
            _, msg = conn.fetch(mid, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT)])")
            raw = msg[0][1] if msg and isinstance(msg[0], tuple) else b""
            hdr = email.message_from_bytes(raw)
            sender = _decode(hdr.get("From"))
            name = sender.split("<")[0].strip().strip('"') or sender
            items.append({"from": name, "subject": _decode(hdr.get("Subject")) or "(no subject)"})
        return len(ids), items
    finally:
        try:
            conn.logout()
        except Exception:
            pass


def todays_tasks() -> list[str]:
    """Enabled scheduler tasks that run today (once-today, daily, or interval)."""
    try:
        from app.scheduler.scheduler import get_tasks_raw
        out = []
        today = date.today().isoformat()
        for t in get_tasks_raw():
            if not t.get("enabled", True):
                continue
            nxt = (t.get("next_run") or "")[:10]
            if t.get("task_type") == "daily" or nxt == today:
                when = t.get("daily_time") or (t.get("next_run") or "")[11:16]
                out.append(f"{t.get('name', 'task')} {when}".strip())
        return out
    except Exception as exc:
        logger.debug("tasks unavailable: %s", exc)
        return []


def saved_notes(limit: int = 8) -> list[str]:
    try:
        from app.memory.tools import list_memories
        return [f"{m['key']}: {m['value']}"[:120] for m in list_memories()[:limit]]
    except Exception as exc:
        logger.debug("notes unavailable: %s", exc)
        return []


def todays_calendar() -> str:
    try:
        from app.google.calendar import get_today_agenda
        text = get_today_agenda() or ""
        return "" if "connect" in text.lower() and "not" in text.lower() else text[:500]
    except Exception:
        return ""


def build_briefing_facts() -> str:
    """Plain-text digest handed to Gemini (and used as the spoken fallback)."""
    lines = [f"Date: {datetime.now():%A %d %B %Y}"]
    try:
        mail = fetch_unread_emails()
    except Exception as exc:
        logger.warning("IMAP failed: %s", exc)
        lines.append("Email: could not read inbox (check GMAIL_ADDRESS / GMAIL_APP_PASSWORD).")
    else:
        if mail is None:
            lines.append("Email: not set up (GMAIL_ADDRESS / GMAIL_APP_PASSWORD missing in .env).")
        else:
            total, items = mail
            lines.append(f"Unread emails: {total}")
            lines += [f"- {i['from']}: {i['subject']}" for i in items]
    tasks = todays_tasks()
    lines.append("Today's tasks: " + ("; ".join(tasks) if tasks else "none"))
    notes = saved_notes()
    if notes:
        lines.append("Notes: " + "; ".join(notes))
    cal = todays_calendar()
    if cal:
        lines.append("Calendar: " + cal)
    return "\n".join(lines)


_SYSTEM = (
    "Tu Cyber hain, Manjot di Majha Punjabi voice assistant. Neeche di jaankari da "
    "bolan layi daily briefing bana: Gurmukhi vich, 60 shabdan ton ghat, bina bullets "
    "ya emoji de. Pehlan unread email (sab ton zaroori 2-3 da zikar), phir ajj de tasks, "
    "phir notes. Jo cheez 'not set up' hai ohda ik vaar chhota zikar kar. Kujh vi ghar na."
)


def daily_briefing() -> str:
    facts = build_briefing_facts()
    try:
        from app.ai.providers import GeminiProvider
        res = GeminiProvider().generate(facts, system_instruction=_SYSTEM, max_tokens=400)
        if res.ok and res.message.strip():
            return res.message.strip()
    except Exception as exc:
        logger.warning("briefing summary failed: %s", exc)
    return "Gemini summary nahi mili, eh lo seedhi jaankari. " + facts.replace("\n", ". ")
