"""Human-in-the-loop email: draft is read aloud, send happens ONLY after "yes"."""
from __future__ import annotations

import pytest

from app.ai.orchestrator import execute_command, resolve_pending_confirmation
from app.google import drafting
from app.security.confirmation import get_confirmation_store, reset_confirmation_store


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    from app.voice import echo_guard
    echo_guard._RECENT_REPLIES.clear()
    from app.voice.speaker_verify import SpeakerGate
    monkeypatch.setattr(SpeakerGate, "is_enabled", staticmethod(lambda: False))
    reset_confirmation_store()
    sent: list[tuple] = []
    monkeypatch.setattr(drafting, "send_approved", lambda to, s, b: sent.append((to, s, b)) or "sent")
    monkeypatch.setattr(drafting, "draft_email", lambda to, topic: ("Leave request", "Hi, I need leave.\nRegards, Manjot"))
    yield sent
    reset_confirmation_store()


def test_draft_reads_aloud_and_sends_nothing_yet(_clean):
    r = execute_command("email draft kar boss@x.com about leave number 1", speak=False)
    assert r.ok and "Leave request" in r.response and "Hi, I need leave" in r.response
    assert "yes" in r.response.lower()
    assert _clean == []  # nothing sent before approval
    assert get_confirmation_store().get() is not None


def test_yes_sends_exactly_once(_clean):
    execute_command("email draft kar boss@x.com about leave number 2", speak=False)
    r = resolve_pending_confirmation(True)
    assert r.ok
    assert _clean == [("boss@x.com", "Leave request", "Hi, I need leave.\nRegards, Manjot")]
    assert resolve_pending_confirmation(True).response.startswith("There's nothing")
    assert len(_clean) == 1


def test_no_cancels_and_never_sends(_clean):
    execute_command("email draft kar boss@x.com about leave number 3", speak=False)
    r = resolve_pending_confirmation(False)
    assert r.ok and "Cancelled" in r.response
    assert _clean == [] and get_confirmation_store().get() is None


def test_draft_failure_creates_no_pending(monkeypatch, _clean):
    monkeypatch.setattr(drafting, "draft_email", lambda to, topic: None)
    r = execute_command("email draft kar boss@x.com about leave number 4", speak=False)
    assert "nahi" in r.response.lower()
    assert get_confirmation_store().get() is None and _clean == []


def test_parse_draft():
    assert drafting.parse_draft("SUBJECT: Hi\nBODY: Body text", "t") == ("Hi", "Body text")
    assert drafting.parse_draft("just text", "topic") == ("topic", "just text")


# ---- dashboard Pending Email card (read-only endpoint) ----

def _client():
    from fastapi.testclient import TestClient
    from app.core.config import settings
    from app.dashboard.server import app
    return TestClient(app), {"Authorization": f"Bearer {settings.dashboard_token}"}


def test_pending_endpoint_requires_token():
    client, _ = _client()
    assert client.get("/api/confirmation/pending").status_code == 401


def test_pending_endpoint_shows_draft_then_clears_after_no(_clean):
    client, auth = _client()
    assert client.get("/api/confirmation/pending", headers=auth).json() == {"pending": False}
    execute_command("email draft kar boss@x.com about leave number 5", speak=False)
    body = client.get("/api/confirmation/pending", headers=auth).json()
    assert body["pending"] is True and body["id"]
    assert body["email"] == {"to": "boss@x.com", "subject": "Leave request", "body": "Hi, I need leave.\nRegards, Manjot"}
    assert 0 < body["expires_in"] <= 120
    assert _clean == []  # viewing the card never sends
    resolve_pending_confirmation(False)
    assert client.get("/api/confirmation/pending", headers=auth).json() == {"pending": False}


def test_nyra_glass_page_served():
    client, _ = _client()
    r = client.get("/")
    assert r.status_code == 200 and client.get("/nyra").status_code == 200 and 'id="reactorOrb"' in r.text
