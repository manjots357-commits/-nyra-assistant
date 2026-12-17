"""Live run VID_20261130_204150378: zero-click wake, email dictation after the
recipient, no silent turn, Gurmukhi (not Romanized) spoken replies."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.voice.wakeword import VARIANT_PHRASES, _parse_phrases, is_bare_wake_up, is_wake_up_phrase, phrase_detected
from app.core.config import settings

TO = "cybersinghai0506@gmail.com"
LATIN_WORD = re.compile(r"[A-Za-z]{2,}")


# ---------------------------------------------------------------- 1. wake
@pytest.mark.parametrize("phrase", [
    "Cyber, wake up", "cyber wake up", "cyber wake up", "saiber wake up ji",
    "hey cyber wake up", "ਸਾਈਬਰ ਵੇਕ ਅਪ", "ਸਾਈਬਰ, ਵੇਕ ਅੱਪ", "cyber week up",
])
def test_wake_up_variants_detected(phrase):
    phrases = _parse_phrases(settings.wake_phrase)
    assert phrase_detected(phrase, phrases, VARIANT_PHRASES)
    assert is_wake_up_phrase(phrase)


def test_bare_wake_up_only_counts_inside_session():
    phrases = _parse_phrases(settings.wake_phrase)
    assert not phrase_detected("wake up", phrases, VARIANT_PHRASES)  # no false wake from standby
    assert is_bare_wake_up("wake up") and is_bare_wake_up("Wake up.")
    assert not is_bare_wake_up("wake up and open youtube")


def test_server_warms_stt_before_wake_listener():
    src = Path("app/dashboard/server.py").read_text(encoding="utf-8")
    assert "warm_up_stt_models_in_background" in src


# ---------------------------------------------------------------- 2. email
@pytest.fixture
def email_env(monkeypatch):
    from app.ai import gemini_agent as ga
    from app.ai import orchestrator as orch
    from app.security.confirmation import reset_confirmation_store
    from app.voice import echo_guard
    from app.voice.speaker_verify import SpeakerGate

    echo_guard._RECENT_REPLIES.clear()
    monkeypatch.setattr(SpeakerGate, "is_enabled", staticmethod(lambda: False))
    monkeypatch.setattr(ga, "run_agent", lambda *a, **k: None)  # never touch the real Gemini API
    reset_confirmation_store()
    orch.clear_email_memory()
    calls: list[dict] = []

    def fake_draft(to, topic="", body=None, subject=None):
        calls.append({"to": to, "body": body})
        return {"ok": True, "message": f"ਡਰਾਫਟ ਤਿਆਰ: {body}. ਭੇਜਾਂ? ਹਾਂ ਜਾਂ ਨਾਂਹ ਕਹੋ।", "needs_confirmation": True}

    monkeypatch.setattr(ga, "draft_email", fake_draft)
    yield calls
    orch.clear_email_memory()
    reset_confirmation_store()


def test_recipient_then_dictation_drafts_to_remembered_address(email_env):
    from app.ai.orchestrator import execute_command, remembered_email_recipient
    r1 = execute_command(TO, speak=False)
    assert r1.ok and "ਨੋਟ" in r1.response and email_env == []
    assert remembered_email_recipient() == TO

    r2 = execute_command("ਮੇਲ ਕਰੋ ਤੇ ਲਿਖੋ ਹੈਲੋ ਸਾਈਬਰ ਸਿੰਘ", speak=False)
    assert email_env == [{"to": TO, "body": "ਹੈਲੋ ਸਾਈਬਰ ਸਿੰਘ"}]
    assert r2.ok and r2.command_name == "email_draft" and "ਹਾਂ" in r2.response


def test_dictation_first_then_recipient(email_env):
    from app.ai.orchestrator import execute_command
    r1 = execute_command("ਮੇਲ ਕਰੋ ਤੇ ਲਿਖੋ ਹੈਲੋ ਸਾਈਬਰ ਸਿੰਘ", speak=False)
    assert "ਕਿਸ ਨੂੰ" in r1.response and email_env == []
    execute_command("cybersinghai0506 at the rate gmail dot com", speak=False)
    assert email_env == [{"to": TO, "body": "ਹੈਲੋ ਸਾਈਬਰ ਸਿੰਘ"}]


def test_compose_turn_classified_as_command(email_env):
    from app.ai.conversation import ConversationIntent, classify_intent
    assert classify_intent("ਮੇਲ ਕਰੋ ਤੇ ਲਿਖੋ ਹੈਲੋ ਸਾਈਬਰ ਸਿੰਘ") is ConversationIntent.COMMAND


@pytest.mark.parametrize("text", [
    "email check karo", "unread emails dasso", "whatsapp te message bhejo ki hello",
    "youtube kholo", "open gmail",
])
def test_other_commands_not_intercepted(email_env, text):
    from app.ai.orchestrator import is_email_compose_turn
    assert not is_email_compose_turn(text)


# ---------------------------------------------------------------- 3. never silent
def test_stt_crash_is_not_silent():
    from app.voice.wake_service import NOT_HEARD_REPLY, _safe_transcribe

    class Boom:
        def transcribe(self, audio, initial_prompt=None):
            raise RuntimeError("cloud timeout")

    assert _safe_transcribe(Boom(), b"") == ("", True)
    assert NOT_HEARD_REPLY.strip()


def test_empty_ok_command_still_speaks(monkeypatch):
    from app.ai.orchestrator import CommandResult
    from app.voice import pipeline
    monkeypatch.setattr(pipeline, "execute_command", lambda t, context=None: CommandResult(ok=True, command_name="x", response=""))
    assert pipeline._build_response("do it") == pipeline.COMMAND_DONE_REPLY
    monkeypatch.setattr(pipeline, "execute_command", lambda t, context=None: CommandResult(ok=False, command_name="x", error=""))
    assert pipeline._build_response("do it") == pipeline.COMMAND_FAILED_REPLY


# ---------------------------------------------------------------- 4. Gurmukhi TTS
def test_flow_replies_are_gurmukhi_not_romanized():
    from app.ai import conversation as conv
    from app.voice import pipeline, wake_service as ws
    for s in (ws.NOT_HEARD_REPLY, ws.CONVERSATIONAL_REPLY, ws.LOW_SIGNAL_REPLY,
              conv.AMBIGUOUS_REPLY, conv.EXIT_REPLY, conv.SILENCE_AUTO_EXIT_REPLY, conv.SMALL_TALK_REPLY,
              pipeline.COMMAND_DONE_REPLY, pipeline.COMMAND_FAILED_REPLY):
        assert not LATIN_WORD.search(s), s
