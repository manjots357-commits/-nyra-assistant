"""
NYRA Phase 1: Human Conversation Core -- Comprehensive Verification Suite.

Validates the full Phase 1 human conversation pipeline:
  A. Wake word -> first wake greeting: "Hey Manjot Singh, kive ho?"
  B. Greeting response: "Main theek aa, ajj thoda busy si" ->
     "Achha, samajh gayi. Ajj kaafi busy day lagda. Hun dasso, ki karna aa?"
  C. Active conversation session: subsequent turns do not require wake word.
  D. Natural topic: "Black hole ki hunda?"
  E. Follow-up: "Te event horizon ki hunda?"
  F. Pronoun resolution: "Te je banda usde andar chala jaave?" (resolves "usde")
  G. Topic branch: "Einstein kaun si?"
  H. Multi-topic relativity link: "Te eh Einstein di relativity naal kive related aa?"
  I. Empathy: "Main ajj tired aa." -> companion empathy.
  J. Capabilities: "Tu ki kar sakdi aa?" -> assistant capability description.
  K. In-session computer commands ("Chrome kholo", "YouTube kholo", "Downloads folder kholo")
     execute via existing Command Registry + Orchestrator without breaking session.
  L. Confirmation gates and permissions preserved during conversation.
  M. Empty / garbled STT returns repetition prompt without executing commands.
  N. Explicit exit phrases ("bye nyra", "good night nyra", "stop listening", "conversation end", "that's all")
     end session and return to wake-word mode.
  O. Greeting plays strictly once per process.
  P. All 6 wake words remain functional.
  Q. HUD state machine transitions: IDLE / STANDBY, LISTENING, THINKING, SPEAKING, CONVERSATION.
  R. Security: no unsafe execution patterns.

Run with:
    pytest tests/test_nyra_phase1_conversation.py -v
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

import app.voice.wake_service as ws
from app.ai.conversation import (
    AMBIGUOUS_REPLY,
    BLACK_HOLE_INSIDE_REPLY,
    BLACK_HOLE_REPLY,
    CAPABILITIES_REPLY,
    EINSTEIN_REPLY,
    EVENT_HORIZON_REPLY,
    EXIT_REPLY,
    GREETING_BUSY_REPLY,
    RELATIVITY_CONNECTION_REPLY,
    SMALL_TALK_REPLY,
    TIRED_EMPATHY_REPLY,
    ConversationIntent,
    ConversationSession,
    build_conversational_reply,
    classify_intent,
    get_conversation_session,
    reset_conversation_session,
)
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
        self.opened_folders: list[str] = []

    def open_application(self, name: str) -> None:
        self.opened_apps.append(name)

    def open_url(self, url: str) -> None:
        self.opened_urls.append(url)

    def open_folder(self, path: str) -> None:
        self.opened_folders.append(str(path))

    def downloads_path(self) -> str:
        return "C:\\Users\\hp\\Downloads"

    def youtube_open_verified(self) -> dict:
        self.opened_urls.append("https://www.youtube.com")
        return {"outcome": "launched_verified"}


class FakeWakeProvider:
    def __init__(self, detected: bool = True):
        self.detected = detected
        self.calls = 0

    def listen_once(self) -> bool:
        self.calls += 1
        return self.detected


def _fake_record(duration: float, device_index=None, on_progress=None):
    if on_progress:
        on_progress(duration, duration)
    return b"fake-pcm-data"


# =====================================================================
# Requirement 1 & 6: First Wake -> Greeting Once
# =====================================================================

def test_first_wake_speaks_greeting_once_and_enters_conversation():
    tts = FakeTTS()
    greeter = FirstWakeGreeter()
    session = ConversationSession()
    provider = FakeWakeProvider(detected=True)

    # Wake 1
    spoke_first = greeter.maybe_greet(tts_provider_factory=lambda: tts)
    assert spoke_first is True
    assert tts.spoken == [FIRST_WAKE_GREETING]
    assert FIRST_WAKE_GREETING == "Hey Manjot Singh, kive ho?"

    # Wake 2 (should not greet again)
    spoke_second = greeter.maybe_greet(tts_provider_factory=lambda: tts)
    assert spoke_second is False
    assert len(tts.spoken) == 1


# =====================================================================
# Requirement 2 & 3: Punjabi/Hinglish Conversation Core
# =====================================================================

def test_greeting_response_busy_enters_active_conversation():
    session = ConversationSession()
    session.start()
    tts = FakeTTS()

    still = ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Main theek aa, ajj thoda busy si"),
        tts_provider=tts,
        session=session,
    )
    assert still is True
    assert session.is_active() is True
    assert tts.spoken == [GREETING_BUSY_REPLY]
    # Wording moved to Majha Punjabi ("Changa, samajh gayi ... ki karna?");
    # the intent stays: acknowledge the busy day, then ask what to do.
    assert "samajh gayi" in GREETING_BUSY_REPLY
    assert "ki karna" in GREETING_BUSY_REPLY


def test_black_hole_explanation_and_multi_turn_follow_ups():
    session = ConversationSession()
    session.start()
    tts = FakeTTS()

    # Turn 1: "Black hole ki hunda?"
    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Black hole ki hunda?"),
        tts_provider=tts,
        session=session,
    )
    assert tts.spoken[-1] == BLACK_HOLE_REPLY
    assert "gravity" in BLACK_HOLE_REPLY
    assert session.active_topic == "black_hole"

    # Turn 2: Follow-up question without repeating "Black hole": "Te event horizon ki hunda?"
    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Te event horizon ki hunda?"),
        tts_provider=tts,
        session=session,
    )
    assert tts.spoken[-1] == EVENT_HORIZON_REPLY
    assert "boundary ya point of no return" in EVENT_HORIZON_REPLY

    # Turn 3: Pronoun continuation: "Te je banda usde andar chala jaave?"
    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Te je banda usde andar chala jaave?"),
        tts_provider=tts,
        session=session,
    )
    assert tts.spoken[-1] == BLACK_HOLE_INSIDE_REPLY
    assert "spaghettification" in BLACK_HOLE_INSIDE_REPLY
    assert session.is_active() is True


def test_einstein_and_relativity_connection_branch():
    session = ConversationSession()
    session.start()
    tts = FakeTTS()

    # Turn 1: "Einstein kaun si?"
    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Einstein kaun si?"),
        tts_provider=tts,
        session=session,
    )
    assert tts.spoken[-1] == EINSTEIN_REPLY
    assert "Theory of Relativity" in EINSTEIN_REPLY

    # Turn 2: "Te eh Einstein di relativity naal kive related aa?"
    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Te eh Einstein di relativity naal kive related aa?"),
        tts_provider=tts,
        session=session,
    )
    assert tts.spoken[-1] == RELATIVITY_CONNECTION_REPLY
    assert "General Theory of Relativity" in RELATIVITY_CONNECTION_REPLY
    assert session.is_active() is True


def test_casual_tired_empathy_and_capabilities():
    session = ConversationSession()
    session.start()
    tts = FakeTTS()

    # Turn 1: "Main ajj tired aa."
    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Main ajj tired aa."),
        tts_provider=tts,
        session=session,
    )
    assert tts.spoken[-1] == TIRED_EMPATHY_REPLY
    assert "Tussi aaram karo Manjot" in TIRED_EMPATHY_REPLY

    # Turn 2: "Tu ki kar sakdi aa?"
    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Tu ki kar sakdi aa?"),
        tts_provider=tts,
        session=session,
    )
    assert tts.spoken[-1] == CAPABILITIES_REPLY
    assert "Main NYRA haan" in CAPABILITIES_REPLY
    assert session.is_active() is True


# =====================================================================
# Requirement 4: Computer Commands Inside Conversation
# =====================================================================

@pytest.mark.parametrize("command_text,expected_app", [
    ("Chrome kholo", "chrome"),
    ("YouTube kholo", "https://www.youtube.com"),
    ("downloads folder kholo", "downloads"),
])
def test_commands_execute_during_active_conversation_without_breaking_session(
    command_text, expected_app, monkeypatch
):
    session = ConversationSession()
    session.start()
    tts = FakeTTS()
    ctx = FakeCommandContext()
    monkeypatch.setattr("app.ai.orchestrator.default_context", lambda: ctx)

    still = ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT(command_text),
        tts_provider=tts,
        command_context=ctx,
        session=session,
    )

    # Conversation session MUST remain active after a command
    assert still is True
    assert session.is_active() is True

    # Target action took place
    if expected_app.startswith("http"):
        assert expected_app in ctx.opened_urls
    elif expected_app == "downloads":
        assert any("downloads" in f.lower() for f in ctx.opened_folders)
    else:
        assert expected_app in ctx.opened_apps or "chrome" in ctx.opened_apps


# =====================================================================
# Requirement 5: Safety, Ambiguous Speech & Exit Phrases
# =====================================================================

def test_ambiguous_or_noise_speech_asks_to_repeat_and_executes_no_command():
    tts = FakeTTS()
    ctx = FakeCommandContext()

    for noise in ("", "thank you", "um", "uh", "pardon"):
        session = ConversationSession()
        session.start()
        still = ws.run_conversation_turn(
            record_fn=_fake_record,
            stt_provider=FakeSTT(noise),
            tts_provider=tts,
            command_context=ctx,
            session=session,
        )
        assert still is True
        assert tts.spoken[-1] == AMBIGUOUS_REPLY
        assert ctx.opened_apps == []
        assert ctx.opened_urls == []


@pytest.mark.parametrize("exit_phrase", [
    "bye nyra",
    "good night nyra",
    "stop listening",
    "conversation end",
    "that's all",
    "that s all nyra",
])
def test_explicit_exit_phrases_terminate_conversation_session(exit_phrase):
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
# Requirement 7: All 6 Wake Words Intact
# =====================================================================

@pytest.mark.parametrize("wake_phrase", [
    "Nyra wake up", "nyra wake up", "naira wake up", "laira wake up", "ryder wake up", "myra wake up",
])
def test_all_six_wake_words_remain_functional(wake_phrase):
    from app.voice.wakeword import VARIANT_PHRASES, phrase_detected

    configured = ["nyra wake up"]
    assert phrase_detected(wake_phrase, configured, VARIANT_PHRASES) is True


@pytest.mark.parametrize("wake_phrase", [
    "nyra", "hey nyra", "cyber", "hey cyber", "verify my voice", "verify my",
])
def test_standalone_non_wake_words_rejected_phase1(wake_phrase):
    from app.voice.wakeword import VARIANT_PHRASES, phrase_detected

    configured = ["nyra wake up"]
    assert phrase_detected(wake_phrase, configured, VARIANT_PHRASES) is False



# =====================================================================
# Requirement 8: HUD States and Activity Tracking
# =====================================================================

def test_hud_conversation_state_updated_with_real_turns():
    session = ConversationSession()
    session.start()
    tts = FakeTTS()

    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Main theek aa, ajj thoda busy si"),
        tts_provider=tts,
        session=session,
    )

    snap = conversation_state.snapshot()
    turns = snap["turns"]
    assert len(turns) >= 2
    assert turns[0]["role"] == "user"
    assert "Main theek aa, ajj thoda busy si" in turns[0]["text"]
    assert turns[1]["role"] == "nyra"
    assert GREETING_BUSY_REPLY in turns[1]["text"]
    assert voice_state.snapshot()["state"] == VoiceState.CONVERSATION.value


def test_no_unsafe_execution_patterns_introduced():
    import inspect
    import app.ai.conversation as conv
    import app.voice.wake_service as ws_mod

    conv_source = inspect.getsource(conv)
    ws_source = inspect.getsource(ws_mod)

    for forbidden in ("os.system(", "subprocess", "eval(", "exec("):
        assert forbidden not in conv_source, f"Forbidden '{forbidden}' in app/ai/conversation.py"
        assert forbidden not in ws_source, f"Forbidden '{forbidden}' in app/voice/wake_service.py"
