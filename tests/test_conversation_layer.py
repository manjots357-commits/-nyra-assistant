"""
General conversational layer -- focused tests.

Covers app/ai/conversation.py (intent router, session/context, provider
boundary) and app/voice/wake_service.py::run_conversation_turn()'s
routing of each intent.

The key safety property proven here: a sentence only reaches the
command pipeline when the EXISTING app.ai.orchestrator.find_command()
registry genuinely matches it. Ordinary conversation that merely
mentions a command-ish word ("I opened Chrome earlier and it crashed")
routes to CONVERSATION, never COMMAND -- because this layer adds no
matching of its own and cannot widen the registry's narrow patterns.

No real audio/STT/TTS/LLM is used anywhere in this file.

Run with:
    pytest tests/test_conversation_layer.py -v
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

import app.voice.wake_service as ws  # noqa: E402
from app.ai.conversation import (  # noqa: E402
    AMBIGUOUS_REPLY,
    EXIT_REPLY,
    MAX_CONTEXT_TURNS,
    SMALL_TALK_REPLY,
    ConversationAIProvider,
    ConversationIntent,
    ConversationSession,
    NullConversationAIProvider,
    build_conversational_reply,
    classify_intent,
    get_conversation_ai_provider,
    get_conversation_session,
    reset_conversation_session,
)
from app.voice.state import VoiceState, voice_state  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    from app.ai.conversation import BrainConversationAIProvider
    monkeypatch.setattr(BrainConversationAIProvider, "is_configured", lambda self: False)
    reset_conversation_session()
    ws.FirstWakeGreeter.reset_process_state()
    voice_state.set_state(VoiceState.STANDBY)
    yield
    reset_conversation_session()
    ws.FirstWakeGreeter.reset_process_state()
    voice_state.set_state(VoiceState.STANDBY)


class FakeSTT:
    def __init__(self, transcript):
        self.transcript = transcript

    def transcribe(self, audio):
        return self.transcript


class FakeTTS:
    def __init__(self):
        self.spoken = []

    def speak(self, text):
        self.spoken.append(text)


class FakeCtx:
    def __init__(self):
        self.opened_apps = []
        self.opened_urls = []

    def open_application(self, name):
        self.opened_apps.append(name)

    def open_url(self, url):
        self.opened_urls.append(url)


def _record(duration, device_index=None, on_progress=None):
    return b"audio"


def _turn(transcript, session=None, ctx=None, tts=None):
    session = session or ConversationSession()
    if not session.is_active():
        session.start()
    tts = tts or FakeTTS()
    ctx = ctx or FakeCtx()
    still = ws.run_conversation_turn(
        record_fn=_record, stt_provider=FakeSTT(transcript),
        tts_provider=tts, command_context=ctx, session=session,
    )
    return still, tts, ctx, session


# =====================================================================
# Arbitrary general questions route to CONVERSATION (not commands)
# =====================================================================

@pytest.mark.parametrize("question", [
    "What is a black hole?",
    "black hole ki hunda?",
    "Who was Einstein?",
    "Te eh Einstein di relativity naal kive related aa?",
    "How does photosynthesis work?",
    "What's the capital of Japan?",
    "Explain recursion to me",
    "Should I learn Rust or Go next?",
    "Give me a plan for tomorrow",
    "Tell me something interesting about the ocean",
])
def test_arbitrary_general_questions_route_to_conversation(question):
    assert classify_intent(question) is ConversationIntent.CONVERSATION


def test_general_question_does_not_require_command_registry_match():
    """The whole point: NOT matching COMMAND_REGISTRY is fine -- it just
    means conversation, not an error and not a wrong action."""
    still, tts, ctx, _ = _turn("What is a black hole?")
    assert still is True
    assert ctx.opened_apps == [] and ctx.opened_urls == []
    assert len(tts.spoken) == 1


# =====================================================================
# Existing commands still route to the existing secure pipeline
# =====================================================================

@pytest.mark.parametrize("command_text", [
    "Chrome kholo", "YouTube kholo", "Episode 5 bana",
    "downloads folder kholo", "DaVinci kholo", "open chrome",
])
def test_real_commands_still_route_to_command_intent(command_text):
    assert classify_intent(command_text) is ConversationIntent.COMMAND


def test_real_command_executes_through_the_existing_pipeline():
    still, tts, ctx, _ = _turn("Chrome kholo")
    assert still is True  # conversation continues after a command
    assert ctx.opened_apps == ["chrome"]
    assert tts.spoken == ["Opening Chrome."]


def test_command_intent_uses_find_command_not_a_new_matcher():
    import inspect

    import app.ai.conversation as conv

    source = inspect.getsource(conv.classify_intent)
    assert "find_command" in source
    # No second registry/pattern list of its own.
    assert "COMMAND_REGISTRY" not in source
    assert "re.compile" not in source


# =====================================================================
# Conversation containing command-like words is NOT executed
# =====================================================================

@pytest.mark.parametrize("sentence", [
    "I opened Chrome earlier today and it crashed twice while I was working",
    "My youtube channel got two hundred views yesterday which felt great",
    "We watched a documentary about davinci and his notebooks last night",
    "The downloads on that website were really slow for some reason",
    "I was thinking about episode ideas for the series over the weekend",
])
def test_conversation_mentioning_command_words_is_not_a_command(sentence):
    assert classify_intent(sentence) is ConversationIntent.CONVERSATION


def test_conversation_mentioning_chrome_never_opens_chrome():
    still, tts, ctx, _ = _turn(
        "I opened Chrome earlier today and it crashed twice while I was working"
    )
    assert ctx.opened_apps == []
    assert still is True


# =====================================================================
# Ambiguous / garbled speech executes nothing
# =====================================================================

@pytest.mark.parametrize("transcript", ["", "Thank you.", "yeah", "um", "pardon", "hmm"])
def test_ambiguous_speech_asks_to_repeat_and_executes_nothing(transcript):
    assert classify_intent(transcript) is ConversationIntent.AMBIGUOUS
    still, tts, ctx, _ = _turn(transcript)
    assert tts.spoken == [AMBIGUOUS_REPLY]
    assert ctx.opened_apps == [] and ctx.opened_urls == []
    assert still is True  # stays in conversation so the user can retry


def test_garbled_transcript_never_opens_chrome():
    for transcript in ("", "Thank you.", "uh", "hmm"):
        _, _, ctx, _ = _turn(transcript)
        assert "chrome" not in ctx.opened_apps


# =====================================================================
# Context / multi-turn
# =====================================================================

def test_conversation_context_accumulates_across_turns():
    session = ConversationSession()
    session.start()
    for q in ("Who was Einstein?", "Where was he born?", "What about his theory?"):
        _turn(q, session=session)
    history = session.history()
    texts = [t.text for t in history]
    assert "Who was Einstein?" in texts
    assert "Where was he born?" in texts
    assert "What about his theory?" in texts
    # Both sides of each exchange are recorded, so a provider adapter
    # can resolve "he"/"his" against what was actually discussed.
    assert {t.role for t in history} == {"user", "cyber"}


def test_context_is_bounded_and_does_not_grow_forever():
    session = ConversationSession()
    session.start()
    for i in range(MAX_CONTEXT_TURNS * 3):
        session.add_turn("user", f"message {i}")
    assert len(session.history()) == MAX_CONTEXT_TURNS


def test_command_turns_are_not_added_to_conversation_context():
    """Commands go through the orchestrator; they aren't conversational
    context for an LLM to reason over."""
    session = ConversationSession()
    session.start()
    _turn("Chrome kholo", session=session)
    assert session.history() == []


def test_session_stays_active_across_multiple_turns():
    session = ConversationSession()
    session.start()
    for q in ("What is a black hole?", "Te event horizon ki hunda?", "And how do we see one?"):
        still, _, _, _ = _turn(q, session=session)
        assert still is True
        assert session.is_active() is True


# =====================================================================
# Session exit
# =====================================================================

@pytest.mark.parametrize("phrase", [
    "bye cyber", "Bye Cyber!", "good night cyber", "goodnight cyber",
    "stop listening", "conversation end", "that's all cyber",
])
def test_exit_phrases_end_the_session(phrase):
    assert classify_intent(phrase) is ConversationIntent.EXIT
    session = ConversationSession()
    session.start()
    still, tts, ctx, _ = _turn(phrase, session=session)
    assert still is False
    assert session.is_active() is False
    assert tts.spoken == [EXIT_REPLY]
    assert ctx.opened_apps == []


def test_session_ends_and_clears_context():
    session = ConversationSession()
    session.start()
    _turn("What is a black hole?", session=session)
    assert session.history() != []
    _turn("bye cyber", session=session)
    assert session.is_active() is False
    assert session.history() == []


def test_recording_failure_fails_closed_and_ends_the_session():
    """A broken mic must never leave Cyber stuck in a conversational
    loop holding the microphone."""
    from app.voice.errors import MicrophoneUnavailableError

    def _raise(duration, device_index=None, on_progress=None):
        raise MicrophoneUnavailableError("mic gone")

    session = ConversationSession()
    session.start()
    still = ws.run_conversation_turn(
        record_fn=_raise, stt_provider=FakeSTT("x"),
        tts_provider=FakeTTS(), command_context=FakeCtx(), session=session,
    )
    assert still is False
    assert session.is_active() is False


# =====================================================================
# Wake-loop integration: active session bypasses the wake word
# =====================================================================

class FakeProvider:
    def __init__(self, detected=True):
        self.detected = detected
        self.calls = 0

    def listen_once(self):
        self.calls += 1
        return self.detected


def test_active_session_skips_wake_word_detection():
    session = ConversationSession()
    session.start()
    provider = FakeProvider()
    turns = []

    ws.run_wake_loop_iteration(
        provider,
        session=session,
        conversation_turn_fn=lambda device_index=None, session=None: turns.append(1) or True,
    )

    assert turns == [1]
    assert provider.calls == 0  # wake word never checked -- already conversing


def test_inactive_session_still_requires_the_wake_word():
    session = ConversationSession()  # not started
    provider = FakeProvider(detected=False)
    turns = []

    result = ws.run_wake_loop_iteration(
        provider,
        session=session,
        conversation_turn_fn=lambda device_index=None, session=None: turns.append(1) or True,
    )

    assert result is False
    assert turns == []
    assert provider.calls == 1  # normal wake-word listening


def test_first_wake_greeting_opens_the_conversation_session():
    from app.voice.wake_service import FirstWakeGreeter

    session = ConversationSession()
    greeter = FirstWakeGreeter()

    ws.run_wake_loop_iteration(
        FakeProvider(detected=True),
        greeter=greeter,
        session=session,
        first_wake_turn_fn=lambda device_index=None: None,
    )

    assert session.is_active() is True  # follow-ups need no wake word


def test_conversation_turn_ending_returns_to_wake_word_listening():
    session = ConversationSession()
    session.start()
    provider = FakeProvider(detected=False)

    # Turn reports the session ended...
    ws.run_wake_loop_iteration(
        provider, session=session,
        conversation_turn_fn=lambda device_index=None, session=None: False,
    )
    session.end()

    # ...so the next iteration goes back to wake-word detection.
    ws.run_wake_loop_iteration(provider, session=session)
    assert provider.calls == 1


# =====================================================================
# Provider boundary -- never fabricates
# =====================================================================

def test_null_provider_reports_not_configured_when_no_api_key(monkeypatch):
    """Settings is a frozen dataclass -- swap in a replace()'d copy on
    the module, the established pattern in this project's tests."""
    import dataclasses

    import app.ai.conversation as conv

    monkeypatch.setattr(conv, "settings", dataclasses.replace(conv.settings, ai_api_key=""))
    provider = NullConversationAIProvider()
    result = provider.reply("What is a black hole?", [])
    assert result.ok is False
    assert result.status == "PROVIDER_NOT_CONFIGURED"


def test_null_provider_reports_not_implemented_when_a_key_is_configured(monkeypatch):
    """Even WITH a key set, it must not pretend to answer -- no real LLM
    client exists in this build."""
    import dataclasses

    import app.ai.conversation as conv

    monkeypatch.setattr(
        conv, "settings", dataclasses.replace(conv.settings, ai_api_key="test-key-not-real")
    )
    result = NullConversationAIProvider().reply("What is a black hole?", [])
    assert result.ok is False
    assert result.status == "NOT_IMPLEMENTED"


def test_null_provider_never_returns_success(monkeypatch):
    import dataclasses

    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("AI_API_KEY", "")
    import app.ai.conversation as conv
    monkeypatch.setattr(
        conv, "settings", dataclasses.replace(conv.settings, ai_api_key="", gemini_api_key="", anthropic_api_key="", openai_api_key="")
    )
    provider = get_conversation_ai_provider()
    result = provider.reply("Anything at all", [])
    assert result.ok is False
    assert result.status in ("PROVIDER_NOT_CONFIGURED", "NOT_IMPLEMENTED")


def test_general_question_reply_is_honest_not_fabricated():
    reply = build_conversational_reply("What is the current price of gold?")
    lowered = reply.lower()
    assert (
        "ai provider" in lowered
        or "not implemented" in lowered
        or "reliable web sources" in lowered
        or "searched the web" in lowered
    )
    # Must not invent a figure/answer.
    assert "$" not in reply


def test_provider_interface_is_provider_independent():
    """A real Anthropic/OpenAI/Gemini adapter can be dropped in later
    by implementing this interface -- nothing else needs to change."""
    assert hasattr(ConversationAIProvider, "is_configured")
    assert hasattr(ConversationAIProvider, "reply")
    assert issubclass(NullConversationAIProvider, ConversationAIProvider)


def test_no_hardcoded_provider_sdk_imports():
    import inspect

    import app.ai.conversation as conv

    source = inspect.getsource(conv)
    for forbidden in ("import anthropic", "import openai", "google.generativeai", "requests.post("):
        assert forbidden not in source


# =====================================================================
# Small talk (local fast path, no provider needed)
# =====================================================================

@pytest.mark.parametrize("phrase", [
    "I'm good", "I am fine", "main theek aa", "I'm doing great", "I'm okay",
])
def test_small_talk_gets_a_warm_local_reply(phrase):
    assert build_conversational_reply(phrase) == SMALL_TALK_REPLY


def test_replies_are_not_robotic():
    for reply in (SMALL_TALK_REPLY, AMBIGUOUS_REPLY, EXIT_REPLY):
        lowered = reply.lower()
        assert "command received" not in lowered
        assert "how may i assist" not in lowered
        assert "processing your request" not in lowered


# =====================================================================
# Security: nothing here weakens the existing controls
# =====================================================================

def test_conversation_layer_never_bypasses_the_orchestrator():
    import inspect

    import app.ai.conversation as conv

    source = inspect.getsource(conv)
    for forbidden in ("resolve_pending_confirmation", "command.handle", ".handle(", "DEFAULT_TOOL_LEVELS"):
        assert forbidden not in source


def test_conversation_turn_routes_commands_through_build_response():
    import inspect

    source = inspect.getsource(ws.run_conversation_turn)
    assert "_build_response(" in source
    assert "execute_command(" not in source  # goes through the existing glue, not a direct call


def test_no_shell_or_unsafe_execution_in_conversation_layer():
    import inspect

    import app.ai.conversation as conv

    source = inspect.getsource(conv)
    for forbidden in ("subprocess", "os.system(", "eval(", "exec(", "shell=True"):
        assert forbidden not in source


def test_confirm_required_command_still_requires_confirmation_in_conversation():
    """A CONFIRM_REQUIRED command spoken mid-conversation must still be
    gated -- the conversation layer routes it through the same
    orchestrator, which intercepts it before any handler runs."""
    from app.security.confirmation import get_confirmation_store, reset_confirmation_store

    reset_confirmation_store()
    try:
        still, tts, ctx, _ = _turn("episode 9 nu youtube publish karo")
        assert still is True
        assert "confirm" in tts.spoken[0].lower()
        # Nothing was published/executed -- a confirmation is now pending.
        assert get_confirmation_store().get() is not None
    finally:
        reset_confirmation_store()


# =====================================================================
# State separation (conversation context is its own thing)
# =====================================================================

def test_conversation_context_is_separate_from_episode_session_context():
    from app.knowledge.session import get_session_context

    session = ConversationSession()
    session.start()
    session.add_turn("user", "What is a black hole?")

    episode_ctx = get_session_context()
    assert not hasattr(episode_ctx, "turns")
    assert getattr(episode_ctx, "active_episode", None) is None


def test_conversation_module_does_not_write_persistent_memory():
    """Checks real import/call patterns -- the module docstring
    legitimately *names* app.memory.tools when explaining what it
    deliberately does NOT touch, which must not false-positive here."""
    import inspect

    import app.ai.conversation as conv

    source = inspect.getsource(conv)
    for forbidden in ("from app.memory", "import app.memory", "remember(", "save_episode("):
        assert forbidden not in source


def test_module_singleton_session_is_reusable_and_resettable():
    session = get_conversation_session()
    session.start()
    session.add_turn("user", "hello")
    assert session.is_active() is True
    reset_conversation_session()
    assert get_conversation_session().is_active() is False
    assert get_conversation_session().history() == []
