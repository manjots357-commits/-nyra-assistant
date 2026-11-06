"""
Voice fix round 3 (2026-09-25), from the real log of that day:

- "NYRA Cyber Singh search karo" / "NYRA YouTube te Cyber Singh search karo"
  were heard perfectly by Gemini STT but searched Google for "karo".
  -> Punjabi word order ("<X> search karo") and YouTube search are handled.
- Pure silence made NYRA say "Maaf karin, samajh nai aayi".
  -> First silence: NYRA says nothing and listens again; second silence
     still ends the session (unchanged 2-strike rule).
"""
from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest

from app.ai.orchestrator import execute_command, find_command
from app.ai.commands import _clean_spoken_query
from app.ai.conversation import AMBIGUOUS_REPLY, SILENCE_AUTO_EXIT_REPLY, ConversationSession
from app.voice import wake_service as ws
from app.voice.errors import NoSpeechDetectedError


class Ctx:
    """Minimal fake CommandContext: records URLs / searches, launches nothing."""

    def __init__(self):
        self.opened_urls = []
        self.searches = []
        self.opened_apps = []

    def open_url(self, url):
        self.opened_urls.append(url)

    def browser_search(self, q):
        self.searches.append(q)

    def open_application(self, name):
        self.opened_apps.append(name)

    def __getattr__(self, name):  # any other capability: harmless no-op
        return lambda *a, **k: None


# ------------------------------------------------------------ routing

@pytest.mark.parametrize("phrase,query", [
    ("NYRA YouTube te Cyber Singh search karo", "cyber singh"),
    ("youtube te punjabi gaane search kar do", "punjabi gaane"),
    ("Cyber Singh YouTube te labh", "cyber singh"),
    ("search arijit singh on youtube", "arijit singh"),
    ("youtube search sidhu moosewala", "sidhu moosewala"),
])
def test_youtube_search_phrases_open_youtube_results(phrase, query):
    cmd, _ = find_command(phrase)
    assert cmd is not None and cmd.name == "youtube_search"
    ctx = Ctx()
    res = execute_command(phrase, context=ctx)
    assert res.ok, res
    assert len(ctx.opened_urls) == 1
    url = urlparse(ctx.opened_urls[0])
    assert (url.scheme, url.netloc, url.path) == ("https", "www.youtube.com", "/results")
    assert parse_qs(url.query)["search_query"] == [query]
    assert ctx.searches == []  # not the hidden Google browser


def test_youtube_search_query_is_url_encoded_not_executed():
    ctx = Ctx()
    execute_command("youtube te a&b; rm -rf search karo", context=ctx)
    url = ctx.opened_urls[0]
    assert url.startswith("https://www.youtube.com/results?search_query=")
    assert " " not in url and ";" not in url and "&b" not in url


@pytest.mark.parametrize("phrase,query", [
    ("NYRA Cyber Singh search karo", "cyber singh"),
    ("weather google karo", "weather"),
    ("punjab news search kar do", "punjab news"),
    ("search for cats", "cats"),                 # old English form still works
    ("search python tutorials", "python tutorials"),
])
def test_web_search_takes_the_real_query_not_karo(phrase, query):
    cmd, _ = find_command(phrase)
    assert cmd is not None and cmd.name == "browser_search"
    ctx = Ctx()
    res = execute_command(phrase, context=ctx)
    assert res.ok, res
    assert ctx.searches == [query]


def test_open_youtube_and_labh_knowledge_search_are_unchanged():
    assert find_command("NYRA YouTube open karo")[0].name == "open_youtube"
    assert find_command("Episode 9 di script labh")[0].name == "browser_search"
    assert find_command("arijit singh chalaa")[0].name == "spotify_search_play"


@pytest.mark.parametrize("raw,clean", [
    ("nyra cyber singh", "cyber singh"),
    ("hey nyra punjabi songs", "punjabi songs"),
    ("naira  weather ji", "weather"),
    ("", ""),
])
def test_clean_spoken_query(raw, clean):
    assert _clean_spoken_query(raw) == clean


# ------------------------------------------------------------ silence

class FakeTTS:
    def __init__(self):
        self.spoken = []

    def speak(self, text):
        self.spoken.append(text)


def _silent_record(*a, **k):
    raise NoSpeechDetectedError("no speech")


def _turn(session, tts):
    return ws.run_conversation_turn(
        record_fn=_silent_record, tts_provider=tts, command_context=Ctx(), session=session,
    )


def test_first_silence_says_nothing_and_keeps_listening():
    session = ConversationSession()
    session.start()
    tts = FakeTTS()
    assert _turn(session, tts) is True
    assert session.is_active()
    assert tts.spoken == []                 # no "Maaf karin, samajh nai aayi"
    assert AMBIGUOUS_REPLY not in tts.spoken


def test_second_silence_still_ends_the_session():
    session = ConversationSession()
    session.start()
    tts = FakeTTS()
    _turn(session, tts)
    assert _turn(session, tts) is False
    assert not session.is_active()
    assert tts.spoken == [SILENCE_AUTO_EXIT_REPLY]


def test_unclear_speech_still_asks_to_repeat():
    """Only PURE silence is quiet; real but unclear speech still gets the
    'please repeat' reply (existing behaviour)."""
    class STT:
        def transcribe(self, audio, initial_prompt=None):
            return "um"

    session = ConversationSession()
    session.start()
    tts = FakeTTS()
    ws.run_conversation_turn(
        record_fn=lambda *a, **k: b"x", stt_provider=STT(), tts_provider=tts,
        command_context=Ctx(), session=session,
    )
    assert tts.spoken == [AMBIGUOUS_REPLY]


@pytest.mark.parametrize("raw,clean", [
    ("cyber singh episode", "cyber singh episode"),   # brand name kept
    ("cyber punjabi news", "punjabi news"),           # wake word dropped
    ("nyra cyber cyber singh", "cyber singh"),
])
def test_cyber_is_only_stripped_as_a_wake_word(raw, clean):
    assert _clean_spoken_query(raw) == clean


# ------------------------------------------------------------ HUD orb

def test_status_reports_not_understood_only_for_the_ambiguous_reply():
    from app.dashboard.server import _was_not_understood

    assert _was_not_understood({"last_response": AMBIGUOUS_REPLY}) is True
    assert _was_not_understood({"last_response": "Opening YouTube."}) is False
    assert _was_not_understood({}) is False


def test_orb_colour_follows_real_backend_state_only():
    from pathlib import Path

    html = (Path(__file__).resolve().parents[1] / "app" / "dashboard" / "static" / "nyra.html").read_text(encoding="utf-8")
    script = html.split("<script>")[1].split("</script>")[0]
    assert 'id="nyraOrb"' in html
    assert "renderOrb(state, data.not_understood === true)" in script
    for mood, colour in (("listen", "#2ee88f"), ("speak", "#2f7dff"), ("error", "#ff3b5c")):
        assert f'.orb[data-mood="{mood}"]{{--c:{colour};}}' in html
    assert 'if (state === "LISTENING") return "listen";' in script
    assert 'if (state === "SPEAKING") return "speak";' in script
    assert "Math.random" not in script and "setTimeout(renderOrb" not in script
    assert "body.hidden-tab .orb .spin" in html  # paused when the tab is hidden
