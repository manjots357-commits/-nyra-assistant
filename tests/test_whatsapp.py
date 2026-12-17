"""
Tests for Cyber Phase 9: WhatsApp Integration.

Tests the WhatsApp client module, phone number normalization,
voice command handlers, and command regex patterns.
Uses mocked API responses (no real WhatsApp calls).
"""
from __future__ import annotations

import json
import re
import unittest
from unittest.mock import patch, MagicMock


# ---------------------------------------------------------------------------
# WhatsApp client tests
# ---------------------------------------------------------------------------

class TestWhatsAppClient(unittest.TestCase):
    """Test app.whatsapp.client functions with mocked HTTP."""

    def _mock_urlopen(self, response_data: dict, status=200):
        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps(response_data).encode()
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)
        return mock_resp

    @patch("app.whatsapp.client.settings")
    def test_is_configured_true(self, mock_settings):
        mock_settings.whatsapp_access_token = "test-token"
        mock_settings.whatsapp_phone_id = "123456"
        from app.whatsapp.client import is_configured
        self.assertTrue(is_configured())

    @patch("app.whatsapp.client.settings")
    def test_is_configured_false_no_token(self, mock_settings):
        mock_settings.whatsapp_access_token = ""
        mock_settings.whatsapp_phone_id = "123456"
        from app.whatsapp.client import is_configured
        self.assertFalse(is_configured())

    @patch("app.whatsapp.client.settings")
    def test_is_configured_false_no_phone(self, mock_settings):
        mock_settings.whatsapp_access_token = "test-token"
        mock_settings.whatsapp_phone_id = ""
        from app.whatsapp.client import is_configured
        self.assertFalse(is_configured())


class TestPhoneNormalization(unittest.TestCase):
    """Test the _normalize_phone helper."""

    def test_with_plus_and_spaces(self):
        from app.whatsapp.client import _normalize_phone
        self.assertEqual(_normalize_phone("+91 86991 51586"), "918699151586")

    def test_with_plus_no_spaces(self):
        from app.whatsapp.client import _normalize_phone
        self.assertEqual(_normalize_phone("+918699151586"), "918699151586")

    def test_ten_digit_indian(self):
        """10-digit starting with 6-9 should get 91 prefix."""
        from app.whatsapp.client import _normalize_phone
        self.assertEqual(_normalize_phone("8699151586"), "918699151586")

    def test_ten_digit_with_leading_zero(self):
        """Leading 0 stripped and 91 added."""
        from app.whatsapp.client import _normalize_phone
        self.assertEqual(_normalize_phone("08699151586"), "918699151586")

    def test_with_dashes(self):
        from app.whatsapp.client import _normalize_phone
        self.assertEqual(_normalize_phone("+91-86991-51586"), "918699151586")

    def test_with_parentheses(self):
        from app.whatsapp.client import _normalize_phone
        self.assertEqual(_normalize_phone("(+91) 8699151586"), "918699151586")

    def test_already_international(self):
        """Already has country code, no changes needed beyond cleanup."""
        from app.whatsapp.client import _normalize_phone
        self.assertEqual(_normalize_phone("918699151586"), "918699151586")

    def test_us_number_passthrough(self):
        """Non-Indian numbers should pass through without 91 prefix."""
        from app.whatsapp.client import _normalize_phone
        # 11-digit starting with 1 — not 10 digits and not starting with 6-9
        self.assertEqual(_normalize_phone("+14155552671"), "14155552671")


class TestSendMessage(unittest.TestCase):
    """Test send_message function."""

    def _mock_urlopen(self, response_data: dict):
        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps(response_data).encode()
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)
        return mock_resp

    @patch("app.whatsapp.client.is_configured", return_value=False)
    def test_send_not_configured(self, _):
        from app.whatsapp.client import send_message
        result = send_message("+919876543210", "hello")
        self.assertIn("set nai hoya", result)

    @patch("app.whatsapp.client.settings")
    @patch("urllib.request.urlopen")
    @patch("app.whatsapp.client.is_configured", return_value=True)
    def test_send_success(self, _, mock_urlopen, mock_settings):
        mock_settings.whatsapp_access_token = "test-token"
        mock_settings.whatsapp_phone_id = "12345"
        mock_urlopen.return_value = self._mock_urlopen({
            "messages": [{"id": "wamid.HBgLMTIzNDU2Nzg5MDIUA"}]
        })
        from app.whatsapp.client import send_message
        result = send_message("+919876543210", "hello ji")
        self.assertIn("bhej ditta", result)
        self.assertIn("+919876543210", result)


class TestSendTemplateMessage(unittest.TestCase):
    """Test send_template_message function."""

    def _mock_urlopen(self, response_data: dict):
        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps(response_data).encode()
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)
        return mock_resp

    @patch("app.whatsapp.client.is_configured", return_value=False)
    def test_template_not_configured(self, _):
        from app.whatsapp.client import send_template_message
        result = send_template_message("+919876543210")
        self.assertIn("set nai hoya", result)

    @patch("app.whatsapp.client.settings")
    @patch("urllib.request.urlopen")
    @patch("app.whatsapp.client.is_configured", return_value=True)
    def test_template_success(self, _, mock_urlopen, mock_settings):
        mock_settings.whatsapp_access_token = "test-token"
        mock_settings.whatsapp_phone_id = "12345"
        mock_urlopen.return_value = self._mock_urlopen({
            "messages": [{"id": "wamid.abc"}]
        })
        from app.whatsapp.client import send_template_message
        result = send_template_message("+919876543210", "hello_world")
        self.assertIn("template", result)
        self.assertIn("hello_world", result)


class TestGetStatus(unittest.TestCase):
    """Test get_status function."""

    def _mock_urlopen(self, response_data: dict):
        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps(response_data).encode()
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)
        return mock_resp

    @patch("app.whatsapp.client.is_configured", return_value=False)
    def test_status_not_configured(self, _):
        from app.whatsapp.client import get_status
        result = get_status()
        self.assertIn("set nai hoya", result)
        self.assertIn("WHATSAPP_ACCESS_TOKEN", result)

    @patch("app.whatsapp.client.settings")
    @patch("urllib.request.urlopen")
    @patch("app.whatsapp.client.is_configured", return_value=True)
    def test_status_connected(self, _, mock_urlopen, mock_settings):
        mock_settings.whatsapp_access_token = "test-token"
        mock_settings.whatsapp_phone_id = "12345"
        mock_urlopen.return_value = self._mock_urlopen({
            "display_phone_number": "+1 555 123 4567",
            "quality_rating": "GREEN",
            "verified_name": "Cyber Test Business",
        })
        from app.whatsapp.client import get_status
        result = get_status()
        self.assertIn("connected", result)
        self.assertIn("+1 555 123 4567", result)
        self.assertIn("Cyber Test Business", result)
        self.assertIn("GREEN", result)


class TestPywhatkit(unittest.TestCase):
    """Test pywhatkit fallback path."""

    def test_pywhatkit_not_installed(self):
        import sys
        # Temporarily hide pywhatkit if present
        original = sys.modules.get("pywhatkit")
        sys.modules["pywhatkit"] = None
        try:
            from app.whatsapp.client import send_message_pywhatkit
            result = send_message_pywhatkit("+919876543210", "test")
            self.assertIn("pywhatkit install nai", result)
        finally:
            if original is not None:
                sys.modules["pywhatkit"] = original
            else:
                del sys.modules["pywhatkit"]


# ---------------------------------------------------------------------------
# WhatsApp command pattern tests
# ---------------------------------------------------------------------------

class TestWhatsAppCommandPatterns(unittest.TestCase):
    """Test that WhatsApp voice command regex patterns match expected inputs."""

    def _match(self, pattern_str: str, text: str):
        pat = re.compile(pattern_str, re.IGNORECASE)
        return pat.search(text.lower().strip())

    def test_whatsapp_send_patterns(self):
        pattern = (
            r"\bwhatsapp\s+(?:bhej|send)\s+(?P<to>\+?\d[\d\s-]+)\s+(?P<msg>.+)$"
            r"|\bsend\s+whatsapp\s+(?:to\s+)?(?P<to2>\+?\d[\d\s-]+)\s+(?P<msg2>.+)$"
        )
        m = self._match(pattern, "whatsapp bhej +919876543210 hello ji")
        self.assertIsNotNone(m)

        m = self._match(pattern, "whatsapp send 9876543210 kiven aa")
        self.assertIsNotNone(m)

        m = self._match(pattern, "send whatsapp to +919876543210 meeting aa ajj")
        self.assertIsNotNone(m)

        # Should NOT match without phone number
        m = self._match(pattern, "whatsapp send hello")
        self.assertIsNone(m)

    def test_whatsapp_status_patterns(self):
        pattern = (
            r"\bwhatsapp\s+(?:status|connection|connected|check)\b"
            r"|\bwhatsapp\s+(?:chal|kaam\s+kar)\s+reha\b"
        )
        self.assertIsNotNone(self._match(pattern, "whatsapp status"))
        self.assertIsNotNone(self._match(pattern, "whatsapp connection"))
        self.assertIsNotNone(self._match(pattern, "whatsapp chal reha"))
        self.assertIsNotNone(self._match(pattern, "whatsapp kaam kar reha"))
        self.assertIsNone(self._match(pattern, "hello cyber"))


if __name__ == "__main__":
    unittest.main()
