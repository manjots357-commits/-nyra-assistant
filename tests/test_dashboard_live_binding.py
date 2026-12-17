"""
Integration test verifying live dashboard server TCP/HTTP binding,
port acceptance, auto-launch readiness, and wake-word alias verification.
"""
from __future__ import annotations

import socket
import urllib.request
import pytest

from app.core.config import settings
from app.voice import wakeword as ww
from main import DashboardServer, wait_for_port


def _get_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_dashboard_server_binds_and_serves_live_http_request(set_setting):
    set_setting("wake_word_autostart", False)
    test_port = _get_free_port()
    server = DashboardServer(host="127.0.0.1", port=test_port)
    server.start()
    try:
        assert server.wait_until_ready(timeout=10.0), f"Dashboard failed to bind to 127.0.0.1:{test_port}"

        # Real live TCP/HTTP connection to the server
        url = f"http://127.0.0.1:{test_port}/"
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            assert resp.status == 200
            content = resp.read().decode("utf-8")
            assert "Cyber" in content
            assert "AI ASSISTANT" in content.upper()

        # Check classic endpoint
        classic_url = f"http://127.0.0.1:{test_port}/classic"
        with urllib.request.urlopen(urllib.request.Request(classic_url), timeout=5.0) as resp:
            assert resp.status == 200

        # Check API status endpoint with bearer token
        status_url = f"http://127.0.0.1:{test_port}/api/status"
        api_req = urllib.request.Request(status_url, headers={"Authorization": f"Bearer {settings.dashboard_token}"})
        with urllib.request.urlopen(api_req, timeout=5.0) as resp:
            assert resp.status == 200
    finally:
        server.stop()


def test_wake_aliases_include_saiber_siber_cypher_and_match_verify_intent():
    for alias in ("saiber", "siber", "cypher"):
        assert alias in ww.NAME_VARIANTS

    phrases = ["cyber wake up"]

    # "<alias> verify my voice" triggers immediate verification match
    assert ww.phrase_detected("Saiber, verify my voice.", phrases) is True
    assert ww.phrase_detected("saiber verify my voice", phrases) is True
    assert ww.phrase_detected("Siber, verify my voice.", phrases) is True
    assert ww.phrase_detected("Cypher, verify my voice.", phrases) is True
    assert ww.phrase_detected("Cyber, verify my voice.", phrases) is True

    # Standalone aliases without wake up or verify do NOT match
    assert ww.phrase_detected("saiber", phrases) is False
    assert ww.phrase_detected("siber", phrases) is False
    assert ww.phrase_detected("cypher", phrases) is False

    # Standalone "verify my voice" without any alias does NOT match
    assert ww.phrase_detected("verify my voice", phrases) is False

    # Full wake up phrases still match
    assert ww.phrase_detected("saiber wake up", phrases) is True
    assert ww.phrase_detected("siber wake up", phrases) is True
    assert ww.phrase_detected("cypher wake up", phrases) is True
