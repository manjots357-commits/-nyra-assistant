"""
Tests for:
1. Pure circular Holographic AI Core Reactor (no rectangular screenshot artifact).
2. Manual chat without Wispr Flow auto-send.
3. Chat drawer closed by default on startup.
4. Voice-lock enforcement for dashboard text and microphone input.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.ai.orchestrator import execute_command
from app.voice.speaker_verify import (
    is_boot_unlocked,
    save_boot_unlock_session,
    speaker_gate,
    MIC_REQUIRED_REPLY,
    LOCKED_REPLY,
    LOCKED_NOW_REPLY,
)


def _read_hud_html() -> str:
    path = Path(__file__).resolve().parent.parent / "app" / "dashboard" / "static" / "nyra.html"
    assert path.is_file(), f"File {path} not found"
    return path.read_text(encoding="utf-8")


def test_holographic_core_has_no_rectangular_image_and_pure_svg_vector():
    html = _read_hud_html()

    # 1. Must NOT contain rectangular nyra_ai_core.png image in reactorOrb
    assert '<img src="/static/nyra_ai_core.png"' not in html, (
        "Rectangular screenshot image must not be used inside reactor core"
    )

    # 2. Must contain circular vector holographic core elements
    assert 'class="reactor-art-bg"' in html
    assert 'core-visual-svg' in html
    assert 'inner-pulse-core' in html
    assert 'reactor-rings-svg' in html

    # Exactly one reactorOrb container
    assert html.count('id="reactorOrb"') == 1


def test_chat_drawer_closed_by_default_on_startup():
    html = _read_hud_html()

    # Drawer must be closed by default (no 'open' class in initial HTML)
    drawer_match = re.search(r'<div\s+class="([^"]*hud-drawer[^"]*)"\s+id="chatDrawer"', html)
    assert drawer_match is not None, "chatDrawer element must exist"
    classes = drawer_match.group(1).split()
    assert "open" not in classes, "chatDrawer must be closed by default on startup"


def test_wispr_flow_is_removed_from_nyra_views():
    hud = _read_hud_html()
    avatar = Path(__file__).resolve().parents[1] / "app/dashboard/static/avatar.html"
    markup = avatar.read_text(encoding="utf-8")
    script = avatar.with_name("avatar-hud.js").read_text(encoding="utf-8")
    for page in (hud, markup):
        assert "wispr" not in page.lower()
        assert 'id="sendBtn"' in page
    assert "wispr" not in script.lower()
    assert '$("sendBtn").addEventListener("click"' in hud
    assert '$("sendBtn").addEventListener("click"' in script
    assert 'id="composerInput"' in hud


@pytest.mark.parametrize("route", ["/api/command", "/api/interact"])
def test_dashboard_text_requires_microphone_to_unlock(route, monkeypatch, set_setting):
    from fastapi.testclient import TestClient

    import app.dashboard.server as server

    set_setting("speaker_verify_enabled", True)
    monkeypatch.setattr(server, "_last_command", ("", 0.0))
    client = TestClient(server.app)
    auth = {"Authorization": f"Bearer {server.settings.dashboard_token}"}
    reply = client.post(route, json={"text": "verify my voice"}, headers=auth)
    assert reply.status_code == 200
    assert reply.json()["response"] == MIC_REQUIRED_REPLY
    assert not speaker_gate.is_verified()

    reply = client.post(route, json={"text": "What's the weather?"}, headers=auth)
    assert reply.status_code == 200
    assert reply.json()["response"] == LOCKED_REPLY


def test_orchestrator_lock_phrase_locks_boot_session_via_text(set_setting):
    test_session_path = speaker_gate._session_path
    set_setting("speaker_verify_enabled", True)

    # Start unlocked
    save_boot_unlock_session(verified=True, session_path=test_session_path)
    assert speaker_gate.is_verified()
    assert is_boot_unlocked(test_session_path)

    try:
        # Execute lock command
        result = execute_command("NYRA lock ho jaa")
        assert result.ok is True
        assert result.command_name == "voice_lock"
        assert result.response == LOCKED_NOW_REPLY

        # Verifies that session is locked
        assert is_boot_unlocked(test_session_path) is False
        assert speaker_gate.is_verified() is False
    finally:
        speaker_gate.reset()
