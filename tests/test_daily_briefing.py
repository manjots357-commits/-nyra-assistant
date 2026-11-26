"""Daily briefing: routing, graceful degradation, Gemini summary (all mocked)."""
from __future__ import annotations

from types import SimpleNamespace

from app.ai.commands import COMMAND_REGISTRY
from app.google import briefing


def _route(text: str):
    return next((c.name for c in COMMAND_REGISTRY if c.pattern.search(text.lower())), None)


def test_briefing_phrases_route_and_email_commands_unchanged():
    for phrase in ("daily briefing", "ajj da briefing", "morning briefing", "briefing sunao"):
        assert _route(phrase) == "daily_briefing"
    assert _route("check my email") == "email_inbox"


def test_no_imap_credentials_returns_none(monkeypatch):
    monkeypatch.delenv("GMAIL_ADDRESS", raising=False)
    monkeypatch.delenv("GMAIL_APP_PASSWORD", raising=False)
    assert briefing.fetch_unread_emails() is None


def test_facts_include_mail_tasks_and_notes(monkeypatch):
    monkeypatch.setattr(briefing, "fetch_unread_emails",
                        lambda: (3, [{"from": "Bank", "subject": "Statement"}]))
    monkeypatch.setattr(briefing, "todays_tasks", lambda: ["Gym 18:00"])
    monkeypatch.setattr(briefing, "saved_notes", lambda limit=8: ["rent: pay friday"])
    monkeypatch.setattr(briefing, "todays_calendar", lambda: "")
    facts = briefing.build_briefing_facts()
    assert "Unread emails: 3" in facts and "Bank: Statement" in facts
    assert "Gym 18:00" in facts and "rent: pay friday" in facts


def test_imap_failure_and_unconfigured_do_not_crash(monkeypatch):
    monkeypatch.setattr(briefing, "todays_tasks", lambda: [])
    monkeypatch.setattr(briefing, "saved_notes", lambda limit=8: [])
    monkeypatch.setattr(briefing, "todays_calendar", lambda: "")
    monkeypatch.setattr(briefing, "fetch_unread_emails", lambda: None)
    assert "not set up" in briefing.build_briefing_facts()

    def boom():
        raise OSError("network down")
    monkeypatch.setattr(briefing, "fetch_unread_emails", boom)
    assert "could not read inbox" in briefing.build_briefing_facts()


def test_daily_briefing_uses_gemini_and_falls_back(monkeypatch):
    monkeypatch.setattr(briefing, "build_briefing_facts", lambda: "Unread emails: 1")
    import app.ai.providers as providers

    class Ok:
        def generate(self, *a, **k):
            return SimpleNamespace(ok=True, message="  Sat Sri Akal, 1 email hai.  ")

    monkeypatch.setattr(providers, "GeminiProvider", Ok)
    assert briefing.daily_briefing() == "Sat Sri Akal, 1 email hai."

    class Bad:
        def generate(self, *a, **k):
            raise RuntimeError("x")

    monkeypatch.setattr(providers, "GeminiProvider", Bad)
    assert "Unread emails: 1" in briefing.daily_briefing()
