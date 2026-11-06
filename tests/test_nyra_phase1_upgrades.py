"""
Tests for Phase 1 Redesign & Upgrade: Human Conversation Core.

Verifies:
  1. Multi-turn conversation works across multiple wake cycles (Wake 1 greets once,
     Wake 2 enters active conversation without repeating greeting).
  2. Extended conversational capabilities:
     - Well-being inquiries ("Tussi kive ho?", "How are you?")
     - Expanded small talk ("sab theek", "sab vadiya", "all good")
     - Identity recognition ("Tuhada naam ki hai", "Who are you?")
     - Short-term context follow-ups ("Hor dasso", "Tell me more")
     - Extended exit phrases ("bye bye", "chalo bye", "alvida")
  3. HUD text command (/api/command) routing through classify_intent:
     - Commands execute normally
     - Conversational questions return conversational replies
     - Confirmation gates remain enforced
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
from fastapi.testclient import TestClient

import app.voice.wake_service as ws
from app.ai.conversation import (
    AMBIGUOUS_REPLY,
    BLACK_HOLE_DISCOVERY_REPLY,
    BLACK_HOLE_FORMATION_REPLY,
    BLACK_HOLE_MORE_REPLY,
    BLACK_HOLE_REPLY,
    BLACK_HOLE_SINGULARITY_REPLY,
    CAPABILITIES_REPLY,
    CAPABILITY_CONFIRM_APP_REPLY,
    DAY_PLAN_REPLY,
    EINSTEIN_EMC2_REPLY,
    EINSTEIN_MORE_REPLY,
    EINSTEIN_REPLY,
    EVENT_HORIZON_MORE_REPLY,
    EVENT_HORIZON_REPLY,
    EXIT_REPLY,
    GRAVITATIONAL_WAVES_REPLY,
    GREETING_RETURN_REPLY,
    HOW_ARE_YOU_REPLY,
    TIME_DILATION_REPLY,
    ConversationIntent,
    ConversationSession,
    build_conversational_reply,
    classify_intent,
    get_conversation_session,
    reset_conversation_session,
)
from app.core.config import settings
from app.dashboard.server import app
from app.voice.conversation_state import conversation_state
from app.voice.state import VoiceState, voice_state
from app.voice.wake_service import FIRST_WAKE_GREETING, FirstWakeGreeter


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch):
    from app.ai.conversation import BrainConversationAIProvider
    monkeypatch.setattr(BrainConversationAIProvider, "is_configured", lambda self: False)
    reset_conversation_session()
    FirstWakeGreeter.reset_process_state()
    voice_state.set_state(VoiceState.STANDBY)
    conversation_state.reset()
    yield
    reset_conversation_session()
    FirstWakeGreeter.reset_process_state()
    voice_state.set_state(VoiceState.STANDBY)
    conversation_state.reset()


def _auth():
    return {"Authorization": f"Bearer {settings.dashboard_token}"}


class FakeProvider:
    def __init__(self, detected: bool = True):
        self.detected = detected
        self.calls = 0

    def listen_once(self) -> bool:
        self.calls += 1
        return self.detected


class FakeSTT:
    def __init__(self, transcript: str):
        self.transcript = transcript

    def transcribe(self, audio: bytes) -> str:
        return self.transcript


class FakeTTS:
    def __init__(self):
        self.spoken: list[str] = []

    def speak(self, text: str) -> None:
        self.spoken.append(text)


class FakeCommandContext:
    def __init__(self):
        self.opened_apps: list[str] = []
        self.opened_urls: list[str] = []

    def open_application(self, name: str) -> None:
        self.opened_apps.append(name)

    def open_url(self, url: str) -> None:
        self.opened_urls.append(url)


def _fake_record(duration: float, device_index=None, on_progress=None):
    if on_progress:
        on_progress(duration, duration)
    return b"fake-pcm-data"


# =====================================================================
# 1. Multi-turn conversation across multiple wake cycles
# =====================================================================

def test_subsequent_wake_enters_conversation_without_repeating_greeting():
    greeter = FirstWakeGreeter()
    session = ConversationSession()
    tts = FakeTTS()
    provider = FakeProvider(detected=True)

    # Wake 1: Greeter speaks greeting, session starts
    turn1_calls = []
    ws.run_wake_loop_iteration(
        provider,
        greeter=greeter,
        session=session,
        first_wake_turn_fn=lambda device_index=None, session=None: turn1_calls.append("turn1"),
    )
    assert len(turn1_calls) == 1
    assert session.is_active() is True
    # Verify greeting was marked spoken
    assert greeter.maybe_greet() is False

    # Simulate user ending the conversation
    session.end()
    voice_state.set_state(VoiceState.STANDBY)
    assert session.is_active() is False

    # Wake 2: Second wake event with session provided
    turn2_calls = []
    ws.run_wake_loop_iteration(
        provider,
        greeter=greeter,
        session=session,
        conversation_turn_fn=lambda device_index=None, session=None: turn2_calls.append("turn2"),
    )
    # Session must be started and conversation turn must run
    assert len(turn2_calls) == 1
    assert session.is_active() is True


def test_legacy_caller_without_session_uses_run_test_fn_on_second_wake():
    greeter = FirstWakeGreeter()
    provider = FakeProvider(detected=True)
    normal_calls = []
    first_calls = []

    # Wake 1
    ws.run_wake_loop_iteration(
        provider,
        greeter=greeter,
        session=None,
        first_wake_turn_fn=lambda device_index=None: first_calls.append("first"),
        run_test_fn=lambda device_index=None: normal_calls.append("normal"),
    )
    assert first_calls == ["first"]
    assert normal_calls == []

    # Wake 2 (session is None)
    ws.run_wake_loop_iteration(
        provider,
        greeter=greeter,
        session=None,
        first_wake_turn_fn=lambda device_index=None: first_calls.append("first"),
        run_test_fn=lambda device_index=None: normal_calls.append("normal"),
    )
    # Falls back cleanly to run_test_fn
    assert first_calls == ["first"]
    assert normal_calls == ["normal"]


# =====================================================================
# 2. Conversational Expansion & Well-being
# =====================================================================

@pytest.mark.parametrize("phrase", [
    "tussi kive ho",
    "tusi kive ho",
    "tu kive aa",
    "tu kive ho",
    "aap kaise ho",
    "how are you",
    "how are you doing",
])
def test_how_are_you_inquiries_return_warm_reply(phrase):
    session = ConversationSession()
    session.start()
    reply = build_conversational_reply(phrase, session)
    assert reply == HOW_ARE_YOU_REPLY
    assert session.active_topic == "how_are_you"


@pytest.mark.parametrize("phrase", [
    "sab theek",
    "sab vadiya",
    "all good",
    "everything is good",
])
def test_extended_small_talk_phrases(phrase):
    session = ConversationSession()
    session.start()
    reply = build_conversational_reply(phrase, session)
    assert "Changa laggya sun ke" in reply
    assert session.active_topic == "small_talk"


@pytest.mark.parametrize("phrase", [
    "tuhada naam ki hai",
    "tera naam ki aa",
    "who are you",
])
def test_identity_queries_return_capabilities_reply(phrase):
    session = ConversationSession()
    session.start()
    reply = build_conversational_reply(phrase, session)
    assert reply == CAPABILITIES_REPLY
    assert session.active_topic == "capabilities"


# =====================================================================
# 3. Context Follow-ups ("Hor dasso", "Tell me more")
# =====================================================================

def test_context_followup_black_hole():
    session = ConversationSession()
    session.start()
    session.active_topic = "black_hole"
    reply = build_conversational_reply("hor dasso", session)
    assert reply == BLACK_HOLE_MORE_REPLY
    assert "Sagittarius A*" in reply


def test_context_followup_event_horizon():
    session = ConversationSession()
    session.start()
    session.active_topic = "event_horizon"
    reply = build_conversational_reply("tell me more", session)
    assert reply == EVENT_HORIZON_MORE_REPLY
    assert "time dilation" in reply


def test_context_followup_einstein():
    session = ConversationSession()
    session.start()
    session.active_topic = "einstein"
    reply = build_conversational_reply("thoda hor explain karo", session)
    assert reply == EINSTEIN_MORE_REPLY
    assert "Nobel Prize" in reply


# =====================================================================
# 4. Extended Exit Phrases
# =====================================================================

@pytest.mark.parametrize("exit_phrase", [
    "bye bye",
    "ok bye",
    "chalo bye",
    "chalo theek aa bye",
    "alvida",
])
def test_extended_exit_phrases_terminate_session(exit_phrase):
    session = ConversationSession()
    session.start()
    tts = FakeTTS()

    still = ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT(exit_phrase),
        tts_provider=tts,
        session=session,
    )
    assert still is False
    assert session.is_active() is False
    assert tts.spoken == [EXIT_REPLY]
    assert voice_state.snapshot()["state"] == VoiceState.STANDBY.value


# =====================================================================
# 5. HUD Text Command /api/command Conversational Routing
# =====================================================================

def test_api_command_routes_conversational_questions():
    client = TestClient(app)
    r = client.post("/api/command", headers=_auth(), json={"text": "Black hole ki hunda?"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["response"] == BLACK_HOLE_REPLY

    snap = conversation_state.snapshot()
    turns = snap["turns"]
    assert any("Black hole ki hunda?" in t["text"] for t in turns)
    assert any(BLACK_HOLE_REPLY in t["text"] for t in turns)


def test_api_command_routes_exit_phrases():
    client = TestClient(app)
    session = get_conversation_session()
    session.start()

    r = client.post("/api/command", headers=_auth(), json={"text": "bye nyra"})
    assert r.status_code == 200
    assert r.json()["response"] == EXIT_REPLY
    assert session.is_active() is False


def test_api_command_routes_how_are_you():
    client = TestClient(app)
    r = client.post("/api/command", headers=_auth(), json={"text": "Tussi kive ho?"})
    assert r.status_code == 200
    assert r.json()["response"] == HOW_ARE_YOU_REPLY


# =====================================================================
# 6. Extended Human Conversation Core Multi-Turn & Context Tests
# =====================================================================

def test_reciprocal_wellbeing_inquiry():
    session = ConversationSession()
    session.start()
    tts = FakeTTS()

    still = ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Tussi dasso"),
        tts_provider=tts,
        session=session,
    )
    assert still is True
    assert session.is_active() is True
    assert tts.spoken == [GREETING_RETURN_REPLY]
    # Wording moved to Majha Punjabi ("Main theek aan, Manjot. Dass, ki karna?").
    assert "theek aan" in GREETING_RETURN_REPLY and "ki karna" in GREETING_RETURN_REPLY


def test_day_plan_query():
    session = ConversationSession()
    session.start()
    tts = FakeTTS()

    still = ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Ajj ki plan hai?"),
        tts_provider=tts,
        session=session,
    )
    assert still is True
    assert session.is_active() is True
    assert tts.spoken == [DAY_PLAN_REPLY]


def test_capability_confirmation_app():
    session = ConversationSession()
    session.start()
    tts = FakeTTS()

    still = ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Chrome vi khol sakdi aa?"),
        tts_provider=tts,
        session=session,
    )
    assert still is True
    assert session.is_active() is True
    assert tts.spoken == [CAPABILITY_CONFIRM_APP_REPLY]


def test_black_hole_deepened_followups():
    session = ConversationSession()
    session.start()
    tts = FakeTTS()

    # Turn 1: Initial question
    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Black hole ki hunda?"),
        tts_provider=tts,
        session=session,
    )
    assert tts.spoken[-1] == BLACK_HOLE_REPLY

    # Turn 2: Formation follow-up
    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Eh kive bandi aa?"),
        tts_provider=tts,
        session=session,
    )
    assert tts.spoken[-1] == BLACK_HOLE_FORMATION_REPLY
    assert "supernova" in BLACK_HOLE_FORMATION_REPLY

    # Turn 3: Discovery / seeing follow-up
    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Eh kado discover hoya?"),
        tts_provider=tts,
        session=session,
    )
    assert tts.spoken[-1] == BLACK_HOLE_DISCOVERY_REPLY
    assert "Event Horizon Telescope" in BLACK_HOLE_DISCOVERY_REPLY

    # Turn 4: Singularity follow-up
    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Singularity ki hundi aa?"),
        tts_provider=tts,
        session=session,
    )
    assert tts.spoken[-1] == BLACK_HOLE_SINGULARITY_REPLY
    assert "infinite density" in BLACK_HOLE_SINGULARITY_REPLY
    assert session.is_active() is True


def test_einstein_deepened_followups():
    session = ConversationSession()
    session.start()
    tts = FakeTTS()

    # Turn 1: Who was Einstein
    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Einstein kaun si?"),
        tts_provider=tts,
        session=session,
    )
    assert tts.spoken[-1] == EINSTEIN_REPLY

    # Turn 2: E=mc^2
    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("E mc2 da ki matlab hai?"),
        tts_provider=tts,
        session=session,
    )
    assert tts.spoken[-1] == EINSTEIN_EMC2_REPLY
    assert "energy te mass" in EINSTEIN_EMC2_REPLY

    # Turn 3: Time dilation
    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Time dilation ki hunda aa?"),
        tts_provider=tts,
        session=session,
    )
    assert tts.spoken[-1] == TIME_DILATION_REPLY
    assert "time slow" in TIME_DILATION_REPLY

    # Turn 4: Gravitational waves
    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Gravitational waves ki hundiya ne?"),
        tts_provider=tts,
        session=session,
    )
    assert tts.spoken[-1] == GRAVITATIONAL_WAVES_REPLY
    assert "LIGO" in GRAVITATIONAL_WAVES_REPLY
    assert session.is_active() is True


@pytest.mark.parametrize("exit_phrase", [
    "bas ehna hi",
    "bas ho gaya",
    "shukriya bye",
    "chalo theek hai bye",
    "bye for now",
])
def test_extended_exit_phrases_phase1_additions(exit_phrase):
    session = ConversationSession()
    session.start()
    tts = FakeTTS()

    still = ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT(exit_phrase),
        tts_provider=tts,
        session=session,
    )
    assert still is False
    assert session.is_active() is False
    assert tts.spoken == [EXIT_REPLY]
    assert voice_state.snapshot()["state"] == VoiceState.STANDBY.value


@pytest.mark.parametrize("noise", [
    "huh",
    "ah",
    "er",
    "music",
    "silence",
    "...",
])
def test_expanded_ambiguous_noise_handling(noise):
    session = ConversationSession()
    session.start()
    tts = FakeTTS()
    ctx = FakeCommandContext()

    still = ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT(noise),
        tts_provider=tts,
        command_context=ctx,
        session=session,
    )
    assert still is True
    assert session.is_active() is True
    assert tts.spoken == [AMBIGUOUS_REPLY]
    assert ctx.opened_apps == []
    assert ctx.opened_urls == []

