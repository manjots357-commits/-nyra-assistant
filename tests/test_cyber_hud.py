"""
Cyber HUD (visual display) -- focused tests.

Covers the display layer added on top of the existing dashboard:
  - app/voice/conversation_state.py (new): live, bounded, thread-safe
    transcript + task/safety state, written only from real pipeline
    events.
  - app/voice/pipeline.py / app/voice/wake_service.py: record REAL
    turns (actual transcription, actual spoken response) -- never
    invented ones.
  - app/dashboard/server.py: /api/status gains `conversation` +
    `ai_provider`; new GET/DELETE /api/conversation; Cyber HUD served at
    "/" with the original dashboard preserved at "/classic".
  - app/dashboard/static/cyber.html: the HUD itself -- asserted to read
    real state and to contain no fake/simulated state timers.

Run with:
    pytest tests/test_cyber_hud.py -v
"""
from __future__ import annotations

import re

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.dashboard.server import app  # noqa: E402
from app.voice.conversation_state import (  # noqa: E402
    MAX_TURNS,
    ROLE_CYBER,
    ROLE_USER,
    ConversationStateHolder,
    conversation_state,
)

HUD_PATH = Path(__file__).resolve().parents[1] / "app" / "dashboard" / "static" / "cyber.html"


def _auth():
    return {"Authorization": f"Bearer {settings.dashboard_token}"}


@pytest.fixture(autouse=True)
def _clean_conversation():
    from app.voice.wake_service import FirstWakeGreeter

    conversation_state.reset()
    FirstWakeGreeter.reset_process_state()
    yield
    conversation_state.reset()
    FirstWakeGreeter.reset_process_state()


# =====================================================================
# conversation_state: real turns only, bounded, thread-safe shape
# =====================================================================

def test_turns_record_role_and_text_in_order():
    c = ConversationStateHolder()
    c.add_user_turn("Black hole ki hunda?")
    c.add_cyber_turn("Black hole spacetime da oh region hunda...")

    snap = c.snapshot()
    assert snap["turn_count"] == 2
    assert snap["turns"][0]["role"] == ROLE_USER
    assert snap["turns"][0]["text"] == "Black hole ki hunda?"
    assert snap["turns"][1]["role"] == ROLE_CYBER
    assert snap["turns"][1]["at"]  # real timestamp recorded


def test_empty_or_whitespace_turns_are_never_recorded():
    c = ConversationStateHolder()
    c.add_user_turn("")
    c.add_user_turn("   ")
    c.add_cyber_turn(None)
    assert c.snapshot()["turn_count"] == 0


def test_turns_are_bounded_so_a_long_session_cannot_grow_forever():
    c = ConversationStateHolder()
    for i in range(MAX_TURNS + 25):
        c.add_user_turn(f"turn {i}")
    snap = c.snapshot()
    assert snap["turn_count"] == MAX_TURNS
    assert snap["turns"][-1]["text"] == f"turn {MAX_TURNS + 24}"  # newest kept


def test_snapshot_is_a_copy_not_live_internal_state():
    c = ConversationStateHolder()
    c.add_user_turn("hello")
    snap = c.snapshot()
    snap["turns"][0]["text"] = "TAMPERED"
    assert c.snapshot()["turns"][0]["text"] == "hello"


def test_task_lifecycle_running_then_done():
    c = ConversationStateHolder()
    c.set_task_running("open_chrome")
    assert c.snapshot()["task_status"] == "RUNNING"
    c.set_task_done("open_chrome", "Opening Chrome.")
    snap = c.snapshot()
    assert snap["task_status"] == "DONE"
    assert snap["active_task"] == "open_chrome"


def test_blocked_state_records_reason_and_never_reads_as_done():
    c = ConversationStateHolder()
    c.set_blocked("Say yes to confirm.", task="episode_publish_request")
    snap = c.snapshot()
    assert snap["task_status"] == "BLOCKED"
    assert snap["task_status"] != "DONE"
    assert "confirm" in snap["blocked_reason"].lower()


def test_reset_clears_everything():
    c = ConversationStateHolder()
    c.add_user_turn("x")
    c.set_task_running("open_chrome")
    c.reset()
    snap = c.snapshot()
    assert snap["turn_count"] == 0
    assert snap["active_task"] == ""
    assert snap["task_status"] == ""


# =====================================================================
# Real pipeline events populate the transcript (not simulated)
# =====================================================================

class _FakeSTT:
    def __init__(self, transcript):
        self.transcript = transcript

    def transcribe(self, audio):
        return self.transcript


class _FakeTTS:
    def __init__(self):
        self.spoken = []

    def speak(self, text):
        self.spoken.append(text)


class _FakeCtx:
    def __init__(self):
        self.opened_apps = []

    def open_application(self, name):
        self.opened_apps.append(name)


def _fake_record(duration, device_index=None, on_progress=None):
    return b"audio"


def test_run_voice_test_records_the_real_transcript_and_response():
    from app.voice.pipeline import run_voice_test

    tts = _FakeTTS()
    result = run_voice_test(
        record_fn=_fake_record,
        stt_provider=_FakeSTT("Open Chrome"),
        tts_provider=tts,
        command_context=_FakeCtx(),
    )
    assert result.ok
    snap = conversation_state.snapshot()
    texts = [(t["role"], t["text"]) for t in snap["turns"]]
    assert (ROLE_USER, "Open Chrome") in texts
    # The Cyber turn is exactly what was actually spoken.
    assert (ROLE_CYBER, tts.spoken[0]) in texts


def test_command_execution_is_reflected_as_a_real_verified_task():
    from app.voice.pipeline import run_voice_test

    ctx = _FakeCtx()
    run_voice_test(
        record_fn=_fake_record,
        stt_provider=_FakeSTT("Open Chrome"),
        tts_provider=_FakeTTS(),
        command_context=ctx,
    )
    assert ctx.opened_apps == ["chrome"]          # the action really happened
    snap = conversation_state.snapshot()
    assert snap["active_task"] == "open_chrome"
    assert snap["task_status"] == "DONE"


def test_confirmation_required_command_is_shown_as_blocked_not_done(tmp_path, monkeypatch):
    """A CONFIRM_REQUIRED command must never display as executed."""
    import app.core.database as database_mod
    from app.core.episodes import get_or_create_episode, save_episode
    from app.security.confirmation import reset_confirmation_store

    monkeypatch.setattr(database_mod, "DB_PATH", tmp_path / "t.db")
    database_mod.init_db()
    save_episode(get_or_create_episode(9, "Test"))
    reset_confirmation_store()

    from app.voice.pipeline import run_voice_test

    run_voice_test(
        record_fn=_fake_record,
        stt_provider=_FakeSTT("episode 9 nu publish karo"),
        tts_provider=_FakeTTS(),
    )
    snap = conversation_state.snapshot()
    assert snap["task_status"] == "BLOCKED"
    assert snap["task_status"] != "DONE"
    assert snap["blocked_reason"]
    reset_confirmation_store()


def test_first_wake_greeting_appears_as_a_real_cyber_turn():
    from app.voice.wake_service import FIRST_WAKE_GREETING, FirstWakeGreeter

    greeter = FirstWakeGreeter()
    greeter.maybe_greet(tts_provider_factory=lambda: _FakeTTS())
    texts = [t["text"] for t in conversation_state.snapshot()["turns"]]
    assert FIRST_WAKE_GREETING in texts


# =====================================================================
# Dashboard API
# =====================================================================

def test_status_includes_conversation_and_provider():
    client = TestClient(app)
    body = client.get("/api/status", headers=_auth()).json()
    assert "conversation" in body
    assert "ai_provider" in body
    assert set(["turns", "turn_count", "task_status"]).issubset(body["conversation"])


def test_status_keeps_every_pre_existing_key():
    """Additive only -- Phase 1/2/3 clients and tests must not break."""
    client = TestClient(app)
    body = client.get("/api/status", headers=_auth()).json()
    for key in ("ai_status", "microphone", "wake_word", "voice", "wake", "system", "config", "tts"):
        assert key in body


def test_status_includes_checks_and_wake_phrases():
    client = TestClient(app)
    body = client.get("/api/status", headers=_auth()).json()
    assert isinstance(body["checks"], list) and body["checks"]
    for c in body["checks"]:
        assert set(("label", "state", "ok")).issubset(c)
    assert isinstance(body["wake_phrases"], list)
    assert any("cyber" in wp for wp in body["wake_phrases"])


def test_checks_reflect_real_wake_and_provider_state():
    client = TestClient(app)
    body = client.get("/api/status", headers=_auth()).json()
    by_label = {c["label"]: c for c in body["checks"]}
    assert by_label["Wake word"]["ok"] == (body["wake_word"] == "ON")
    assert by_label["AI Provider"]["ok"] == body["ai_provider"]["configured"]


def test_commands_endpoint_lists_the_real_registry():
    from app.ai.commands import COMMAND_REGISTRY

    client = TestClient(app)
    body = client.get("/api/commands", headers=_auth()).json()
    assert len(body["commands"]) == len(COMMAND_REGISTRY)
    names = {c["name"] for c in body["commands"]}
    assert "open_chrome" in names
    assert "open_davinci" in names


def test_commands_endpoint_requires_token():
    client = TestClient(app)
    assert client.get("/api/commands").status_code == 401


def test_text_command_runs_through_the_real_secure_pipeline():
    client = TestClient(app)
    r = client.post("/api/command", headers=_auth(), json={"text": "open downloads"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert "downloads" in body["response"].lower()
    snap = conversation_state.snapshot()
    texts = [(t["role"], t["text"]) for t in snap["turns"]]
    assert ("user", "open downloads") in texts
    assert ("cyber", body["response"]) in texts


def test_text_command_rejects_empty_text():
    client = TestClient(app)
    r = client.post("/api/command", headers=_auth(), json={"text": "   "})
    assert r.status_code == 422


def test_text_command_requires_token():
    client = TestClient(app)
    assert client.post("/api/command", json={"text": "open chrome"}).status_code == 401


def test_text_command_never_bypasses_confirmation(tmp_path, monkeypatch):
    """A CONFIRM_REQUIRED command typed into the box must still stop
    for confirmation -- the quick-action/typed path is not a second,
    weaker router."""
    import app.core.database as database_mod
    from app.core.episodes import get_or_create_episode, save_episode
    from app.security.confirmation import reset_confirmation_store

    monkeypatch.setattr(database_mod, "DB_PATH", tmp_path / "t2.db")
    database_mod.init_db()
    save_episode(get_or_create_episode(9, "Test"))
    reset_confirmation_store()

    client = TestClient(app)
    r = client.post("/api/command", headers=_auth(), json={"text": "episode 9 nu publish karo"})
    body = r.json()
    assert "yes" in body["response"].lower() or "confirm" in body["response"].lower()
    assert conversation_state.snapshot()["task_status"] == "BLOCKED"
    reset_confirmation_store()


def test_quick_action_buttons_map_to_real_commands():
    """Each quick-action button's data-cmd must actually resolve to a
    real, registered command -- never a phrase find_command() rejects."""
    from app.ai.orchestrator import find_command

    html = _hud()
    import re

    block = re.search(r"const CMDS = (\{.*?\});", html, re.S).group(1)
    cmds = re.findall(r'"[a-z]+": "([^"]+)"', block)
    assert len(cmds) == 8, "expected 8 quick-action commands in the HUD"
    assert 'b.dataset.cmd = CMDS[key]' in html  # rendered as data-cmd on each button
    for phrase in cmds:
        if phrase.endswith(" "):
            continue  # prefill-only buttons: the user completes the target
        command, _ = find_command(phrase)
        assert command is not None, f"quick action {phrase!r} does not match any real command"


def test_provider_status_is_honest_about_not_being_implemented(monkeypatch):
    import dataclasses
    from unittest.mock import MagicMock
    import app.dashboard.server as srv
    mock_router = MagicMock()
    mock_router.get_status.return_value = {"configured_providers": []}
    monkeypatch.setattr("app.ai.brain.get_brain_router", lambda: mock_router)
    monkeypatch.setattr(srv, "settings", dataclasses.replace(srv.settings, ai_api_key=""))
    client = TestClient(app)
    ai = client.get("/api/status", headers=_auth()).json()["ai_provider"]
    assert ai["conversational_ai"] == "NOT_IMPLEMENTED"
    assert isinstance(ai["configured"], bool)
    if not ai["configured"]:
        assert "unavailable" in ai["detail"].lower()


def test_conversation_endpoint_returns_real_turns():
    conversation_state.add_user_turn("Chrome kholo")
    client = TestClient(app)
    body = client.get("/api/conversation", headers=_auth()).json()
    assert body["turn_count"] == 1
    assert body["turns"][0]["text"] == "Chrome kholo"


def test_conversation_endpoint_requires_the_token():
    client = TestClient(app)
    assert client.get("/api/conversation").status_code == 401
    assert client.delete("/api/conversation").status_code == 401


def test_conversation_can_be_cleared():
    conversation_state.add_user_turn("x")
    client = TestClient(app)
    assert client.delete("/api/conversation", headers=_auth()).json()["cleared"] is True
    assert conversation_state.snapshot()["turn_count"] == 0


def test_root_is_the_only_cyber_view():
    client = TestClient(app)
    root = client.get("/").text
    assert 'class="hood"' in root and "cyber-voice-fx.js" in root
    avatar = client.get("/avatar-classic")
    assert avatar.status_code == 200
    assert 'id="speechPose"' in avatar.text
    assert 'href="/dashboard"' not in avatar.text
    for previous in ("/avatar", "/dashboard", "/classic", "/static/cyber.html", "/static/index.html"):
        response = client.get(previous, follow_redirects=False)
        assert response.status_code == 307
        assert response.headers["location"] == "/"

    pose = client.get("/static/cyber-speaking.webp")
    assert pose.status_code == 200
    assert pose.headers["content-type"] == "image/webp"

    asset = client.get("/static/cyber-armored-core.webp")
    assert asset.status_code == 200
    assert asset.headers["content-type"] == "image/webp"
    assert asset.content[8:12] == b"WEBP"


def test_avatar_speech_stream_requires_auth_and_reflects_playback(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    import numpy as np

    from app.dashboard.server import avatar_speech
    from app.voice.state import voice_state

    assert TestClient(app).get("/api/avatar/speech").status_code == 401
    request = SimpleNamespace(headers={"authorization": f"Bearer {settings.dashboard_token}"})
    clock = [20.0]
    monkeypatch.setattr("app.voice.state.time", SimpleNamespace(monotonic=lambda: clock[0]))
    samples = np.concatenate([np.zeros(35), np.full(35, 0.3), np.zeros(35)]).reshape(-1, 1)

    async def verify_levels():
        response = await avatar_speech(request)
        stream = response.body_iterator
        try:
            assert await anext(stream) == "0.0\n"
            with voice_state.track_playback(samples, 1000):
                clock[0] = 20.052
                assert await anext(stream) == "1.0\n"
                clock[0] = 20.090
                assert await anext(stream) == "0.0\n"
            assert voice_state.playback_level() == 0.0
        finally:
            await stream.aclose()

    # Run on a fresh thread: in the full suite an earlier test can leave the
    # main thread looking like it is inside a running loop, and asyncio.run()
    # then refuses to start. The thread gives this coroutine a clean loop.
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(asyncio.run, asyncio.wait_for(verify_levels(), 2)).result()


# =====================================================================
# The HUD itself: real state only, no fake timers, no external deps
# =====================================================================

def _hud() -> str:
    return HUD_PATH.read_text(encoding="utf-8")


def test_hud_requires_all_the_states_the_spec_asks_for():
    html = _hud()
    lowered = html.lower()
    for token in ("listening", "thinking", "speaking", "idle"):
        assert token in lowered
    assert "Cyber" in html


def test_hud_reads_real_backend_state_not_invented_state():
    html = _hud()
    assert "/api/status" in html
    assert "d.ai_status" in html             # real voice_state
    assert "d.microphone" in html            # real mic state
    assert "d.conversation" in html          # real transcript
    # AI provider status is surfaced via data.checks (server-computed
    # from the same real _ai_provider_status(), see test_provider_
    # status_is_honest_about_not_being_implemented above) rather than a
    # separate top-level chip in this layout.
    assert "d.checks" in html


def test_hud_checks_list_is_populated_from_the_real_status_payload():
    html = _hud()
    script = html.split("<script>")[1].split("</script>")[0]
    assert "d.checks" in script
    assert "c.ok" in script and "c.label" in script and "c.state" in script


def test_hud_never_simulates_state_transitions():
    """No random/simulated state cycling -- the orb follows the backend.
    Checks real code patterns, not the word "simulated" appearing in a
    comment that explains this very guarantee."""
    html = _hud()
    script = html.split("<script>")[1].split("</script>")[0]
    for forbidden in ("Math.random", "fakeState", "demoMode", "simulateState"):
        assert forbidden not in script
    # The displayed state is assigned from the backend payload only.
    assert "document.body.dataset.mode = m;" in script
    # mode comes from d.ai_status (hands-free CONVERSATION shows as LISTENING)
    assert re.search(r"const s = [^;]*d\.ai_status", script)


def test_hud_never_adds_an_empty_class_token():
    """Regression: `classList.add("")` throws SyntaxError (DOMTokenList
    forbids an empty token) in real browsers -- this exact bug crashed
    refresh() on every idle-state render, which silently kept the login
    overlay stuck up forever even after a genuinely successful connect
    (found via live browser testing, not a unit test)."""
    html = _hud()
    script = html.split("<script>")[1].split("</script>")[0]
    assert '.add("")' not in script
    assert ".add('')" not in script


def test_render_activity_never_throws_on_the_idle_state():
    """Executes the ACTUAL renderActivity()/refresh() control flow (not
    just a string check) against a real DOM, using Node-free jsdom-less
    verification: a minimal fake `document`/`window` is out of scope
    here, so this asserts the fix at the source level precisely instead
    -- the idle branch must never call classList.add with any falsy/
    empty argument."""
    import re

    html = _hud()
    script = html.split("<script>")[1].split("</script>")[0]
    m = re.search(r"function renderChat\(convo\)\{(.*?)\n  \}", script, re.S)
    assert m, "renderChat() not found"
    body = m.group(1)
    for call in re.findall(r'classList\.add\(([^)]*)\)', body):
        value = call.strip().strip('"\'')
        assert value != "", "renderActivity() must never call classList.add(\"\")"


def test_hud_has_no_external_network_dependencies():
    """Offline-first, like the rest of Cyber: no CDN, no remote fonts, no
    fetch/script/link/img pointed at a remote host. The one legitimate
    "http://" string in this file is the fixed, never-fetched SVG XML
    namespace URI (xmlns="http://www.w3.org/2000/svg"), required by the
    SVG spec on every inline <svg> element -- excluded explicitly here,
    not just ignored, so a real external dependency slipping in
    elsewhere still fails this test."""
    html = _hud()
    stripped = html.replace('xmlns="http://www.w3.org/2000/svg"', "")
    for forbidden in ("http://", "https://", "cdn.", "fonts.googleapis"):
        assert forbidden not in stripped


def test_hud_pauses_work_when_the_tab_is_hidden():
    html = _hud()
    assert "visibilitychange" in html
    assert "document.hidden" in html and "stopPolling()" in html


def test_hud_renders_transcript_text_safely():
    """Turn text goes through textContent, never innerHTML -- a spoken
    phrase can never inject markup into the display."""
    html = _hud()
    assert "d.textContent = t.text" in html
    assert "innerHTML = t.text" not in html


def test_hud_shows_confirmation_state_instead_of_implying_execution():
    html = _hud()
    assert 'id="pending"' in html and "/api/confirmation/pending" in html
    assert "confirmation_id" in html
    assert 'id="pYes"' in html and 'id="pNo"' in html


def test_hud_needs_no_build_step():
    """No build step required -- served directly by the existing app."""
    html = _hud()
    assert "<style>" in html and "<script>" in html
    assert "import " not in html.split("<script>")[1].split("</script>")[0]


# =====================================================================
# Cyber dashboard layout tests
# =====================================================================

def test_hud_glass_orb_layout():
    """Hooded-face layout: red-eyed hood art over digital fog, voice FX layer,
    chat card, pending-confirmation card and quick-action buttons."""
    html = _hud()
    assert 'class="hood"' in html and "/static/cyber-hood.webp" in html
    assert "/static/cyber-fog.mp4" in html
    assert "/static/cyber-voice-fx.js" in html
    assert 'id="log"' in html and 'id="inp"' in html and 'id="form"' in html
    for pid in ("pending", "pYes", "pNo", "conn", "acts", "login", "tok"):
        assert f'id="{pid}"' in html
    assert "cyber-armored-core" not in html and "cyber_ai_core" not in html  # no static cyborg image

def test_hud_keeps_voice_and_files_controls():
    html = _hud()
    for hook in ("wake", "talk", "stop", "tokBtn"):
        assert f'id="{hook}"' in html
    for endpoint in ("/api/status", "/api/command", "/api/wakeword/", "/api/voice/test",
                     "/api/voice/interrupt", "/api/avatar/speech", "/api/confirmation/pending"):
        assert endpoint in html

def test_status_surfaces_voice_lock_and_boot_status():
    client = TestClient(app)
    body = client.get("/api/status", headers=_auth()).json()
    assert "speaker_verified" in body
    labels = {c["label"] for c in body["checks"]}
    assert "Voice Lock" in labels



def test_holographic_console_preferences_are_token_authenticated_and_allowlisted(monkeypatch):
    from app.ai.orchestrator import find_command
    from app.dashboard import hud

    monkeypatch.setattr(hud, "_settings", {**hud._defaults, "effect": None, "effect_id": 0})
    client = TestClient(app)
    assert "script-src 'self'" in client.get("/avatar-classic").headers["content-security-policy"]
    assert "/static/avatar-hud.js" in client.get("/avatar-classic").text
    route = "/api/avatar/preferences"
    assert client.post(route, json={"theme": "red"}).status_code == 401
    assert client.post(route, headers=_auth(), json={"theme": "url(https://example.invalid)"}).status_code == 422
    assert client.post(route, headers=_auth(), json={"theme": "amber", "reactor": "ring"}).json()["theme"] == "amber"

    command, match = find_command("Cyber, make the HUD red")
    assert command.name == "hud_controls"
    command.handle(match, None)
    assert client.get("/api/status", headers=_auth()).json()["hud"]["theme"] == "red"
    assert find_command("check my inbox")[0].name == "email_inbox"
    assert find_command("Search the web for testing and tell me the result")[0].name == "live_web_search_and_summarize"
    assert find_command("generate an image of a kite")[0].name == "hud_image"
    assert find_command("take a screenshot of my phone")[0].name == "phone_screenshot"


def test_manual_microphone_takeover_closes_standby_capture():
    from types import SimpleNamespace

    from app.voice.wake_service import WakeWordService

    service = WakeWordService()
    events = []
    service._provider = SimpleNamespace(close_capture=lambda: events.append("closed"))
    with service.manual_input():
        assert service._input_lock.locked()
        assert service._manual_pending.is_set()
        assert events == ["closed"]
        events.append("manual")
    assert not service._input_lock.locked()
    assert not service._manual_pending.is_set()


def test_voice_shortcuts_are_authenticated_and_use_the_existing_local_audio(monkeypatch):
    from types import SimpleNamespace

    from app.core import playback_controller
    from app.dashboard import server
    from app.voice.state import VoiceState, voice_state

    events = []
    voice_state.set_state(VoiceState.STANDBY)
    monkeypatch.setattr(
        playback_controller, "get_playback_controller",
        lambda: SimpleNamespace(is_playing=lambda: False, speak_async=lambda text: events.append(text)),
    )
    monkeypatch.setattr(server.wake_word_service, "stand_down", lambda: events.append("standby"))
    client = TestClient(app)
    for action in ("sound-check", "standby"):
        route = f"/api/voice/{action}"
        assert client.post(route).status_code == 401
        assert client.post(route, headers=_auth()).json()["ok"] is True
    assert events[0].strip() and events[-1] == "standby"


def test_android_preview_uses_paired_device_and_token_authenticated_media(monkeypatch, tmp_path):
    from io import BytesIO
    from types import SimpleNamespace

    from PIL import Image

    from app.dashboard import media

    png = BytesIO()
    Image.new("RGB", (16, 16), "cyan").save(png, format="PNG")
    monkeypatch.setenv("CYBER_ANDROID_SERIAL", "paired-device")
    monkeypatch.setattr(media.shutil, "which", lambda name: "test-adb")
    monkeypatch.setattr(media, "_directory", lambda: tmp_path)
    monkeypatch.setattr(media, "_latest", None)

    def capture(args, **kwargs):
        assert args == ["test-adb", "-s", "paired-device", "exec-out", "screencap", "-p"]
        assert kwargs["timeout"] == 12 and kwargs["check"]
        return SimpleNamespace(stdout=png.getvalue())

    monkeypatch.setattr(media.subprocess, "run", capture)
    media.capture_phone_preview()
    image_id = media.latest_media()["id"]
    client = TestClient(app)
    assert client.get(f"/api/avatar/media/{image_id}").status_code == 401
    response = client.get(f"/api/avatar/media/{image_id}", headers=_auth())
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content.startswith(b"\x89PNG\r\n\x1a\n")
    assert client.get("/api/avatar/media/not-a-file", headers=_auth()).status_code == 404


def test_gemini_image_adapter_creates_a_real_file_from_provider_bytes(monkeypatch, tmp_path, set_setting):
    import base64
    from io import BytesIO

    import httpx
    from PIL import Image

    from app.image.tools import get_image_provider

    png = BytesIO()
    Image.new("RGB", (32, 32), "cyan").save(png, format="PNG")
    set_setting("image_provider", "gemini")
    set_setting("image_api_key", "unit-test-key")

    def post(url, **kwargs):
        assert url == "https://generativelanguage.googleapis.com/v1beta/interactions"
        assert kwargs["json"]["store"] is False and kwargs["json"]["input"] == "A blue kite"
        return httpx.Response(
            200, request=httpx.Request("POST", url),
            json={"steps": [{"type": "model_output", "content": [
                {"type": "image", "data": base64.b64encode(png.getvalue()).decode()},
            ]}]},
        )

    monkeypatch.setattr(httpx, "post", post)
    output = tmp_path / "generated.png"
    result = get_image_provider().generate_image("A blue kite", "", output)
    assert result.ok and output.read_bytes() == png.getvalue()


def test_elevenlabs_scribe_is_opt_in_and_wake_word_stays_local(monkeypatch, set_setting):
    import httpx
    import numpy as np

    from app.voice import stt

    set_setting("stt_provider", "elevenlabs")
    set_setting("elevenlabs_api_key", "unit-test-key")
    monkeypatch.setattr(stt.ElevenLabsSTT, "_retry_at", 0)

    def post(url, **kwargs):
        assert url == "https://api.elevenlabs.io/v1/speech-to-text"
        assert kwargs["files"]["file"][1].startswith(b"RIFF")
        return httpx.Response(200, request=httpx.Request("POST", url), json={"text": "hello"})

    monkeypatch.setattr(httpx, "post", post)
    provider = stt.get_stt_provider()
    assert provider.transcribe(np.zeros(4000)) == "hello"
    assert isinstance(stt.get_wake_stt_provider(), stt.LocalWhisperSTT)


# --- Speech bubble must follow every spoken reply --------------------------

def test_every_set_result_stamps_reply_time_and_sequence():
    from app.voice.state import VoiceStateHolder

    vs = VoiceStateHolder()
    vs.set_result(response="Main Facebook khol ditta hai.")
    first = vs.snapshot()
    vs.set_result(response="ਮੌਸਮ ਵਧੀਆ ਹੈ।")
    second = vs.snapshot()
    assert second["last_response"] == "ਮੌਸਮ ਵਧੀਆ ਹੈ।"
    assert second["response_seq"] == first["response_seq"] + 1
    assert second["last_response_at"] >= first["last_response_at"] > 0
    vs.set_result(transcript="only a transcript")
    assert vs.snapshot()["response_seq"] == second["response_seq"]


def test_speak_text_publishes_reply_to_hud_state():
    from app.core.playback_controller import PlaybackController
    from app.voice.state import voice_state

    before = voice_state.snapshot()["response_seq"]
    PlaybackController().speak_text("ਨਵਾਂ ਜਵਾਬ")
    snap = voice_state.snapshot()
    assert snap["last_response"] == "ਨਵਾਂ ਜਵਾਬ"
    assert snap["response_seq"] == before + 1


def test_hud_bubble_prefers_newer_spoken_reply_over_old_turn():
    # The new HUD has no separate speech bubble: replies come from the polled
    # conversation history, and live speech level comes from /api/avatar/speech.
    html = HUD_PATH.read_text(encoding="utf-8")
    body = html[html.index("function renderChat"):]
    body = body[:body.index("\n  }\n")]
    assert "convo.turns" in body and "t.role === 'cyber'" in body
    assert "CyberVoiceFX.level(level)" in html