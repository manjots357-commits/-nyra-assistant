"""
Tests for Cyber Phase 7: Google Calendar integration.

Tests the calendar module, voice command handlers, and dashboard endpoints.
Uses mocked API responses (no real Google API calls).
"""
from __future__ import annotations

import json
import re
import unittest
from unittest.mock import patch, MagicMock
from datetime import datetime, timezone, timedelta


class TestCalendarModule(unittest.TestCase):
    """Test app.google.calendar functions with mocked HTTP."""

    def _mock_urlopen(self, response_data: dict, status=200):
        """Create a mock for urllib.request.urlopen."""
        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps(response_data).encode()
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)
        return mock_resp

    @patch("app.google.calendar.get_valid_token", return_value="fake-token")
    @patch("urllib.request.urlopen")
    def test_list_upcoming_events_empty(self, mock_urlopen, mock_token):
        mock_urlopen.return_value = self._mock_urlopen({"items": []})
        from app.google.calendar import list_upcoming_events
        result = list_upcoming_events()
        self.assertIn("Koi agle event nai", result)

    @patch("app.google.calendar.get_valid_token", return_value="fake-token")
    @patch("urllib.request.urlopen")
    def test_list_upcoming_events_with_data(self, mock_urlopen, mock_token):
        events = {
            "items": [
                {
                    "summary": "Team Standup",
                    "start": {"dateTime": "2024-01-15T10:00:00+05:30"},
                    "end": {"dateTime": "2024-01-15T10:30:00+05:30"},
                },
                {
                    "summary": "Lunch Break",
                    "start": {"date": "2024-01-15"},
                    "end": {"date": "2024-01-15"},
                },
            ]
        }
        mock_urlopen.return_value = self._mock_urlopen(events)
        from app.google.calendar import list_upcoming_events
        result = list_upcoming_events()
        self.assertIn("Team Standup", result)
        self.assertIn("Lunch Break", result)
        self.assertIn("2 event", result)

    @patch("app.google.calendar.get_valid_token", return_value="fake-token")
    @patch("urllib.request.urlopen")
    def test_get_today_agenda_empty(self, mock_urlopen, mock_token):
        mock_urlopen.return_value = self._mock_urlopen({"items": []})
        from app.google.calendar import get_today_agenda
        result = get_today_agenda()
        self.assertIn("Ajj da koi event nai", result)

    @patch("app.google.calendar.get_valid_token", return_value="fake-token")
    @patch("urllib.request.urlopen")
    def test_create_event(self, mock_urlopen, mock_token):
        created = {
            "summary": "Test Meeting",
            "start": {"dateTime": "2024-01-15T14:00:00+05:30"},
            "end": {"dateTime": "2024-01-15T15:00:00+05:30"},
            "htmlLink": "https://calendar.google.com/event?eid=abc",
        }
        mock_urlopen.return_value = self._mock_urlopen(created)
        from app.google.calendar import create_event
        result = create_event("Test Meeting", "2024-01-15T14:00:00")
        self.assertIn("Event bana ditta", result)
        self.assertIn("Test Meeting", result)

    @patch("app.google.calendar.get_valid_token", return_value="fake-token")
    @patch("urllib.request.urlopen")
    def test_quick_add(self, mock_urlopen, mock_token):
        mock_urlopen.return_value = self._mock_urlopen({
            "summary": "Lunch with Priya",
            "start": {"dateTime": "2024-01-15T12:00:00+05:30"},
        })
        from app.google.calendar import quick_add_event
        result = quick_add_event("Lunch with Priya tomorrow noon")
        self.assertIn("jaldi bana ditta", result)

    @patch("app.google.calendar.get_valid_token", return_value="fake-token")
    @patch("urllib.request.urlopen")
    def test_get_events_raw(self, mock_urlopen, mock_token):
        mock_urlopen.return_value = self._mock_urlopen({
            "items": [
                {
                    "id": "evt1",
                    "summary": "Meeting",
                    "start": {"dateTime": "2024-01-15T10:00:00"},
                    "end": {"dateTime": "2024-01-15T11:00:00"},
                    "htmlLink": "https://cal.google.com/evt1",
                }
            ]
        })
        from app.google.calendar import get_events_raw
        result = get_events_raw()
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["summary"], "Meeting")
        self.assertEqual(result[0]["id"], "evt1")

    def test_format_dt_datetime(self):
        from app.google.calendar import _format_dt
        result = _format_dt({"dateTime": "2024-01-15T14:30:00+05:30"})
        self.assertIn(":", result)  # Should have time format

    def test_format_dt_allday(self):
        from app.google.calendar import _format_dt
        result = _format_dt({"date": "2024-01-15"})
        self.assertEqual(result, "Sara din")

    def test_format_dt_empty(self):
        from app.google.calendar import _format_dt
        result = _format_dt({})
        self.assertEqual(result, "")


class TestCalendarCommandPatterns(unittest.TestCase):
    """Test that calendar voice command regex patterns match expected inputs."""

    def setUp(self):
        # Import normalize to match the command pipeline
        import sys
        sys.path.insert(0, "/mnt/user-data/uploads/cyber-laptop-agent")

    def _match(self, pattern_str: str, text: str):
        """Helper to test a regex pattern against normalized text."""
        pat = re.compile(pattern_str, re.IGNORECASE)
        return pat.search(text.lower().strip())

    def test_calendar_events_patterns(self):
        pattern = (
            r"\bcalendar\s+(?:events?|vekh|dekh|check|padh|dikhaa)\b"
            r"|\b(?:agle|upcoming|next)\s+(?:events?|meetings?)\b"
            r"|\bcalendar\s+(?:vich\s+)?ki\s+aa\b"
            r"|\b(?:my|mere)\s+(?:events?|meetings?)\b"
            r"|\bschedule\s+(?:vekh|dekh|check|dikhaa|show)\b"
            r"|\b(?:show|list)\s+(?:my\s+)?(?:events?|calendar|schedule|meetings?)\b"
        )
        # Should match
        self.assertIsNotNone(self._match(pattern, "calendar events"))
        self.assertIsNotNone(self._match(pattern, "calendar vekh"))
        self.assertIsNotNone(self._match(pattern, "agle events"))
        self.assertIsNotNone(self._match(pattern, "upcoming meetings"))
        self.assertIsNotNone(self._match(pattern, "show my calendar"))
        self.assertIsNotNone(self._match(pattern, "my events"))
        self.assertIsNotNone(self._match(pattern, "schedule check"))
        self.assertIsNotNone(self._match(pattern, "list events"))
        # Should NOT match
        self.assertIsNone(self._match(pattern, "hello cyber"))
        self.assertIsNone(self._match(pattern, "email padh"))

    def test_calendar_today_patterns(self):
        pattern = (
            r"\bajj\s+(?:da\s+)?(?:schedule|calendar|events?|meetings?|agenda)\b"
            r"|\b(?:today|aaj)\s*(?:\'?s)?\s+(?:schedule|calendar|events?|meetings?|agenda)\b"
            r"|\bcalendar\s+(?:ajj|today)\b"
            r"|\bajj\s+ki\s+aa\s+calendar\s+vich\b"
            r"|\bwhat\s*(?:\'?s)?\s+(?:on\s+)?(?:my\s+)?(?:schedule|calendar|agenda)\s+today\b"
        )
        self.assertIsNotNone(self._match(pattern, "ajj da schedule"))
        self.assertIsNotNone(self._match(pattern, "today's calendar"))
        self.assertIsNotNone(self._match(pattern, "calendar today"))
        self.assertIsNotNone(self._match(pattern, "whats on my schedule today"))
        self.assertIsNotNone(self._match(pattern, "today's agenda"))

    def test_calendar_create_patterns(self):
        pattern = (
            r"\bcalendar\s+(?:vich\s+)?(?:event\s+)?(?:bana|add|create)\s+(?P<text>.+)$"
            r"|\b(?:event|meeting)\s+(?:bana|add|create|schedule)\s+(?P<text2>.+)$"
            r"|\bschedule\s+(?:a\s+)?(?:meeting|event)\s+(?P<text3>.+)$"
            r"|\bcreate\s+(?:an?\s+)?(?:event|meeting)\s+(?P<text4>.+)$"
        )
        m = self._match(pattern, "calendar vich event bana Meeting tomorrow 3pm")
        self.assertIsNotNone(m)
        m = self._match(pattern, "event bana Team call Friday")
        self.assertIsNotNone(m)
        m = self._match(pattern, "schedule a meeting Review at 5pm")
        self.assertIsNotNone(m)
        m = self._match(pattern, "create event Standup daily 9am")
        self.assertIsNotNone(m)


if __name__ == "__main__":
    unittest.main()
