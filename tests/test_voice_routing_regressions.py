"""
Regression tests for two voice-command routing bugs:

1. "volume 50 kar de" routed to spotify_volume. Plain "volume N" phrases
   (no "spotify") must set the SYSTEM volume via volume_set.
2. "youtube te gaana laa" routed to spotify_search_play with query
   "youtube te gaana". Any phrase mentioning YouTube must route to the
   YouTube command (open_youtube), never to Spotify.

No real volume change, Spotify call or browser launch happens here:
every side-effecting path is monkeypatched.
"""
from __future__ import annotations

import pytest

from app.ai.commands import COMMAND_REGISTRY
from app.ai.orchestrator import default_context, execute_command, find_command
from app.security.permissions import PermissionLevel


# ---------------------------------------------------------------------
# Bug 1: plain "volume N" -> system volume_set
# ---------------------------------------------------------------------

@pytest.mark.parametrize("phrase", [
    "volume 50 kar de",
    "volume 50",
    "volume 50 karo",
    "set volume to 50",
    "volume 50 percent",
])
def test_plain_volume_phrase_routes_to_system_volume_set(phrase):
    command, match = find_command(phrase)
    assert command is not None and command.name == "volume_set"
    groups = match.groupdict()
    assert "50" in (groups.get("percent"), groups.get("percent2"), groups.get("percent3"))


@pytest.mark.parametrize("phrase", [
    "spotify volume 70",
    "spotify volume set to 70",
])
def test_explicit_spotify_volume_still_routes_to_spotify_volume(phrase):
    command, _ = find_command(phrase)
    assert command is not None and command.name == "spotify_volume"


def test_volume_50_kar_de_executes_system_volume_not_spotify(monkeypatch):
    import app.system.hardware as hw
    import app.spotify.player as player

    calls = []
    monkeypatch.setattr(hw, "set_volume", lambda p: calls.append(p) or p)

    def _spotify_must_not_run(*_a, **_k):
        raise AssertionError("Spotify volume must not be touched")

    monkeypatch.setattr(player, "set_volume", _spotify_must_not_run)

    result = execute_command("volume 50 kar de")
    assert result.ok is True
    assert result.command_name == "volume_set"
    assert calls == [50]
    assert "Volume set to 50 percent" in result.response


# ---------------------------------------------------------------------
# Bug 2: anything mentioning YouTube -> open_youtube, never Spotify
# ---------------------------------------------------------------------

@pytest.mark.parametrize("phrase", [
    "youtube te gaana laa",
    "YouTube te gaana laa",
    "youtube te arijit singh chalaa",
    "youtube pe song play karo",
    "play despacito on youtube",
    "youtube kholo",
    "open youtube",
])
def test_youtube_play_phrases_route_to_open_youtube(phrase):
    command, _ = find_command(phrase)
    assert command is not None and command.name == "open_youtube"


@pytest.mark.parametrize("phrase", [
    "youtube te gaana laa",
    "play despacito on youtube spotify",
    "spotify te play youtube rewind",
])
def test_spotify_search_play_never_matches_youtube_phrases(phrase):
    registry = {c.name: c for c in COMMAND_REGISTRY}
    assert registry["spotify_search_play"].match(phrase) is None


@pytest.mark.parametrize("phrase, expected_query", [
    ("arijit singh chalaa", "arijit singh"),
    ("spotify te arijit singh chalaa", "arijit singh"),
    ("play shape of you on spotify", "shape of you"),
    ("spotify te play brown munde", "brown munde"),
])
def test_spotify_search_play_unchanged_for_non_youtube_phrases(phrase, expected_query):
    command, match = find_command(phrase)
    assert command is not None and command.name == "spotify_search_play"
    groups = match.groupdict()
    query = groups.get("query") or groups.get("query2") or groups.get("query3")
    assert query == expected_query


def test_youtube_te_gaana_laa_executes_youtube_not_spotify(monkeypatch):
    import app.spotify.player as player

    def _spotify_must_not_run(*_a, **_k):
        raise AssertionError("Spotify search must not be touched")

    monkeypatch.setattr(player, "search_and_play", _spotify_must_not_run)
    ctx = default_context()
    monkeypatch.setattr(ctx, "youtube_open_verified", lambda: {"outcome": "launched_verified"})

    result = execute_command("youtube te gaana laa", context=ctx)
    assert result.ok is True
    assert result.command_name == "open_youtube"
    assert result.response == "Opening YouTube."


def test_other_youtube_commands_keep_their_routes():
    assert find_command("go to youtube")[0].name == "browser_navigate"
    assert find_command("prepare youtube upload for episode 1")[0].name == "youtube_prepare_upload"


def test_permission_levels_unchanged():
    registry = {c.name: c for c in COMMAND_REGISTRY}
    assert registry["volume_set"].permission == PermissionLevel.SAFE
    assert registry["spotify_volume"].permission == PermissionLevel.SAFE
    assert registry["spotify_search_play"].permission == PermissionLevel.SAFE
    assert registry["open_youtube"].permission == PermissionLevel.LOW_RISK
