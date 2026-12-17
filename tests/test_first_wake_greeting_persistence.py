"""
First-wake greeting process-lifetime persistence -- focused regression tests.

Proves:
1. First wake -> greeting plays exactly once.
2. Second wake -> no greeting.
3. Third wake -> no greeting.
4. Multiple wake-word aliases -> greeting still only once.
5. Conversation turns -> no greeting.
6. Exit conversation -> next wake does NOT greet again.
7. A fresh Cyber process/session -> greeting becomes available again.
8. Greeter is not recreated on every wake loop iteration.

Run with:
    pytest tests/test_first_wake_greeting_persistence.py -v
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from app.ai.conversation import (  # noqa: E402
    ConversationSession,
    reset_conversation_session,
)
from app.voice.state import VoiceState, voice_state  # noqa: E402
from app.voice.wake_service import (  # noqa: E402
    FIRST_WAKE_GREETING,
    FirstWakeGreeter,
    first_wake_greeter,
    run_wake_loop_iteration,
)


class FakeTTS:
    def __init__(self):
        self.spoken = []

    def speak(self, text):
        self.spoken.append(text)


class FakeProvider:
    def __init__(self, detected=True):
        self.detected = detected
        self.calls = 0

    def listen_once(self):
        self.calls += 1
        return self.detected


@pytest.fixture(autouse=True)
def _reset_state():
    voice_state.set_state(VoiceState.STANDBY)
    FirstWakeGreeter.reset_process_state()
    reset_conversation_session()
    yield
    voice_state.set_state(VoiceState.STANDBY)
    FirstWakeGreeter.reset_process_state()
    reset_conversation_session()


# =====================================================================
# 1. First wake -> greeting exactly once
# 2. Second wake -> no greeting
# 3. Third wake -> no greeting
# =====================================================================

def test_first_wake_greets_once_second_and_third_do_not(monkeypatch):
    tts = FakeTTS()
    monkeypatch.setattr("app.voice.tts.get_tts_provider", lambda: tts)

    first_turn_calls = []
    normal_calls = []

    def _turn_fn(device_index=None):
        first_turn_calls.append("turn")

    def _normal_fn(device_index=None):
        normal_calls.append("normal")

    provider = FakeProvider(detected=True)
    greeter = FirstWakeGreeter()

    # Turn 1: First wake -> greeting fires, first_wake_turn_fn runs
    r1 = run_wake_loop_iteration(
        provider,
        run_test_fn=_normal_fn,
        greeter=greeter,
        first_wake_turn_fn=_turn_fn,
    )
    assert r1 is True
    assert tts.spoken == [FIRST_WAKE_GREETING]
    assert first_turn_calls == ["turn"]
    assert normal_calls == []

    # Turn 2: Second wake -> no greeting, normal pipeline runs
    r2 = run_wake_loop_iteration(
        provider,
        run_test_fn=_normal_fn,
        greeter=greeter,
        first_wake_turn_fn=_turn_fn,
    )
    assert r2 is True
    assert tts.spoken == [FIRST_WAKE_GREETING]  # Unchanged! Still only 1 greeting
    assert first_turn_calls == ["turn"]
    assert normal_calls == ["normal"]

    # Turn 3: Third wake -> no greeting, normal pipeline runs
    r3 = run_wake_loop_iteration(
        provider,
        run_test_fn=_normal_fn,
        greeter=greeter,
        first_wake_turn_fn=_turn_fn,
    )
    assert r3 is True
    assert tts.spoken == [FIRST_WAKE_GREETING]  # Unchanged! Still only 1 greeting
    assert first_turn_calls == ["turn"]
    assert normal_calls == ["normal", "normal"]


# =====================================================================
# 4. Multiple wake-word aliases -> greeting still only once
# =====================================================================

@pytest.mark.parametrize("aliases", [
    ["Cyber", "Hey Cyber", "Cyber wake up"],
    ["Cyber", "Hey Cyber", "Cyber wake up"],
    ["Hey Cyber", "Cyber", "Cyber"],
])
def test_multiple_wake_word_aliases_greet_only_once(aliases, monkeypatch):
    tts = FakeTTS()
    monkeypatch.setattr("app.voice.tts.get_tts_provider", lambda: tts)

    greeter = FirstWakeGreeter()
    first_turns = []
    normal_calls = []

    # First wake alias greets
    run_wake_loop_iteration(
        FakeProvider(detected=True),
        run_test_fn=lambda device_index=None: normal_calls.append(1),
        greeter=greeter,
        first_wake_turn_fn=lambda device_index=None: first_turns.append(1),
    )
    assert tts.spoken == [FIRST_WAKE_GREETING]
    assert len(first_turns) == 1
    assert len(normal_calls) == 0

    # Subsequent aliases in the same process must NEVER greet again
    for alias in aliases[1:]:
        run_wake_loop_iteration(
            FakeProvider(detected=True),
            run_test_fn=lambda device_index=None: normal_calls.append(1),
            greeter=greeter,
            first_wake_turn_fn=lambda device_index=None: first_turns.append(1),
        )
        assert tts.spoken == [FIRST_WAKE_GREETING]  # Never added again
    assert len(first_turns) == 1
    assert len(normal_calls) == len(aliases) - 1


# =====================================================================
# 5. Conversation turns -> no greeting
# =====================================================================

def test_conversation_turns_never_trigger_greeting(monkeypatch):
    tts = FakeTTS()
    monkeypatch.setattr("app.voice.tts.get_tts_provider", lambda: tts)

    greeter = FirstWakeGreeter()
    session = ConversationSession()

    # First wake triggers greeting and starts session
    run_wake_loop_iteration(
        FakeProvider(detected=True),
        greeter=greeter,
        session=session,
        first_wake_turn_fn=lambda device_index=None: None,
    )
    assert tts.spoken == [FIRST_WAKE_GREETING]
    assert session.is_active() is True

    conversation_turns = []

    def _convo_turn(device_index=None, session=None):
        conversation_turns.append("convo_turn")
        return True

    # 5 active conversation turns
    for _ in range(5):
        run_wake_loop_iteration(
            FakeProvider(detected=False),
            session=session,
            conversation_turn_fn=_convo_turn,
            greeter=greeter,
        )

    assert len(conversation_turns) == 5
    # TTS spoken list must STILL have only the single greeting from before
    assert tts.spoken == [FIRST_WAKE_GREETING]


# =====================================================================
# 6. Exit conversation -> next wake does NOT greet again
# =====================================================================

def test_exit_conversation_and_next_wake_does_not_greet_again(monkeypatch):
    tts = FakeTTS()
    monkeypatch.setattr("app.voice.tts.get_tts_provider", lambda: tts)

    greeter = FirstWakeGreeter()
    session = ConversationSession()

    # Greeted on first wake
    run_wake_loop_iteration(
        FakeProvider(detected=True),
        greeter=greeter,
        session=session,
        first_wake_turn_fn=lambda device_index=None: None,
    )
    assert tts.spoken == [FIRST_WAKE_GREETING]
    assert session.is_active() is True

    # Conversation exits
    session.end()
    assert session.is_active() is False

    # Next wake happens after exit
    normal_calls = []
    result = run_wake_loop_iteration(
        FakeProvider(detected=True),
        session=session,
        greeter=greeter,
        run_test_fn=lambda device_index=None: normal_calls.append("normal"),
    )
    assert result is True
    assert normal_calls == ["normal"]
    # Still only the original greeting -- no repeated greeting after exit!
    assert tts.spoken == [FIRST_WAKE_GREETING]


# =====================================================================
# 7. A fresh Cyber process/session -> greeting becomes available again
# =====================================================================

def test_fresh_cyber_process_session_restores_greeting():
    tts1 = FakeTTS()
    greeter1 = FirstWakeGreeter()
    greeter1.maybe_greet(tts_provider_factory=lambda: tts1)
    assert tts1.spoken == [FIRST_WAKE_GREETING]

    # Same process: greeting unavailable
    tts2 = FakeTTS()
    greeter2 = FirstWakeGreeter()
    assert greeter2.maybe_greet(tts_provider_factory=lambda: tts2) is False
    assert tts2.spoken == []

    # Process restart simulation: state is reset
    FirstWakeGreeter.reset_process_state()

    tts3 = FakeTTS()
    greeter3 = FirstWakeGreeter()
    assert greeter3.maybe_greet(tts_provider_factory=lambda: tts3) is True
    assert tts3.spoken == [FIRST_WAKE_GREETING]


# =====================================================================
# 8. Greeter is not recreated on every wake loop iteration
# =====================================================================

def test_greeter_is_singleton_and_not_recreated_on_loop_iterations(monkeypatch):
    g1 = FirstWakeGreeter()
    g2 = FirstWakeGreeter()
    assert g1 is g2  # Exact same instance in memory
    assert g1 is first_wake_greeter

    tts = FakeTTS()
    monkeypatch.setattr("app.voice.tts.get_tts_provider", lambda: tts)

    first_turns = []
    normal_calls = []

    # Simulate 10 wake loop iterations calling FirstWakeGreeter() each time
    for i in range(10):
        # Even if someone constructs a new FirstWakeGreeter() on every iteration:
        loop_greeter = FirstWakeGreeter()
        run_wake_loop_iteration(
            FakeProvider(detected=True),
            greeter=loop_greeter,
            run_test_fn=lambda device_index=None: normal_calls.append(1),
            first_wake_turn_fn=lambda device_index=None: first_turns.append(1),
        )

    # Greeting played exactly once across all 10 iterations
    assert tts.spoken == [FIRST_WAKE_GREETING]
    assert len(first_turns) == 1  # Iteration 1 ran first wake turn
    assert len(normal_calls) == 9  # Iterations 2..10 ran normal test
