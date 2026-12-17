import pytest

from app.ai.conversation import (
    ConversationIntent,
    ConversationSession,
    ResponseBehavior,
    classify_intent,
    classify_response_behavior,
    build_conversational_reply,
    BLACK_HOLE_REPLY,
    EVENT_HORIZON_REPLY,
    BLACK_HOLE_MORE_REPLY,
    EVENT_HORIZON_MORE_REPLY,
    HOW_ARE_YOU_REPLY,
    DAY_PLAN_REPLY,
)
import app.voice.wake_service as ws


class FakeTTS:
    def __init__(self):
        self.spoken = []

    def speak(self, text):
        self.spoken.append(text)


class FakeSTT:
    def __init__(self, transcript):
        self.transcript = transcript

    def transcribe(self, audio, initial_prompt=""):
        return self.transcript


class FakeCommandContext:
    def __init__(self):
        self.opened_apps = []
        self.opened_urls = []
        self.opened_folders = []
        self.volume = 50

    def open_application(self, app_name):
        self.opened_apps.append(app_name)

    def open_url(self, url):
        self.opened_urls.append(url)

    def open_folder(self, path):
        self.opened_folders.append(path)

    def downloads_path(self):
        return "/fake/downloads"

    def get_system_status(self):
        return {"cpu_percent": 10.0, "ram_percent": 25.0}

    def now(self):
        from datetime import datetime, timezone
        return datetime.now(timezone.utc)

    def browser_open(self):
        pass

    def browser_close(self):
        pass

    def browser_navigate(self, target):
        return target

    def browser_search(self, q):
        return q

    def browser_read_page(self):
        return "Page content"

    def browser_scroll(self, d):
        pass

    def browser_get_info(self):
        return {}

    def file_create_folder(self, r, n):
        return ""

    def file_create(self, r, n):
        return ""

    def file_list(self, r):
        return []

    def file_read(self, r, n):
        return ""

    def file_move(self, r, s, d):
        return ""

    def command_center_generate_metadata_fields(self, ep, p):
        return ""

    def command_center_request_platform_publish(self, ep, p):
        return ""

    def command_center_approve_platform_publish(self, ep, p):
        return ""

    def command_center_cancel_platform_publish(self, ep, p):
        return ""

    def command_center_approval_preview(self, ep, p):
        return ""

    def command_center_set_visibility(self, ep, v):
        return ""

    def app_launch_verified(self, name):
        self.opened_apps.append(name)
        return {"outcome": "launched_verified"}

    def app_is_running(self, name):
        return name in self.opened_apps

    def cyber_singh_folder_path(self):
        return "/fake/cyber_singh"

    def youtube_open_verified(self):
        self.opened_urls.append("youtube")
        return {"outcome": "launched_verified"}


def _fake_record(duration, device_index=None, on_progress=None):
    return b"fake_audio"


# =====================================================================
# 1. Behavior Classification Tests
# =====================================================================

def test_visual_actions_classified_as_short_ack():
    for phrase in ("Cyber, Chrome khol", "Chrome khol", "calculator khol", "Cyber, calculator khol", "Notepad kholo", "open vscode"):
        behavior = classify_response_behavior(phrase)
        assert behavior == ResponseBehavior.SHORT_ACK, f"Failed for {phrase}"


def test_hardware_adjustments_classified_as_short_ack():
    for phrase in ("Cyber, volume vadha", "volume vadha", "volume vadhao", "volume ghata", "volume up", "volume down", "mute audio"):
        behavior = classify_response_behavior(phrase)
        assert behavior == ResponseBehavior.SHORT_ACK, f"Failed for {phrase}"


def test_status_and_informational_commands_classified_as_full_response():
    for phrase in ("what is the time", "tell me the time", "system status", "battery status", "volume kini aa"):
        behavior = classify_response_behavior(phrase)
        assert behavior == ResponseBehavior.FULL_RESPONSE, f"Failed for {phrase}"


def test_factual_questions_classified_as_full_response():
    for phrase in (
        "Cyber, black holes ki hunde ne?",
        "black hole ki hunda?",
        "Cyber, 1947 ch ki hoya si?",
        "Cyber, ajj weather kive aa?",
        "te event horizon ki hunda?",
        "hor dasso",
        "Who was Einstein?",
    ):
        behavior = classify_response_behavior(phrase)
        assert behavior == ResponseBehavior.FULL_RESPONSE, f"Failed for {phrase}"


def test_companion_casual_chat_classified_as_conversational():
    for phrase in ("Cyber, ki haal aa?", "tu ki kar rahi aa?", "sun meri gall", "aaho", "theek aa"):
        behavior = classify_response_behavior(phrase)
        assert behavior == ResponseBehavior.CONVERSATIONAL_RESPONSE, f"Failed for {phrase}"


def test_confirmation_prompts_always_full_response():
    prompt = "That's an action that requires confirmation: 'delete files'. Say 'yes' to confirm, or 'no' to cancel."
    behavior = classify_response_behavior("sab files delete kar de", response_text=prompt)
    assert behavior == ResponseBehavior.FULL_RESPONSE


def test_explicit_silence_classified_as_silent():
    for phrase in ("stay silent", "chup kar", "chup", "be quiet"):
        behavior = classify_response_behavior(phrase)
        assert behavior == ResponseBehavior.SILENT, f"Failed for {phrase}"


# =====================================================================
# 2. Execution & Speech Behavior (Smart Response / Silence)
# =====================================================================

def test_visual_action_speaks_short_ack():
    session = ConversationSession()
    session.start()
    tts = FakeTTS()
    ctx = FakeCommandContext()

    still = ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Cyber, Chrome khol"),
        tts_provider=tts,
        command_context=ctx,
        session=session,
        smart_response=True,
    )
    assert still is True
    assert "chrome" in ctx.opened_apps
    # Visual action gives spoken ack ("Hanji Sir.")
    assert tts.spoken == ["Hanji Sir."]


def test_hardware_action_speaks_short_ack():
    session = ConversationSession()
    session.start()
    tts = FakeTTS()
    ctx = FakeCommandContext()

    still = ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Cyber, volume vadha"),
        tts_provider=tts,
        command_context=ctx,
        session=session,
        smart_response=True,
    )
    assert still is True
    # Volume control was called, and short ack spoken
    assert tts.spoken == ["Hanji Sir."]


def test_factual_question_speaks_full_answer_not_just_hanji():
    session = ConversationSession()
    session.start()
    tts = FakeTTS()

    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Cyber, black holes ki hunde ne?"),
        tts_provider=tts,
        session=session,
        smart_response=True,
    )
    assert len(tts.spoken) == 1
    reply = tts.spoken[0]
    assert reply not in ("Hanji.", "Hanji Sir.")
    assert "gravity" in reply or "Black hole" in reply


def test_1947_history_speaks_full_answer():
    session = ConversationSession()
    session.start()
    tts = FakeTTS()

    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Cyber, 1947 ch ki hoya si?"),
        tts_provider=tts,
        session=session,
        smart_response=True,
    )
    assert len(tts.spoken) == 1
    reply = tts.spoken[0]
    assert "1947" in reply
    assert "azad" in reply or "partition" in reply


def test_casual_companion_speaks_natural_reply():
    session = ConversationSession()
    session.start()
    tts = FakeTTS()

    # "ki haal aa?"
    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Cyber, ki haal aa?"),
        tts_provider=tts,
        session=session,
        smart_response=True,
    )
    assert len(tts.spoken) == 1
    from app.ai.conversation import HOW_ARE_YOU_REPLY
    assert tts.spoken[0] == HOW_ARE_YOU_REPLY  # "Main bilkul theek aan. ..."

    # "sun meri gall"
    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("sun meri gall"),
        tts_provider=tts,
        session=session,
        smart_response=True,
    )
    assert "sun rahi haan" in tts.spoken[-1]


def test_continuous_conversation_multi_turn_follow_ups():
    session = ConversationSession()
    session.start()
    tts = FakeTTS()

    # Turn 1: Initial Question
    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Black hole ki hunda?"),
        tts_provider=tts,
        session=session,
        smart_response=True,
    )
    assert tts.spoken[-1] == BLACK_HOLE_REPLY

    # Turn 2: Follow-up without repeating wake word
    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("te event horizon ki hunda?"),
        tts_provider=tts,
        session=session,
        smart_response=True,
    )
    assert tts.spoken[-1] == EVENT_HORIZON_REPLY

    # Turn 3: "hor dasso"
    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("hor dasso"),
        tts_provider=tts,
        session=session,
        smart_response=True,
    )
    assert tts.spoken[-1] == EVENT_HORIZON_MORE_REPLY or tts.spoken[-1] == BLACK_HOLE_MORE_REPLY

    # Turn 4: "theek aa"
    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("theek aa"),
        tts_provider=tts,
        session=session,
        smart_response=True,
    )
    assert "Hor dasso" in tts.spoken[-1] or "Theek aa" in tts.spoken[-1]
    assert session.is_active() is True


def test_confirmation_prompt_speaks_in_smart_mode():
    session = ConversationSession()
    session.start()
    tts = FakeTTS()

    ws.run_conversation_turn(
        record_fn=_fake_record,
        stt_provider=FakeSTT("Cyber, system shutdown kar de"),
        tts_provider=tts,
        session=session,
        smart_response=True,
    )
    assert len(tts.spoken) >= 1
    assert tts.spoken[0] != ""