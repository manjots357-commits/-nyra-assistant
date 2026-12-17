"""
Cyber Telegram Bot — chat with Cyber from your phone.

This module provides a Telegram bot that acts as a remote interface to
Cyber's AI brain. You send a text message (Punjabi, English, Hinglish),
Cyber thinks via the same Gemini provider used by voice, and replies in
Majha Punjabi.

Setup:
  1. Talk to @BotFather on Telegram → /newbot → get a token.
  2. Set TELEGRAM_BOT_TOKEN=<your-token> in .env
  3. Optionally set TELEGRAM_ALLOWED_USERS=<your-chat-id> (comma-separated)
     to restrict who can use the bot. Leave blank to allow anyone.
  4. The bot starts automatically with the dashboard, or run standalone:
        python -m app.telegram.bot

Architecture:
  - Uses python-telegram-bot (async, webhook-free polling mode).
  - Every message goes through the SAME AI brain (app/ai/brain.py +
    app/ai/providers.py) as voice commands, so Cyber's personality,
    language, and knowledge are identical.
  - Also recognizes COMMAND_REGISTRY commands: "open chrome", "screen
    vekh", "battery status", etc. are routed to the same handlers as
    voice, and the spoken response is sent back as a Telegram message.
  - Photo messages → Gemini vision (same as "camera vekh" / "screen vekh").
  - No credentials, no passwords, no payment, no account creation done
    through this bot. It's a read/command interface only.

Security:
  - TELEGRAM_ALLOWED_USERS restricts by chat ID (not username, which can
    be changed). When set, messages from unknown chat IDs get a polite
    refusal and are logged.
  - No secrets are ever sent in a Telegram message.
  - Command execution follows the same PermissionLevel gates as voice.
"""
from __future__ import annotations

import asyncio
import threading
from typing import Optional

from app.core.config import settings
from app.core.logging_setup import get_logger

logger = get_logger("telegram.bot")

# ---------------------------------------------------------------------------
# Configuration helpers
# ---------------------------------------------------------------------------

def is_configured() -> bool:
    """True when a Telegram bot token is present in .env."""
    return bool((getattr(settings, "telegram_bot_token", "") or "").strip())


def _allowed_user_ids() -> set[int] | None:
    """Returns the set of allowed Telegram chat IDs, or None if unrestricted."""
    raw = (getattr(settings, "telegram_allowed_users", "") or "").strip()
    if not raw:
        return None
    ids = set()
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit():
            ids.add(int(part))
    return ids if ids else None


# ---------------------------------------------------------------------------
# Bot class
# ---------------------------------------------------------------------------

class CyberTelegramBot:
    """
    Long-running Telegram bot that relays messages to Cyber's AI brain.

    Lifecycle: create → start() → runs in background thread → stop().
    """

    def __init__(self):
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._app = None  # telegram.ext.Application instance

    @property
    def running(self) -> bool:
        return self._running

    def start(self) -> str:
        """Start the bot in a background thread. Returns a status string."""
        if not is_configured():
            return "Telegram bot token set nai hoya. .env vich TELEGRAM_BOT_TOKEN paa deyi."

        if self._running:
            return "Telegram bot pehla hi chal reha aa."

        try:
            from telegram.ext import (
                ApplicationBuilder,
                CommandHandler,
                MessageHandler,
                filters,
            )
        except ImportError:
            return (
                "python-telegram-bot install nai hoya Sir. PowerShell vich eh chalao: "
                "pip install python-telegram-bot"
            )

        token = (settings.telegram_bot_token or "").strip()

        self._app = ApplicationBuilder().token(token).build()

        # Register handlers
        self._app.add_handler(CommandHandler("start", self._cmd_start))
        self._app.add_handler(CommandHandler("help", self._cmd_help))
        self._app.add_handler(CommandHandler("status", self._cmd_status))
        self._app.add_handler(
            MessageHandler(filters.PHOTO, self._handle_photo)
        )
        self._app.add_handler(
            MessageHandler(filters.TEXT & ~filters.COMMAND, self._handle_text)
        )

        self._running = True
        self._thread = threading.Thread(
            target=self._run_polling, daemon=True, name="cyber-telegram-bot"
        )
        self._thread.start()
        logger.info("Telegram bot started.")
        return "Telegram bot chalu ho gaya. Phone toh gal kar sakde ho hun."

    def stop(self) -> str:
        """Stop the bot gracefully."""
        if not self._running:
            return "Telegram bot pehla hi band aa."
        self._running = False
        if self._app:
            try:
                # Signal the polling loop to stop
                asyncio.run_coroutine_threadsafe(
                    self._app.stop(), self._app.loop  # type: ignore
                )
            except Exception:
                pass
        self._app = None
        logger.info("Telegram bot stopped.")
        return "Telegram bot band ho gaya."

    def _run_polling(self):
        """Runs in the background thread."""
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            loop.run_until_complete(self._app.initialize())
            loop.run_until_complete(self._app.start())
            loop.run_until_complete(
                self._app.updater.start_polling(drop_pending_updates=True)
            )
            # Keep running until stop() is called
            while self._running:
                loop.run_until_complete(asyncio.sleep(1))
            loop.run_until_complete(self._app.updater.stop())
            loop.run_until_complete(self._app.stop())
            loop.run_until_complete(self._app.shutdown())
        except Exception as exc:
            logger.error("Telegram bot crashed: %s", exc)
            self._running = False

    # --- access control ---

    def _is_allowed(self, chat_id: int) -> bool:
        allowed = _allowed_user_ids()
        if allowed is None:
            return True
        return chat_id in allowed

    # --- command handlers ---

    async def _cmd_start(self, update, context):
        if not self._is_allowed(update.effective_chat.id):
            await update.message.reply_text("Maaf karin, tuhade lyi eh bot allow nai aa.")
            return
        await update.message.reply_text(
            "Sat Sri Akaal! Main Cyber haan — Manjot Singh di AI assistant.\n\n"
            "Kuch vi puchh sakde ho — Punjabi, English, Hinglish — main samajh jaangi.\n\n"
            "Commands:\n"
            "/status — system status\n"
            "/help — help\n\n"
            "Ya sidha gal karo, jive mere naal bolde ho!"
        )

    async def _cmd_help(self, update, context):
        if not self._is_allowed(update.effective_chat.id):
            return
        await update.message.reply_text(
            "Cyber Telegram Bot — Help\n\n"
            "• Koi vi text bhejo — main jawab deangi Punjabi ch\n"
            "• Photo bhejo — main dassangi ki dikh reha\n"
            "• Voice commands vi kaam karde: 'battery status', 'system status',\n"
            "  'open chrome', 'focus mode', 'screen vekh', etc.\n\n"
            "/status — laptop da system status\n"
            "/help — eh help message"
        )

    async def _cmd_status(self, update, context):
        if not self._is_allowed(update.effective_chat.id):
            return
        try:
            from app.windows.system_info import get_system_status
            status = get_system_status() or {}
            parts = []
            if status.get("cpu_percent") is not None:
                parts.append(f"CPU: {status['cpu_percent']:.0f}%")
            if status.get("ram_percent") is not None:
                parts.append(f"RAM: {status['ram_percent']:.0f}%")
            if status.get("disk_percent") is not None:
                parts.append(f"Disk: {status['disk_percent']:.0f}%")
            battery = status.get("battery")
            if battery:
                plug = "🔌" if battery.get("plugged_in") else "🔋"
                parts.append(f"Battery: {battery.get('percent', 0):.0f}% {plug}")
            body = "\n".join(parts) if parts else "System data nai mili."
            await update.message.reply_text(f"📊 System Status:\n{body}")
        except Exception as exc:
            await update.message.reply_text(f"Status check nai ho saki: {exc}")

    # --- message handlers ---

    async def _handle_text(self, update, context):
        """Process a plain text message — try command registry first, then AI brain."""
        if not self._is_allowed(update.effective_chat.id):
            await update.message.reply_text("Maaf karin, tuhade lyi eh bot allow nai aa.")
            return

        text = (update.message.text or "").strip()
        if not text:
            return

        # Try matching against COMMAND_REGISTRY first
        try:
            from app.ai.commands import COMMAND_REGISTRY, normalize

            normalized = normalize(text)
            for cmd in COMMAND_REGISTRY:
                m = cmd.match(text)
                if m is not None:
                    # Build a minimal context for non-OS commands
                    response = self._execute_safe_command(cmd, m)
                    if response:
                        await update.message.reply_text(response)
                        return
        except Exception as exc:
            logger.debug("Command matching failed: %s", exc)

        # Fall through to AI brain
        try:
            response = await self._get_ai_response(text)
            await update.message.reply_text(response)
        except Exception as exc:
            logger.warning("Telegram AI response failed: %s", exc)
            await update.message.reply_text(
                "Maaf karin, hun jawab nai de saki. Fer try karo."
            )

    async def _handle_photo(self, update, context):
        """Process a photo message — Gemini vision."""
        if not self._is_allowed(update.effective_chat.id):
            return

        caption = (update.message.caption or "").strip()
        question = caption if caption else "Eh tasveer vich ki dikh reha? Chhota te sidha jawab de."

        try:
            # Get the largest available photo
            photo = update.message.photo[-1]
            file = await context.bot.get_file(photo.file_id)
            photo_bytes = await file.download_as_bytearray()

            from app.vision.gemini_vision import describe_image
            answer = describe_image(bytes(photo_bytes), question)
            await update.message.reply_text(answer)
        except Exception as exc:
            logger.warning("Telegram photo handler failed: %s", exc)
            await update.message.reply_text(
                "Photo vekh nai saki Sir. Fer try karo."
            )

    def _execute_safe_command(self, cmd, match) -> str | None:
        """Execute SAFE/informational commands only (no OS launches from Telegram)."""
        from app.security.permissions import PermissionLevel

        # Only run SAFE commands that don't need OS interaction
        SAFE_TELEGRAM_COMMANDS = {
            "tell_time", "system_status", "battery_status", "resource_status",
            "volume_status", "brightness_status", "memory_list", "memory_recall",
            "focus_status", "app_running_status",
        }

        if cmd.name not in SAFE_TELEGRAM_COMMANDS:
            return None

        # Run through the orchestrator's single execution point (same
        # logging / error handling as voice); never call the handler directly.
        try:
            from app.ai.orchestrator import _run_matched_command, default_context
            result = _run_matched_command(cmd, match, default_context(), "telegram:" + cmd.name)
        except Exception as exc:
            return f"Command fail ho gyi: {exc}"
        if result.ok:
            return result.response
        return f"Command fail ho gyi: {result.error}"

    async def _get_ai_response(self, text: str) -> str:
        """Get an AI-generated response from Cyber's brain."""
        try:
            # Same AI brain as voice. (Was `get_ai_provider`, which does not
            # exist -> every non-command Telegram message failed.)
            from app.ai.conversation import get_conversation_ai_provider

            provider = get_conversation_ai_provider()
            result = await asyncio.to_thread(provider.reply, text, [])
            if result.ok and result.message:
                return result.message
            logger.warning("AI provider gave no Telegram reply: %s", result.status)
            return "Maaf karin, jawab nai bana saki."
        except Exception as exc:
            logger.warning("AI provider failed for Telegram: %s", exc)
            return "Maaf karin, mera AI brain hun kaam nai kar reha. Fer try karo."


# ---------------------------------------------------------------------------
# Singleton
# ---------------------------------------------------------------------------

_bot_instance: CyberTelegramBot | None = None


def get_telegram_bot() -> CyberTelegramBot:
    global _bot_instance
    if _bot_instance is None:
        _bot_instance = CyberTelegramBot()
    return _bot_instance


# ---------------------------------------------------------------------------
# Standalone entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys

    if not is_configured():
        print("TELEGRAM_BOT_TOKEN not set in .env — cannot start.")
        sys.exit(1)

    bot = get_telegram_bot()
    result = bot.start()
    print(result)
    print("Press Ctrl+C to stop.")
    try:
        while bot.running:
            import time
            time.sleep(1)
    except KeyboardInterrupt:
        bot.stop()
        print("Bot stopped.")
