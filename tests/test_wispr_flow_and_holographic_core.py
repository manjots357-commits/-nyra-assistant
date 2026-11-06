"""
Tests for:
1. Pure circular Holographic AI Core Reactor (no rectangular screenshot artifact).
2. Wispr Flow Instant Dictation & Auto-Execute mode in HUD.
3. Chat drawer closed by default on startup.
4. Voice Unlock sync via text/orchestrator (Wispr Flow / HUD) and mic filter relaxation.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.ai.orchestrator import execute_command
from app.voice.speaker_verify import (
    clear_boot_unlock_session,
    is_boot_unlocked,
    save_boot_unlock_session,
    speaker_gate,
    VERIFIED_REPLY,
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


def test_wispr_flow_ui_and_auto_execute_controls_present():
    html = _read_hud_html()

    # Persistent floating command bar elements
    assert 'id="wisprCommandContainer"' in html
    assert 'id="wisprModeToggle"' in html
    assert 'WISPR FLOW MODE: ON' in html
    assert 'id="wisprBarInput"' in html
    assert 'id="wisprSendBtn"' in html
    assert 'wispr-pulse-indicator' in html

    # Auto-execute debounce and terminal punctuation detection in script
    assert "wisprDebounceTimer" in html
    assert "400" in html
    assert "focusWisprInput" in html


def test_orchestrator_verify_my_voice_unlocks_boot_session_via_text(tmp_path, set_setting):
    test_session_path = tmp_path / "voice_unlock_session.json"
    set_setting("voice_unlock_session_path", str(test_session_path))

    # Start locked
    clear_boot_unlock_session(session_path=test_session_path)
    speaker_gate.reset()
    assert not is_boot_unlocked(test_session_path)

    try:
        # Execute text verify command (as typed or dictated via Wispr Flow)
        result = execute_command("verify my voice")
        assert result.ok is True
        assert result.command_name == "voice_verify"
        assert result.response == VERIFIED_REPLY

        # Verifies that Once-Per-Boot session is unlocked
        assert is_boot_unlocked(test_session_path) is True
        assert speaker_gate.is_verified() is True
    finally:
        speaker_gate.reset()


def test_orchestrator_lock_phrase_locks_boot_session_via_text(tmp_path, set_setting):
    test_session_path = tmp_path / "voice_unlock_session.json"
    set_setting("voice_unlock_session_path", str(test_session_path))

    # Start unlocked
    save_boot_unlock_session(verified=True, session_path=test_session_path)
    speaker_gate._verified = True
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
