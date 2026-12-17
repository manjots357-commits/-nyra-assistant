"""
Google Calendar integration for Cyber.

Uses Google Calendar API v3 via direct REST calls (urllib.request).
Requires the user to have authorized with the calendar scope.

Features:
  - List upcoming events
  - Get today's agenda
  - Create events
  - Delete events
  - Quick-add events (natural language)

All user-facing strings are in Punjabi (Majha dialect).
"""
from __future__ import annotations

import json
import urllib.request
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Optional

from app.core.logging_setup import get_logger
from app.google.auth import get_valid_token, GoogleAuthError

logger = get_logger("google.calendar")

CALENDAR_API = "https://www.googleapis.com/calendar/v3"


class CalendarError(Exception):
    """Raised when a Calendar API call fails."""
    pass


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _calendar_request(
    endpoint: str,
    method: str = "GET",
    body: Optional[dict] = None,
    params: Optional[dict] = None,
) -> dict:
    """
    Make an authenticated request to the Google Calendar API.
    Returns the parsed JSON response.
    """
    token = get_valid_token()
    url = f"{CALENDAR_API}{endpoint}"

    if params:
        url += "?" + urllib.parse.urlencode(params)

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
            "Accept": "application/json",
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
        logger.error("Calendar API %s %s → %s: %s", method, endpoint, exc.code, error_body)
        raise CalendarError(f"Calendar API error ({exc.code}): {error_body}") from exc
    except Exception as exc:
        raise CalendarError(f"Calendar request fail: {exc}") from exc


def _format_dt(dt_obj: dict) -> str:
    """
    Format a Google Calendar dateTime/date object to a readable string.
    Handles both all-day events (date) and timed events (dateTime).
    """
    if "dateTime" in dt_obj:
        # Parse ISO datetime — e.g. 2024-01-15T10:00:00+05:30
        raw = dt_obj["dateTime"]
        try:
            dt = datetime.fromisoformat(raw)
            return dt.strftime("%I:%M %p")
        except ValueError:
            return raw
    elif "date" in dt_obj:
        return "Sara din"  # All-day event
    return ""


def _format_event(event: dict) -> str:
    """Format a single event into a readable Punjabi line."""
    summary = event.get("summary", "(koi naam nai)")
    start = event.get("start", {})
    end = event.get("end", {})

    start_str = _format_dt(start)
    end_str = _format_dt(end)

    if start_str == "Sara din":
        return f"  - {summary} (sara din)"
    elif start_str and end_str:
        return f"  - {start_str} - {end_str}: {summary}"
    elif start_str:
        return f"  - {start_str}: {summary}"
    return f"  - {summary}"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def list_upcoming_events(max_results: int = 5, calendar_id: str = "primary") -> str:
    """
    List upcoming events from the user's calendar.
    Returns a Punjabi-formatted string.
    """
    now = datetime.now(timezone.utc).isoformat()

    result = _calendar_request(
        f"/calendars/{urllib.parse.quote(calendar_id)}/events",
        params={
            "timeMin": now,
            "maxResults": str(max_results),
            "singleEvents": "true",
            "orderBy": "startTime",
        },
    )

    events = result.get("items", [])
    if not events:
        return "Koi agle event nai ae calendar vich."

    lines = [f"Agge aun waale {len(events)} event:"]
    for ev in events:
        lines.append(_format_event(ev))

    return "\n".join(lines)


def get_today_agenda(calendar_id: str = "primary") -> str:
    """
    Get all events for today.
    Returns a Punjabi-formatted string.
    """
    now = datetime.now(timezone.utc)
    start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end_of_day = start_of_day + timedelta(days=1)

    result = _calendar_request(
        f"/calendars/{urllib.parse.quote(calendar_id)}/events",
        params={
            "timeMin": start_of_day.isoformat(),
            "timeMax": end_of_day.isoformat(),
            "singleEvents": "true",
            "orderBy": "startTime",
        },
    )

    events = result.get("items", [])
    if not events:
        return "Ajj da koi event nai ae. Din khali ae!"

    lines = [f"Ajj de {len(events)} event:"]
    for ev in events:
        lines.append(_format_event(ev))

    return "\n".join(lines)


def create_event(
    summary: str,
    start_time: str,
    end_time: Optional[str] = None,
    description: str = "",
    calendar_id: str = "primary",
) -> str:
    """
    Create a new calendar event.

    Args:
        summary: Event title
        start_time: ISO 8601 datetime string (e.g. "2024-01-15T10:00:00")
        end_time: ISO 8601 datetime string; defaults to start + 1 hour
        description: Optional event description
        calendar_id: Calendar ID (default: primary)

    Returns:
        Punjabi confirmation string.
    """
    # Parse start time
    try:
        start_dt = datetime.fromisoformat(start_time)
    except ValueError:
        return f"Start time samajh nai aayi: {start_time}. ISO format chahidi ae (2024-01-15T10:00:00)."

    # Default end = start + 1 hour
    if end_time:
        try:
            end_dt = datetime.fromisoformat(end_time)
        except ValueError:
            end_dt = start_dt + timedelta(hours=1)
    else:
        end_dt = start_dt + timedelta(hours=1)

    event_body = {
        "summary": summary,
        "start": {"dateTime": start_dt.isoformat(), "timeZone": "Asia/Kolkata"},
        "end": {"dateTime": end_dt.isoformat(), "timeZone": "Asia/Kolkata"},
    }
    if description:
        event_body["description"] = description

    result = _calendar_request(
        f"/calendars/{urllib.parse.quote(calendar_id)}/events",
        method="POST",
        body=event_body,
    )

    event_link = result.get("htmlLink", "")
    created_summary = result.get("summary", summary)
    start_info = _format_dt(result.get("start", {}))

    msg = f"Event bana ditta: '{created_summary}' — {start_info}"
    if event_link:
        msg += f"\nLink: {event_link}"
    return msg


def quick_add_event(text: str, calendar_id: str = "primary") -> str:
    """
    Create an event using Google's natural language quick-add.
    E.g. "Meeting tomorrow at 3pm" or "Lunch with Priya Friday noon"

    Returns Punjabi confirmation.
    """
    result = _calendar_request(
        f"/calendars/{urllib.parse.quote(calendar_id)}/events/quickAdd",
        method="POST",
        params={"text": text},
    )

    created_summary = result.get("summary", text)
    start_info = _format_dt(result.get("start", {}))

    return f"Event jaldi bana ditta: '{created_summary}' — {start_info}"


def delete_event(event_id: str, calendar_id: str = "primary") -> str:
    """
    Delete a calendar event by its ID.
    Returns Punjabi confirmation.
    """
    _calendar_request(
        f"/calendars/{urllib.parse.quote(calendar_id)}/events/{urllib.parse.quote(event_id)}",
        method="DELETE",
    )
    return "Event hataa ditta calendar vicho."


def get_events_raw(
    max_results: int = 10,
    calendar_id: str = "primary",
    time_min: Optional[str] = None,
    time_max: Optional[str] = None,
) -> list[dict]:
    """
    Get events as raw dicts (for dashboard/API use).
    Returns list of event dicts with id, summary, start, end, htmlLink.
    """
    if not time_min:
        time_min = datetime.now(timezone.utc).isoformat()

    params = {
        "timeMin": time_min,
        "maxResults": str(max_results),
        "singleEvents": "true",
        "orderBy": "startTime",
    }
    if time_max:
        params["timeMax"] = time_max

    result = _calendar_request(
        f"/calendars/{urllib.parse.quote(calendar_id)}/events",
        params=params,
    )

    events = result.get("items", [])
    return [
        {
            "id": ev.get("id", ""),
            "summary": ev.get("summary", "(no title)"),
            "start": ev.get("start", {}),
            "end": ev.get("end", {}),
            "description": ev.get("description", ""),
            "htmlLink": ev.get("htmlLink", ""),
            "status": ev.get("status", ""),
            "location": ev.get("location", ""),
        }
        for ev in events
    ]


def get_today_events_raw(calendar_id: str = "primary") -> list[dict]:
    """Get today's events as raw dicts for dashboard use."""
    now = datetime.now(timezone.utc)
    start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end_of_day = start_of_day + timedelta(days=1)

    return get_events_raw(
        max_results=25,
        calendar_id=calendar_id,
        time_min=start_of_day.isoformat(),
        time_max=end_of_day.isoformat(),
    )
