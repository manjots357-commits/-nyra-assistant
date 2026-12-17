"""
Tests for continuous speech capture feature:
- When wake-word transcript contains trailing text after wake word, extract and use it directly
- When wake-word transcript contains ONLY wake word, preserve existing behavior
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app.voice.wake_service as ws
from app.ai.conversation import (
    AMBIGUOUS_REPLY,
    ConversationIntent,
    ConversationSession,
    classify_intent,
    reset_conversation_session,
)
from app.voice.state import VoiceState, voice_state
from app.voice.wakeword import WhisperWakeWordProvider


def _reset_state():
    reset_conversation_session()
    ws.FirstWakeGreeter.reset_process_state()
    voice_state.reset()


class FakeSTTWithTranscriptControl:
    """Fake STT that returns controlled transcripts for testing."""

    def __init__(self, wake_transcript="", command_transcript=""):
        self.wake_transcript = wake_transcript
        self.command_transcript = command_transcript
        self.wake_call_count = 0
        self.command_call_count = 0

    def transcribe(self, audio, initial_prompt=None):
        # Determine if this is a wake-word call or command call based on call count
        if initial_prompt is None or initial_prompt == "":
            # This is likely a command call (conversation turn)
            self.command_call_count += 1
            return self.command_transcript
        else:
            # This is likely a wake-word call (has biased prompt)
            self.wake_call_count += 1
            return self.wake_transcript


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
    return b"fake-audio"


def _turn_with_wake_service(transcript_after_wake, session=None, tts=None, ctx=None, stt_provider=None, wake_phrase="hey cyber"):
    """Simulate a wake-word detection followed by command processing."""
    session = session or ConversationSession()
    if session.is_active():
        session.end()
    tts = tts or FakeTTS()
    ctx = ctx or FakeCtx()
    wake_full = f"{wake_phrase} {transcript_after_wake}".strip()
    stt = stt_provider or FakeSTTWithTranscriptControl(
        wake_transcript=wake_full,
        command_transcript=transcript_after_wake,
    )

    class MockWakeWordProvider:
        def listen_once(self):
            return True, wake_full

    def _mock_record(*args, **kwargs):
        return b"fake-audio"

    still = ws.run_wake_loop_iteration(
        provider=MockWakeWordProvider(),
        device_index=None,
        greeter=ws.first_wake_greeter,
        session=session,
        tts_provider_factory=lambda: tts,
        command_context=ctx,
        first_wake_turn_fn=lambda **kwargs: ws.run_first_wake_turn(
            record_fn=_mock_record,
            stt_provider=stt,
            tts_provider=tts,
            command_context=ctx,
            **kwargs,
        ),
    )

    return still, tts, ctx, session


def test_wake_word_with_trailing_text_uses_direct_command():
    """Test that 'hey cyber open chrome' uses 'open chrome' directly without new recording."""
    _reset_state()

    still, tts, ctx, session = _turn_with_wake_service("open chrome")

    # Should have processed the command directly
    assert ctx.opened_apps == ["chrome"], f"Expected chrome to be opened, got {ctx.opened_apps}"
    # Should have spoken the command response
    assert len(tts.spoken) > 0, "Should have spoken a response"
    # Session should still be active (conversation continues)
    assert still is True, "Session should remain active after command"


def test_wake_word_without_trailing_text_uses_normal_flow():
    """Test that 'hey cyber' alone triggers normal recording flow."""
    _reset_state()

    still, tts, ctx, session = _turn_with_wake_service(
        "",
        stt_provider=FakeSTTWithTranscriptControl(
            wake_transcript="hey cyber",
            command_transcript="open chrome",  # This would be used in normal flow
        ),
    )

    # Should have opened chrome via normal flow
    assert ctx.opened_apps == ["chrome"], f"Expected chrome to be opened via normal flow, got {ctx.opened_apps}"
    # Should have spoken the command response
    assert len(tts.spoken) > 0, "Should have spoken a response"


def test_first_wake_greeting_with_trailing_text():
    """Test first wake word with trailing text works with greeting."""
    _reset_state()
    ws.FirstWakeGreeter.reset_process_state()

    still, tts, ctx, session = _turn_with_wake_service("open chrome")

    # Should have spoken greeting first
    assert any("kive ho?" in spoken for spoken in tts.spoken), "Should have spoken first wake greeting"
    # Should have opened chrome
    assert ctx.opened_apps == ["chrome"], f"Expected chrome to be opened, got {ctx.opened_apps}"


def test_various_wake_phrases_with_trailing_text():
    """Test different wake phrases with trailing text."""
    test_cases = [
        ("hey cyber", "open chrome"),
        ("hey cyber", "open chrome"),
        ("cyber", "open chrome"),
        ("cyber", "open chrome")
    ]

    for wake_phrase, command in test_cases:
        _reset_state()

        still, tts, ctx, session = _turn_with_wake_service(
            command,
            wake_phrase=wake_phrase,
            stt_provider=FakeSTTWithTranscriptControl(
                wake_transcript=f"{wake_phrase} {command}",
                command_transcript=command
            )
        )

        # Should have opened chrome via direct command usage
        assert ctx.opened_apps == ["chrome"], f"Failed for {wake_phrase} {command}"
        assert still is True, f"Session should remain active for {wake_phrase} {command}"


if __name__ == "__main__":
    test_wake_word_with_trailing_text_uses_direct_command()
    test_wake_word_without_trailing_text_uses_normal_flow()
    test_first_wake_greeting_with_trailing_text()
    test_various_wake_phrases_with_trailing_text()
    print("All tests passed!")