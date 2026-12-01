"""Mandatory spoken confirmation before any email is sent: spelled address
readback, short prompt, yes/no/"ruk ja", and corrections that never send."""
from __future__ import annotations

from unittest.mock import patch

import pytest

TO = "cyber.singh06@gmail.com"
NEW_TO = "manjot7@gmail.com"


@pytest.fixture
def mail(monkeypatch):
    from app.ai import gemini_agent as ga
    from app.ai import orchestrator as orch
    from app.security.confirmation import reset_confirmation_store
    from app.voice import echo_guard
    from app.voice.speaker_verify import SpeakerGate

    echo_guard._RECENT_REPLIES.clear()
    monkeypatch.setattr(SpeakerGate, "is_enabled", staticmethod(lambda: False))
    monkeypatch.setattr(ga, "run_agent", lambda *a, **k: None)  # never the real Gemini API
    reset_confirmation_store()
    orch.clear_email_memory()
    sent: list[tuple] = []
    monkeypatch.setattr("app.google.drafting.send_approved",
                        lambda to, subject, body: sent.append((to, subject, body)) or "ਈਮੇਲ ਭੇਜ ਦਿੱਤੀ।")
    with patch("app.google.gmail.send_email", side_effect=AssertionError("direct send")):
        yield sent
    orch.clear_email_memory()
    reset_confirmation_store()


def _draft(body="ਕੱਲ੍ਹ ਮੀਟਿੰਗ ਦਸ ਵਜੇ ਹੈ", to=TO):
    from app.ai.gemini_agent import draft_email
    return draft_email(to, body=body)["message"]


def test_spelled_address_letters_before_at():
    from app.ai.commands import spell_email_for_speech
    assert spell_email_for_speech(TO) == "c y b e r ਡੌਟ s i n g h 0 6 ਐਟ gmail ਡੌਟ com"


def test_readback_is_short_spelled_and_does_not_send(mail):
    reply = _draft()
    assert "c y b e r ਡੌਟ s i n g h 0 6 ਐਟ gmail ਡੌਟ com" in reply
    assert "ਕੱਲ੍ਹ ਮੀਟਿੰਗ" in reply and "ਭੇਜਾਂ?" in reply and "ਰੁਕ ਜਾ" in reply
    assert reply.count("।") + reply.count("?") <= 3  # 1-2 short sentences + the question
    assert mail == []


def test_long_body_is_summarised():
    from app.ai.commands import email_readback
    body = " ".join(f"ਸ਼ਬਦ{i}" for i in range(40))
    reply = email_readback(TO, "Hi", body)
    assert "ਸ਼ਬਦ11" in reply and "ਸ਼ਬਦ12" not in reply and "…" in reply


@pytest.mark.parametrize("yes", ["yes", "haan", "send karo", "bhej do", "ਹਾਂ ਜੀ"])
def test_explicit_yes_sends(mail, yes):
    from app.ai.orchestrator import execute_command
    _draft()
    r = execute_command(yes, speak=False)
    assert r.ok and mail == [(TO, "ਕੱਲ੍ਹ ਮੀਟਿੰਗ ਦਸ ਵਜੇ ਹੈ", "ਕੱਲ੍ਹ ਮੀਟਿੰਗ ਦਸ ਵਜੇ ਹੈ")]


@pytest.mark.parametrize("no", ["no", "ruk ja", "ruko", "cancel", "ਰੁਕ ਜਾ", "nahi bhejna"])
def test_no_or_ruk_ja_cancels_without_sending(mail, no):
    from app.ai.orchestrator import execute_command
    from app.security.confirmation import get_confirmation_store
    _draft()
    r = execute_command(no, speak=False)
    assert r.ok and "ਨਹੀਂ ਭੇਜੀ" in r.response
    assert mail == [] and get_confirmation_store().get() is None


def test_corrected_address_updates_draft_without_sending(mail):
    from app.ai.orchestrator import execute_command
    from app.google.drafting import get_draft_preview
    from app.security.confirmation import get_confirmation_store
    _draft()
    r = execute_command("nahi, manjot7 at the rate gmail dot com te bhejo", speak=False)
    assert r.ok and "m a n j o t 7 ਐਟ gmail ਡੌਟ com" in r.response and mail == []
    pending = get_confirmation_store().get()
    assert get_draft_preview(pending.id)["to"] == NEW_TO
    execute_command("haan", speak=False)
    assert mail == [(NEW_TO, "ਕੱਲ੍ਹ ਮੀਟਿੰਗ ਦਸ ਵਜੇ ਹੈ", "ਕੱਲ੍ਹ ਮੀਟਿੰਗ ਦਸ ਵਜੇ ਹੈ")]


def test_corrected_text_updates_draft_without_sending(mail):
    from app.ai.orchestrator import execute_command
    _draft()
    r = execute_command("likho meeting gyarah vaje hai", speak=False)
    assert r.ok and "meeting gyarah vaje hai" in r.response and mail == []
    execute_command("bhej do", speak=False)
    assert mail == [(TO, "meeting gyarah vaje hai", "meeting gyarah vaje hai")]


def test_correction_turn_is_classified_as_command(mail):
    from app.ai.conversation import ConversationIntent, classify_intent
    _draft()
    assert classify_intent(f"{NEW_TO}") is ConversationIntent.COMMAND


def test_typed_email_send_command_reads_back_instead_of_sending(mail):
    from app.ai.orchestrator import execute_command
    r = execute_command("email bhej test@example.com subject Hello body See you", speak=False)
    assert r.ok and "t e s t ਐਟ example ਡੌਟ com" in r.response and mail == []
    execute_command("yes", speak=False)
    assert mail == [("test@example.com", "Hello", "See you")]
