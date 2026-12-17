"""
2026-09-26, from the cloud Claude Code audit of PR #1 (confirmed on the
laptop code before fixing):

- "youtube te gaana laa" went to spotify_search_play (it only needs
  "<X> laa"). Now YouTube "play" phrases open a YouTube search instead.
- Telegram chat imported `get_ai_provider`, which does not exist, so every
  non-command Telegram message got "mera AI brain kaam nai kar reha".
  It now uses the same brain as voice (get_conversation_ai_provider).
"""
from __future__ import annotations

import asyncio
from urllib.parse import parse_qs, urlparse

import pytest

from app.ai.orchestrator import execute_command, find_command
from app.core.providers import ProviderResult


class Ctx:
    def __init__(self):
        self.opened_urls = []

    def open_url(self, url):
        self.opened_urls.append(url)

    def __getattr__(self, name):
        return lambda *a, **k: None


@pytest.mark.parametrize("phrase,query", [
    ("youtube te gaana laa", "gaana"),
    ("Cyber youtube te punjabi gaane chalaa do", "punjabi gaane"),
    ("sidhu moosewala youtube te laa", "sidhu moosewala"),
    ("play shape of you on youtube", "shape of you"),
])
def test_youtube_play_phrases_open_youtube_not_spotify(phrase, query):
    assert find_command(phrase)[0].name == "youtube_search"
    ctx = Ctx()
    res = execute_command(phrase, context=ctx)
    assert res.ok
    url = urlparse(ctx.opened_urls[0])
    assert (url.netloc, url.path) == ("www.youtube.com", "/results")
    assert parse_qs(url.query)["search_query"] == [query]


@pytest.mark.parametrize("phrase", ["arijit singh chalaa", "play shape of you on spotify"])
def test_spotify_play_phrases_still_go_to_spotify(phrase):
    assert find_command(phrase)[0].name == "spotify_search_play"


def _bot():
    from app.telegram.bot import CyberTelegramBot

    return CyberTelegramBot()


def test_telegram_chat_uses_the_voice_brain(monkeypatch):
    seen = {}

    class Brain:
        def reply(self, message, history):
            seen["msg"] = message
            return ProviderResult(status="SUCCESS", message="Sat Sri Akal ji!")

    monkeypatch.setattr("app.ai.conversation.get_conversation_ai_provider", lambda: Brain())
    assert asyncio.run(_bot()._get_ai_response("ki haal aa")) == "Sat Sri Akal ji!"
    assert seen["msg"] == "ki haal aa"


def test_telegram_chat_without_ai_gives_polite_punjabi_reply(monkeypatch):
    class Brain:
        def reply(self, message, history):
            return ProviderResult(status="PROVIDER_NOT_CONFIGURED", message="x")

    monkeypatch.setattr("app.ai.conversation.get_conversation_ai_provider", lambda: Brain())
    assert asyncio.run(_bot()._get_ai_response("hi")) == "Maaf karin, jawab nai bana saki."
