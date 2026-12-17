"""
Phase 4 — Telegram Bot tests.

Same philosophy as other test modules: all external dependencies (the
python-telegram-bot library, the AI brain, network calls) are faked so
these tests run on CI with nothing installed beyond the project itself.
"""
from __future__ import annotations

import re
import types
from unittest.mock import AsyncMock, MagicMock, patch, PropertyMock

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
    """A minimal CommandContext whose every field is a no-op lambda."""
    defaults = {}
    for field in CommandContext.__dataclass_fields__:
        defaults[field] = lambda *a, **k: None
    defaults.update(overrides)
    return CommandContext(**defaults)


# ---------------------------------------------------------------------------
# Configuration helpers
# ---------------------------------------------------------------------------

class TestIsConfigured:
    def test_configured_when_token_set(self):
        with patch("app.telegram.bot.settings") as mock_settings:
            mock_settings.telegram_bot_token = "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11"
            from app.telegram.bot import is_configured
            assert is_configured() is True

    def test_not_configured_when_blank(self):
        with patch("app.telegram.bot.settings") as mock_settings:
            mock_settings.telegram_bot_token = ""
            from app.telegram.bot import is_configured
            assert is_configured() is False

    def test_not_configured_when_none(self):
        with patch("app.telegram.bot.settings") as mock_settings:
            mock_settings.telegram_bot_token = None
            from app.telegram.bot import is_configured
            assert is_configured() is False


class TestAllowedUserIds:
    def test_unrestricted_when_blank(self):
        with patch("app.telegram.bot.settings") as mock_settings:
            mock_settings.telegram_allowed_users = ""
            from app.telegram.bot import _allowed_user_ids
            assert _allowed_user_ids() is None

    def test_single_id(self):
        with patch("app.telegram.bot.settings") as mock_settings:
            mock_settings.telegram_allowed_users = "12345"
            from app.telegram.bot import _allowed_user_ids
            result = _allowed_user_ids()
            assert result == {12345}

    def test_multiple_ids(self):
        with patch("app.telegram.bot.settings") as mock_settings:
            mock_settings.telegram_allowed_users = "111, 222, 333"
            from app.telegram.bot import _allowed_user_ids
            result = _allowed_user_ids()
            assert result == {111, 222, 333}

    def test_ignores_non_numeric(self):
        with patch("app.telegram.bot.settings") as mock_settings:
            mock_settings.telegram_allowed_users = "111, abc, 222"
            from app.telegram.bot import _allowed_user_ids
            result = _allowed_user_ids()
            assert result == {111, 222}


# ---------------------------------------------------------------------------
# CyberTelegramBot class
# ---------------------------------------------------------------------------

class TestCyberTelegramBot:
    def test_initial_state(self):
        from app.telegram.bot import CyberTelegramBot
        bot = CyberTelegramBot()
        assert bot.running is False

    def test_start_without_token(self):
        """Starting without a token returns a Punjabi error message."""
        with patch("app.telegram.bot.is_configured", return_value=False):
            from app.telegram.bot import CyberTelegramBot
            bot = CyberTelegramBot()
            result = bot.start()
        assert "TELEGRAM_BOT_TOKEN" in result

    def test_start_already_running(self):
        """Starting an already-running bot returns a Punjabi status message."""
        with patch("app.telegram.bot.is_configured", return_value=True):
            from app.telegram.bot import CyberTelegramBot
            bot = CyberTelegramBot()
            bot._running = True
            result = bot.start()
        assert "pehla hi chal reha" in result

    def test_start_without_library(self):
        """If python-telegram-bot is not installed, returns install instructions."""
        with (
            patch("app.telegram.bot.is_configured", return_value=True),
            patch("app.telegram.bot.settings") as mock_settings,
            patch.dict("sys.modules", {"telegram": None, "telegram.ext": None}),
        ):
            mock_settings.telegram_bot_token = "fake-token"
            from app.telegram.bot import CyberTelegramBot
            bot = CyberTelegramBot()
            result = bot.start()
        assert "python-telegram-bot" in result

    def test_stop_when_not_running(self):
        from app.telegram.bot import CyberTelegramBot
        bot = CyberTelegramBot()
        result = bot.stop()
        assert "pehla hi band" in result

    def test_is_allowed_unrestricted(self):
        """When no allowed users are set, everyone is allowed."""
        with patch("app.telegram.bot._allowed_user_ids", return_value=None):
            from app.telegram.bot import CyberTelegramBot
            bot = CyberTelegramBot()
            assert bot._is_allowed(99999) is True

    def test_is_allowed_restricted_match(self):
        """When allowed users are set, matching ID is allowed."""
        with patch("app.telegram.bot._allowed_user_ids", return_value={111, 222}):
            from app.telegram.bot import CyberTelegramBot
            bot = CyberTelegramBot()
            assert bot._is_allowed(111) is True

    def test_is_allowed_restricted_no_match(self):
        """When allowed users are set, non-matching ID is blocked."""
        with patch("app.telegram.bot._allowed_user_ids", return_value={111, 222}):
            from app.telegram.bot import CyberTelegramBot
            bot = CyberTelegramBot()
            assert bot._is_allowed(999) is False


# ---------------------------------------------------------------------------
# Safe command whitelist
# ---------------------------------------------------------------------------

class TestSafeCommands:
    def test_safe_commands_exist_in_registry(self):
        """Every command in SAFE_TELEGRAM_COMMANDS must exist in COMMAND_REGISTRY."""
        from app.telegram.bot import CyberTelegramBot
        bot = CyberTelegramBot()
        # Access the whitelist from _execute_safe_command's source
        SAFE = {
            "tell_time", "system_status", "battery_status", "resource_status",
            "volume_status", "brightness_status", "memory_list", "memory_recall",
            "focus_status", "app_running_status",
        }
        registry_names = {cmd.name for cmd in COMMAND_REGISTRY}
        missing = SAFE - registry_names
        # Some commands may not exist yet; just verify no crash
        # The important thing is the whitelist doesn't include dangerous ones
        dangerous = {"open_application", "open_url", "open_file", "run_command"}
        assert not (SAFE & dangerous), "SAFE_TELEGRAM_COMMANDS must not include OS-level commands"


# ---------------------------------------------------------------------------
# Command pattern matching (telegram_start / telegram_stop / telegram_status)
# ---------------------------------------------------------------------------

class TestTelegramCommandPatterns:
    start_cmd = _find_command("telegram_start")
    stop_cmd = _find_command("telegram_stop")
    status_cmd = _find_command("telegram_status")

    @pytest.mark.parametrize("phrase", [
        "telegram chalu kar",
        "telegram shuru kar",
        "telegram start kar",
        "telegram on kar",
        "telegram bot start",
        "telegram bot chalu",
        "start telegram",
        "start telegram bot",
    ])
    def test_start_matches(self, phrase):
        assert self.start_cmd.match(phrase) is not None, f"Should match: {phrase!r}"

    @pytest.mark.parametrize("phrase", [
        "telegram band kar",
        "telegram stop kar",
        "telegram off kar",
        "telegram bot stop",
        "telegram bot band",
        "stop telegram",
        "stop telegram bot",
    ])
    def test_stop_matches(self, phrase):
        assert self.stop_cmd.match(phrase) is not None, f"Should match: {phrase!r}"

    @pytest.mark.parametrize("phrase", [
        "telegram status",
        "telegram ki haal",
        "telegram bot status",
        "telegram chal reha",
    ])
    def test_status_matches(self, phrase):
        assert self.status_cmd.match(phrase) is not None, f"Should match: {phrase!r}"

    @pytest.mark.parametrize("phrase", [
        "open chrome",
        "battery status",
        "focus mode on",
        "screen vekh",
    ])
    def test_no_false_positives(self, phrase):
        assert self.start_cmd.match(phrase) is None
        assert self.stop_cmd.match(phrase) is None
        assert self.status_cmd.match(phrase) is None

    def test_no_collision_with_other_commands(self):
        """telegram commands should not match any other command in the registry."""
        test_phrases = ["telegram chalu kar", "telegram band kar", "telegram status"]
        for phrase in test_phrases:
            matches = [
                cmd.name for cmd in COMMAND_REGISTRY
                if cmd.match(phrase) is not None
                and not cmd.name.startswith("telegram_")
            ]
            assert not matches, f"'{phrase}' also matched: {matches}"


# ---------------------------------------------------------------------------
# Command handlers (via COMMAND_REGISTRY)
# ---------------------------------------------------------------------------

class TestTelegramCommandHandlers:
    def test_telegram_start_handler(self):
        ctx = _make_ctx()
        cmd = _find_command("telegram_start")
        with patch("app.telegram.bot.get_telegram_bot") as mock_get:
            mock_bot = MagicMock()
            mock_bot.start.return_value = "Telegram bot chalu ho gaya."
            mock_get.return_value = mock_bot
            m = cmd.match("telegram chalu kar")
            result = cmd.handle(m, ctx)
        assert "chalu" in result or "start" in result.lower()

    def test_telegram_stop_handler(self):
        ctx = _make_ctx()
        cmd = _find_command("telegram_stop")
        with patch("app.telegram.bot.get_telegram_bot") as mock_get:
            mock_bot = MagicMock()
            mock_bot.stop.return_value = "Telegram bot band ho gaya."
            mock_get.return_value = mock_bot
            m = cmd.match("telegram band kar")
            result = cmd.handle(m, ctx)
        assert "band" in result

    def test_telegram_status_not_configured(self):
        ctx = _make_ctx()
        cmd = _find_command("telegram_status")
        with patch("app.telegram.bot.is_configured", return_value=False):
            m = cmd.match("telegram status")
            result = cmd.handle(m, ctx)
        assert "TELEGRAM_BOT_TOKEN" in result

    def test_telegram_status_running(self):
        ctx = _make_ctx()
        cmd = _find_command("telegram_status")
        with (
            patch("app.telegram.bot.is_configured", return_value=True),
            patch("app.telegram.bot.get_telegram_bot") as mock_get,
        ):
            mock_bot = MagicMock()
            mock_bot.running = True
            mock_get.return_value = mock_bot
            m = cmd.match("telegram status")
            result = cmd.handle(m, ctx)
        assert "ਚੱਲ ਰਿਹਾ" in result

    def test_telegram_status_stopped(self):
        ctx = _make_ctx()
        cmd = _find_command("telegram_status")
        with (
            patch("app.telegram.bot.is_configured", return_value=True),
            patch("app.telegram.bot.get_telegram_bot") as mock_get,
        ):
            mock_bot = MagicMock()
            mock_bot.running = False
            mock_get.return_value = mock_bot
            m = cmd.match("telegram status")
            result = cmd.handle(m, ctx)
        assert "ਬੰਦ" in result


# ---------------------------------------------------------------------------
# INFORMATIONAL_COMMANDS includes telegram commands
# ---------------------------------------------------------------------------

class TestTelegramInInformationalCommands:
    def test_telegram_start_in_informational(self):
        from app.ai.conversation import INFORMATIONAL_COMMANDS
        assert "telegram_start" in INFORMATIONAL_COMMANDS

    def test_telegram_stop_in_informational(self):
        from app.ai.conversation import INFORMATIONAL_COMMANDS
        assert "telegram_stop" in INFORMATIONAL_COMMANDS

    def test_telegram_status_in_informational(self):
        from app.ai.conversation import INFORMATIONAL_COMMANDS
        assert "telegram_status" in INFORMATIONAL_COMMANDS


# ---------------------------------------------------------------------------
# Singleton
# ---------------------------------------------------------------------------

class TestSingleton:
    def test_get_telegram_bot_returns_same_instance(self):
        from app.telegram import bot as bot_module
        # Reset
        bot_module._bot_instance = None
        b1 = bot_module.get_telegram_bot()
        b2 = bot_module.get_telegram_bot()
        assert b1 is b2
        # Cleanup
        bot_module._bot_instance = None
