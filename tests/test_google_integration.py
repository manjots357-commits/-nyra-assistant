"""
Phase 5 — Google (Gmail + Drive) integration tests.

All external dependencies (Google API, network calls) are faked so these
tests run on CI with no API keys, no OAuth tokens, and no internet.
"""
from __future__ import annotations

import json
import re
import time
from unittest.mock import MagicMock, patch, mock_open

import pytest

from app.ai.commands import COMMAND_REGISTRY, CommandContext


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _find_command(name: str):
    for cmd in COMMAND_REGISTRY:
        if cmd.name == name:
            return cmd
    raise ValueError(f"Command {name!r} not found in COMMAND_REGISTRY")


def _make_ctx(**overrides) -> CommandContext:
    defaults = {}
    for field in CommandContext.__dataclass_fields__:
        defaults[field] = lambda *a, **k: None
    defaults.update(overrides)
    return CommandContext(**defaults)


# ---------------------------------------------------------------------------
# Auth module
# ---------------------------------------------------------------------------

class TestAuthIsConfigured:
    def test_configured_when_both_set(self):
        with patch("app.google.auth.settings") as s:
            s.google_client_id = "test-id"
            s.google_client_secret = "test-secret"
            from app.google.auth import is_configured
            assert is_configured() is True

    def test_not_configured_when_id_missing(self):
        with patch("app.google.auth.settings") as s:
            s.google_client_id = ""
            s.google_client_secret = "test-secret"
            from app.google.auth import is_configured
            assert is_configured() is False

    def test_not_configured_when_secret_missing(self):
        with patch("app.google.auth.settings") as s:
            s.google_client_id = "test-id"
            s.google_client_secret = ""
            from app.google.auth import is_configured
            assert is_configured() is False


class TestAuthHasToken:
    def test_has_token_when_file_exists(self):
        with patch("app.google.auth.TOKEN_FILE") as mock_path:
            mock_path.exists.return_value = True
            from app.google.auth import has_token
            assert has_token() is True

    def test_no_token_when_file_missing(self):
        with patch("app.google.auth.TOKEN_FILE") as mock_path:
            mock_path.exists.return_value = False
            from app.google.auth import has_token
            assert has_token() is False


class TestAuthTokenExpiry:
    def test_expired_token(self):
        from app.google.auth import _is_expired
        assert _is_expired({"expires_at": time.time() - 100}) is True

    def test_valid_token(self):
        from app.google.auth import _is_expired
        assert _is_expired({"expires_at": time.time() + 3600}) is False

    def test_expired_within_buffer(self):
        from app.google.auth import _is_expired
        # Within 60s buffer → treated as expired
        assert _is_expired({"expires_at": time.time() + 30}) is True


class TestAuthGetValidToken:
    def test_not_configured_raises(self):
        from app.google.auth import GoogleAuthError, get_valid_token
        with patch("app.google.auth.is_configured", return_value=False):
            with pytest.raises(GoogleAuthError, match="GOOGLE_CLIENT_ID"):
                get_valid_token()

    def test_no_token_file_raises(self):
        from app.google.auth import GoogleAuthError, get_valid_token
        with (
            patch("app.google.auth.is_configured", return_value=True),
            patch("app.google.auth._load_token", return_value=None),
        ):
            with pytest.raises(GoogleAuthError, match="authorize"):
                get_valid_token()

    def test_valid_token_returned(self):
        from app.google.auth import get_valid_token
        token_data = {
            "access_token": "ya29.test-token",
            "expires_at": time.time() + 3600,
            "refresh_token": "1//test-refresh",
        }
        with (
            patch("app.google.auth.is_configured", return_value=True),
            patch("app.google.auth._load_token", return_value=token_data),
        ):
            result = get_valid_token()
        assert result == "ya29.test-token"


class TestConsentUrl:
    def test_url_contains_client_id(self):
        with patch("app.google.auth.settings") as s:
            s.google_client_id = "test-client-id-123"
            s.google_client_secret = "secret"
            from app.google.auth import get_consent_url
            url = get_consent_url()
        assert "test-client-id-123" in url
        assert "accounts.google.com" in url


# ---------------------------------------------------------------------------
# Gmail module
# ---------------------------------------------------------------------------

class TestGmailListInbox:
    def test_not_configured_returns_error(self):
        from app.google.auth import GoogleAuthError
        # gmail imports get_valid_token inside list_inbox(), so the patch
        # belongs on app.google.auth (gmail has no module-level name).
        with patch("app.google.auth.get_valid_token", side_effect=GoogleAuthError("Not configured")):
            from app.google.gmail import list_inbox
            result = list_inbox()
        assert "Not configured" in result or "GOOGLE_CLIENT" in result

    def test_empty_inbox(self):
        fake_response = MagicMock()
        fake_response.read.return_value = json.dumps({"messages": []}).encode()
        fake_response.__enter__ = MagicMock(return_value=fake_response)
        fake_response.__exit__ = MagicMock(return_value=False)

        with (
            patch("app.google.auth.get_valid_token", return_value="fake-token"),
            patch("app.google.auth.is_configured", return_value=True),
            patch("urllib.request.urlopen", return_value=fake_response),
        ):
            from app.google.gmail import list_inbox
            result = list_inbox()
        assert "nai aa" in result or "saaf" in result.lower()

    def test_inbox_with_messages(self):
        """When API returns messages, list_inbox formats them."""
        # First call: list messages
        list_resp = MagicMock()
        list_resp.read.return_value = json.dumps({
            "messages": [{"id": "msg1"}, {"id": "msg2"}]
        }).encode()
        list_resp.__enter__ = MagicMock(return_value=list_resp)
        list_resp.__exit__ = MagicMock(return_value=False)

        # Second/third call: get message details
        msg_resp = MagicMock()
        msg_resp.read.return_value = json.dumps({
            "payload": {
                "headers": [
                    {"name": "From", "value": "Test User <test@example.com>"},
                    {"name": "Subject", "value": "Test Subject"},
                ]
            }
        }).encode()
        msg_resp.__enter__ = MagicMock(return_value=msg_resp)
        msg_resp.__exit__ = MagicMock(return_value=False)

        with (
            patch("app.google.auth.get_valid_token", return_value="fake-token"),
            patch("app.google.auth.is_configured", return_value=True),
            patch("urllib.request.urlopen", side_effect=[list_resp, msg_resp, msg_resp]),
        ):
            from app.google.gmail import list_inbox
            result = list_inbox()
        assert "Test User" in result
        assert "Test Subject" in result


class TestGmailSendEmail:
    def test_send_success(self):
        send_resp = MagicMock()
        send_resp.read.return_value = json.dumps({"id": "sent123"}).encode()
        send_resp.__enter__ = MagicMock(return_value=send_resp)
        send_resp.__exit__ = MagicMock(return_value=False)

        with (
            patch("app.google.auth.get_valid_token", return_value="fake-token"),
            patch("app.google.auth.is_configured", return_value=True),
            patch("urllib.request.urlopen", return_value=send_resp),
        ):
            from app.google.gmail import send_email
            result = send_email("test@example.com", "Hello", "Test body")
        assert "bhej ditti" in result


class TestGmailUnreadCount:
    def test_count_zero(self):
        resp = MagicMock()
        resp.read.return_value = json.dumps({"resultSizeEstimate": 0}).encode()
        resp.__enter__ = MagicMock(return_value=resp)
        resp.__exit__ = MagicMock(return_value=False)

        with (
            patch("app.google.auth.get_valid_token", return_value="fake-token"),
            patch("app.google.auth.is_configured", return_value=True),
            patch("urllib.request.urlopen", return_value=resp),
        ):
            from app.google.gmail import get_unread_count
            result = get_unread_count()
        assert "saaf" in result or "nai" in result

    def test_count_nonzero(self):
        resp = MagicMock()
        resp.read.return_value = json.dumps({"resultSizeEstimate": 15}).encode()
        resp.__enter__ = MagicMock(return_value=resp)
        resp.__exit__ = MagicMock(return_value=False)

        with (
            patch("app.google.auth.get_valid_token", return_value="fake-token"),
            patch("app.google.auth.is_configured", return_value=True),
            patch("urllib.request.urlopen", return_value=resp),
        ):
            from app.google.gmail import get_unread_count
            result = get_unread_count()
        assert "15" in result


# ---------------------------------------------------------------------------
# Drive module
# ---------------------------------------------------------------------------

class TestDriveListFiles:
    def test_empty_drive(self):
        resp = MagicMock()
        resp.read.return_value = json.dumps({"files": []}).encode()
        resp.__enter__ = MagicMock(return_value=resp)
        resp.__exit__ = MagicMock(return_value=False)

        with (
            patch("app.google.auth.get_valid_token", return_value="fake-token"),
            patch("app.google.auth.is_configured", return_value=True),
            patch("urllib.request.urlopen", return_value=resp),
        ):
            from app.google.drive import list_recent_files
            result = list_recent_files()
        assert "nai mili" in result

    def test_files_listed(self):
        resp = MagicMock()
        resp.read.return_value = json.dumps({
            "files": [
                {"name": "Report.pdf", "mimeType": "application/pdf", "size": "1048576"},
                {"name": "Budget", "mimeType": "application/vnd.google-apps.spreadsheet"},
            ]
        }).encode()
        resp.__enter__ = MagicMock(return_value=resp)
        resp.__exit__ = MagicMock(return_value=False)

        with (
            patch("app.google.auth.get_valid_token", return_value="fake-token"),
            patch("app.google.auth.is_configured", return_value=True),
            patch("urllib.request.urlopen", return_value=resp),
        ):
            from app.google.drive import list_recent_files
            result = list_recent_files()
        assert "Report.pdf" in result
        assert "PDF" in result
        assert "Budget" in result
        assert "Google Sheet" in result


class TestDriveSearch:
    def test_no_results(self):
        resp = MagicMock()
        resp.read.return_value = json.dumps({"files": []}).encode()
        resp.__enter__ = MagicMock(return_value=resp)
        resp.__exit__ = MagicMock(return_value=False)

        with (
            patch("app.google.auth.get_valid_token", return_value="fake-token"),
            patch("app.google.auth.is_configured", return_value=True),
            patch("urllib.request.urlopen", return_value=resp),
        ):
            from app.google.drive import search_files
            result = search_files("nonexistent")
        assert "nai mili" in result


class TestDriveStorage:
    def test_storage_info(self):
        resp = MagicMock()
        resp.read.return_value = json.dumps({
            "storageQuota": {
                "usage": str(5 * 1024 ** 3),  # 5 GB
                "limit": str(15 * 1024 ** 3),  # 15 GB
            },
            "user": {"displayName": "Manjot Singh"},
        }).encode()
        resp.__enter__ = MagicMock(return_value=resp)
        resp.__exit__ = MagicMock(return_value=False)

        with (
            patch("app.google.auth.get_valid_token", return_value="fake-token"),
            patch("app.google.auth.is_configured", return_value=True),
            patch("urllib.request.urlopen", return_value=resp),
        ):
            from app.google.drive import get_storage_info
            result = get_storage_info()
        assert "Manjot Singh" in result
        assert "5.0 GB" in result
        assert "15.0 GB" in result


class TestDriveFriendlyHelpers:
    def test_friendly_type(self):
        from app.google.drive import _friendly_type
        assert _friendly_type("application/pdf") == "PDF"
        assert _friendly_type("application/vnd.google-apps.document") == "Google Doc"
        assert _friendly_type("application/vnd.google-apps.spreadsheet") == "Google Sheet"
        assert _friendly_type("image/jpeg") == "Image"
        assert _friendly_type("video/mp4") == "Video"
        assert _friendly_type("application/octet-stream") == "File"

    def test_friendly_size(self):
        from app.google.drive import _friendly_size
        assert _friendly_size(None) == ""
        assert _friendly_size("500") == ", 500 B"
        assert _friendly_size("10240") == ", 10 KB"
        assert _friendly_size("5242880") == ", 5.0 MB"
        assert _friendly_size("1073741824") == ", 1.0 GB"


# ---------------------------------------------------------------------------
# Command pattern matching
# ---------------------------------------------------------------------------

class TestEmailCommandPatterns:
    inbox = _find_command("email_inbox")
    count = _find_command("email_count")
    search = _find_command("email_search")
    send = _find_command("email_send")

    @pytest.mark.parametrize("phrase", [
        "email padh",
        "email check kar",
        "inbox check kar",
        "check my email",
        "read my inbox",
        "gmail vekh",
        "nayi email",
    ])
    def test_inbox_matches(self, phrase):
        assert self.inbox.match(phrase) is not None, f"Should match: {phrase!r}"

    @pytest.mark.parametrize("phrase", [
        "email kinni",
        "how many emails",
        "how many unread emails",
        "email count",
    ])
    def test_count_matches(self, phrase):
        assert self.count.match(phrase) is not None, f"Should match: {phrase!r}"

    @pytest.mark.parametrize("phrase", [
        "email search invoice",
        "search email for receipt",
        "gmail search amazon",
    ])
    def test_search_matches(self, phrase):
        assert self.search.match(phrase) is not None, f"Should match: {phrase!r}"

    def test_search_captures_query(self):
        m = self.search.match("email search invoice")
        assert m is not None
        gd = m.groupdict()
        query = (gd.get("query") or "").strip()
        assert query == "invoice"

    def test_send_captures_fields(self):
        m = self.send.match("email bhej test@example.com subject Hello World")
        assert m is not None
        gd = m.groupdict()
        assert "test@example.com" in (gd.get("to") or "")
        assert "Hello World" in (gd.get("subject") or "")


class TestDriveCommandPatterns:
    drive_list = _find_command("drive_list")
    drive_search = _find_command("drive_search")
    drive_storage = _find_command("drive_storage")
    google_status = _find_command("google_status")

    @pytest.mark.parametrize("phrase", [
        "drive vich ki aa",
        "drive files",
        "drive check",
        "my drive files",
        "drive diyan files",
        "google drive list",
    ])
    def test_list_matches(self, phrase):
        assert self.drive_list.match(phrase) is not None, f"Should match: {phrase!r}"

    @pytest.mark.parametrize("phrase", [
        "drive search report",
        "search drive for invoice",
    ])
    def test_search_matches(self, phrase):
        assert self.drive_search.match(phrase) is not None, f"Should match: {phrase!r}"

    def test_search_captures_query(self):
        m = self.drive_search.match("drive search budget")
        assert m is not None
        gd = m.groupdict()
        query = (gd.get("query") or "").strip()
        assert query == "budget"

    @pytest.mark.parametrize("phrase", [
        "drive storage",
        "drive kitni jagah",
        "google drive status",
    ])
    def test_storage_matches(self, phrase):
        assert self.drive_storage.match(phrase) is not None, f"Should match: {phrase!r}"

    @pytest.mark.parametrize("phrase", [
        "google status",
        "google connected",
    ])
    def test_google_status_matches(self, phrase):
        assert self.google_status.match(phrase) is not None, f"Should match: {phrase!r}"

    @pytest.mark.parametrize("phrase", [
        "open chrome",
        "battery status",
        "screen vekh",
        "telegram chalu kar",
    ])
    def test_no_false_positives(self, phrase):
        assert self.drive_list.match(phrase) is None
        assert self.drive_search.match(phrase) is None
        assert self.drive_storage.match(phrase) is None


# ---------------------------------------------------------------------------
# Command handlers
# ---------------------------------------------------------------------------

class TestEmailHandlers:
    def test_inbox_handler(self):
        ctx = _make_ctx()
        cmd = _find_command("email_inbox")
        with patch("app.google.gmail.list_inbox", return_value="2 nayi email(s) ne"):
            m = cmd.match("email padh")
            result = cmd.handle(m, ctx)
        assert "email" in result.lower()

    def test_count_handler(self):
        ctx = _make_ctx()
        cmd = _find_command("email_count")
        with patch("app.google.gmail.get_unread_count", return_value="5 unread email(s)"):
            m = cmd.match("email kinni")
            result = cmd.handle(m, ctx)
        assert "5" in result

    def test_google_status_not_configured(self):
        ctx = _make_ctx()
        cmd = _find_command("google_status")
        with (
            patch("app.google.auth.is_configured", return_value=False),
        ):
            m = cmd.match("google status")
            result = cmd.handle(m, ctx)
        assert "GOOGLE_CLIENT_ID" in result


class TestDriveHandlers:
    def test_list_handler(self):
        ctx = _make_ctx()
        cmd = _find_command("drive_list")
        with patch("app.google.drive.list_recent_files", return_value="3 recent files"):
            m = cmd.match("drive files")
            result = cmd.handle(m, ctx)
        assert "files" in result.lower()

    def test_storage_handler(self):
        ctx = _make_ctx()
        cmd = _find_command("drive_storage")
        with patch("app.google.drive.get_storage_info", return_value="5.0 GB used"):
            m = cmd.match("drive storage")
            result = cmd.handle(m, ctx)
        assert "5.0 GB" in result


# ---------------------------------------------------------------------------
# INFORMATIONAL_COMMANDS includes Phase 5 commands
# ---------------------------------------------------------------------------

class TestPhase5InInformationalCommands:
    def test_all_google_commands_in_informational(self):
        from app.ai.conversation import INFORMATIONAL_COMMANDS
        expected = {
            "email_inbox", "email_count", "email_search", "email_send",
            "drive_list", "drive_search", "drive_storage", "google_status",
        }
        for name in expected:
            assert name in INFORMATIONAL_COMMANDS, f"{name} should be in INFORMATIONAL_COMMANDS"


# ---------------------------------------------------------------------------
# No collisions with other commands
# ---------------------------------------------------------------------------

class TestNoCollisions:
    def test_email_padh_only_matches_email_inbox(self):
        for cmd in COMMAND_REGISTRY:
            if cmd.name.startswith("email_") or cmd.name.startswith("drive_") or cmd.name == "google_status":
                continue
            assert cmd.match("email padh") is None, f"'email padh' also matched {cmd.name}"

    def test_drive_files_only_matches_drive_list(self):
        for cmd in COMMAND_REGISTRY:
            if cmd.name.startswith("drive_") or cmd.name.startswith("email_") or cmd.name == "google_status":
                continue
            assert cmd.match("drive files") is None, f"'drive files' also matched {cmd.name}"


# --- 2026-09-25: email_send could never match ("@" was stripped) -------------

def test_send_email_to_form_fills_the_handler_fields():
    from app.ai.commands import _handle_email_send

    cmd = _find_command("email_send")
    m = cmd.match("send an email to test@example.com subject Hello body See you")
    assert m is not None
    with patch("app.google.gmail.send_email", return_value="sent") as send:
        assert _handle_email_send(m, None) == "sent"
    send.assert_called_once_with("test@example.com", "Hello", "See you")


def test_email_send_asks_for_confirmation_before_sending():
    from app.ai.orchestrator import execute_command, resolve_pending_confirmation

    with patch("app.google.gmail.send_email", return_value="sent") as send:
        r = execute_command("email bhej test@example.com subject Hello body hi")
        assert r.ok and send.call_count == 0  # asked, not sent
        resolve_pending_confirmation(confirmed=False)
        assert send.call_count == 0
