"""
Phase 1 tests: config loading, database layer, system status, and the
dashboard API's auth behaviour. Run with:

    pytest -q
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app.core import database  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.system_status import get_system_status  # noqa: E402
from app.security.permissions import PermissionLevel  # noqa: E402
from app.dashboard.server import app  # noqa: E402


def test_settings_have_sane_defaults():
    assert settings.port > 0
    assert settings.host
    assert settings.dashboard_token  # never empty, even without .env


def test_database_roundtrip(tmp_path, monkeypatch):
    database.init_db()
    database.log_activity("test", "unit test event", "detail here")
    items = database.recent_activity(limit=5)
    assert any(i["event"] == "unit test event" for i in items)
    database.clear_activity()
    assert database.recent_activity(limit=5) == []


def test_system_status_shape():
    status = get_system_status()
    for key in ("cpu_percent", "ram_percent", "disk_percent", "network_connected", "hostname"):
        assert key in status


def test_permission_levels_order():
    assert PermissionLevel.SAFE < PermissionLevel.LOW_RISK < PermissionLevel.CONFIRM_REQUIRED < PermissionLevel.HIGH_RISK
    assert PermissionLevel.CONFIRM_REQUIRED.requires_confirmation
    assert not PermissionLevel.SAFE.requires_confirmation


def test_dashboard_health_is_public():
    client = TestClient(app)
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_dashboard_status_requires_token():
    client = TestClient(app)
    res = client.get("/api/status")
    assert res.status_code == 401


def test_dashboard_status_with_valid_token():
    client = TestClient(app)
    res = client.get("/api/status", headers={"Authorization": f"Bearer {settings.dashboard_token}"})
    assert res.status_code == 200
    body = res.json()
    assert body["ai_status"] == "STANDBY"
    assert "system" in body
