"""
Spotify playback control for Cyber.

Uses Spotify Web API via direct REST calls.
Requires the user to have authorized with playback scopes.

Features:
  - Play / Pause / Resume
  - Next / Previous track
  - Current track info
  - Volume control
  - Search and play a song/artist
  - Recently played tracks

All user-facing strings are in Punjabi (Majha dialect).
"""
from __future__ import annotations

import json
import urllib.request
import urllib.parse
from typing import Optional

from app.core.logging_setup import get_logger
from app.spotify.auth import get_valid_token, SpotifyAuthError

logger = get_logger("spotify.player")

SPOTIFY_API = "https://api.spotify.com/v1"


class SpotifyPlayerError(Exception):
    """Raised when a Spotify player API call fails."""
    pass


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _spotify_request(
    endpoint: str,
    method: str = "GET",
    body: Optional[dict] = None,
    params: Optional[dict] = None,
) -> Optional[dict]:
    """
    Make an authenticated request to the Spotify Web API.
    Returns parsed JSON or None for 204 No Content.
    """
    token = get_valid_token()
    url = f"{SPOTIFY_API}{endpoint}"

    if params:
        url += "?" + urllib.parse.urlencode(params)

    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            if not raw:
                return None
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        error_body = exc.read().decode("utf-8", errors="replace")
        if exc.code == 204:
            return None
        logger.error("Spotify API %s %s → %s: %s", method, endpoint, exc.code, error_body)
        raise SpotifyPlayerError(f"Spotify API error ({exc.code}): {error_body}") from exc
    except Exception as exc:
        raise SpotifyPlayerError(f"Spotify request fail: {exc}") from exc


def _format_artists(artists: list) -> str:
    """Format artist names from Spotify API response."""
    return ", ".join(a.get("name", "Unknown") for a in artists)


# ---------------------------------------------------------------------------
# Public API — playback controls
# ---------------------------------------------------------------------------

def get_current_track() -> str:
    """
    Get info about the currently playing track.
    Returns a Punjabi-formatted string.
    """
    result = _spotify_request("/me/player/currently-playing")

    if not result or not result.get("item"):
        return "Eh wele koi gaana nai chal reha Spotify te."

    item = result["item"]
    track_name = item.get("name", "Unknown")
    artists = _format_artists(item.get("artists", []))
    album = item.get("album", {}).get("name", "")
    is_playing = result.get("is_playing", False)
    progress_ms = result.get("progress_ms", 0)
    duration_ms = item.get("duration_ms", 0)

    status = "Chal reha" if is_playing else "Pause hoya"
    progress = f"{progress_ms // 60000}:{(progress_ms % 60000) // 1000:02d}"
    duration = f"{duration_ms // 60000}:{(duration_ms % 60000) // 1000:02d}"

    lines = [
        f"{status}: {track_name}",
        f"Artist: {artists}",
    ]
    if album:
        lines.append(f"Album: {album}")
    lines.append(f"Time: {progress} / {duration}")

    return "\n".join(lines)


def play() -> str:
    """Resume playback."""
    try:
        _spotify_request("/me/player/play", method="PUT")
        return "Gaana chala ditta!"
    except SpotifyPlayerError as exc:
        if "NO_ACTIVE_DEVICE" in str(exc) or "404" in str(exc):
            return "Koi Spotify device active nai ae. Pehlan Spotify kholo kise device te."
        raise


def pause() -> str:
    """Pause playback."""
    try:
        _spotify_request("/me/player/pause", method="PUT")
        return "Gaana pause kar ditta."
    except SpotifyPlayerError as exc:
        if "NO_ACTIVE_DEVICE" in str(exc) or "404" in str(exc):
            return "Koi Spotify device active nai ae."
        raise


def next_track() -> str:
    """Skip to next track."""
    _spotify_request("/me/player/next", method="POST")
    return "Agla gaana laa ditta."


def previous_track() -> str:
    """Go to previous track."""
    _spotify_request("/me/player/previous", method="POST")
    return "Pichla gaana laa ditta."


def set_volume(volume_percent: int) -> str:
    """
    Set volume (0-100).
    Returns Punjabi confirmation.
    """
    volume_percent = max(0, min(100, volume_percent))
    _spotify_request(
        "/me/player/volume",
        method="PUT",
        params={"volume_percent": str(volume_percent)},
    )
    return f"Spotify di volume {volume_percent}% kar ditti."


def search_and_play(query: str) -> str:
    """
    Search Spotify and play the first matching track.
    Returns Punjabi confirmation.
    """
    # Search
    result = _spotify_request(
        "/search",
        params={"q": query, "type": "track", "limit": "1"},
    )

    tracks = result.get("tracks", {}).get("items", [])
    if not tracks:
        return f"'{query}' nai labheya Spotify te."

    track = tracks[0]
    track_uri = track.get("uri", "")
    track_name = track.get("name", "Unknown")
    artists = _format_artists(track.get("artists", []))

    if not track_uri:
        return "Track labheya par URI nai mileya."

    # Play it
    try:
        _spotify_request(
            "/me/player/play",
            method="PUT",
            body={"uris": [track_uri]},
        )
        return f"Laa ditta: {track_name} — {artists}"
    except SpotifyPlayerError as exc:
        if "NO_ACTIVE_DEVICE" in str(exc) or "404" in str(exc):
            return (
                f"Gaana labheya: {track_name} — {artists}\n"
                f"Par koi Spotify device active nai ae. Pehlan Spotify kholo."
            )
        raise


def get_recently_played(limit: int = 5) -> str:
    """
    Get recently played tracks.
    Returns Punjabi-formatted string.
    """
    result = _spotify_request(
        "/me/player/recently-played",
        params={"limit": str(limit)},
    )

    items = result.get("items", [])
    if not items:
        return "Koi recently played tracks nai ae."

    lines = [f"Pichle {len(items)} suneyan gaane:"]
    for item in items:
        track = item.get("track", {})
        name = track.get("name", "Unknown")
        artists = _format_artists(track.get("artists", []))
        lines.append(f"  - {name} — {artists}")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Raw data for dashboard
# ---------------------------------------------------------------------------

def get_current_track_raw() -> Optional[dict]:
    """Get current track as a raw dict for dashboard use."""
    result = _spotify_request("/me/player/currently-playing")
    if not result or not result.get("item"):
        return None

    item = result["item"]
    return {
        "name": item.get("name", ""),
        "artists": _format_artists(item.get("artists", [])),
        "album": item.get("album", {}).get("name", ""),
        "album_art": (item.get("album", {}).get("images", [{}]) or [{}])[0].get("url", ""),
        "is_playing": result.get("is_playing", False),
        "progress_ms": result.get("progress_ms", 0),
        "duration_ms": item.get("duration_ms", 0),
        "track_uri": item.get("uri", ""),
    }


def get_playback_state_raw() -> Optional[dict]:
    """Get full playback state for dashboard."""
    result = _spotify_request("/me/player")
    if not result:
        return None

    device = result.get("device", {})
    item = result.get("item", {})

    return {
        "is_playing": result.get("is_playing", False),
        "device": {
            "name": device.get("name", ""),
            "type": device.get("type", ""),
            "volume": device.get("volume_percent", 0),
        },
        "track": {
            "name": item.get("name", ""),
            "artists": _format_artists(item.get("artists", [])),
            "album": item.get("album", {}).get("name", ""),
            "album_art": (item.get("album", {}).get("images", [{}]) or [{}])[0].get("url", ""),
        },
        "progress_ms": result.get("progress_ms", 0),
        "duration_ms": item.get("duration_ms", 0),
        "shuffle": result.get("shuffle_state", False),
        "repeat": result.get("repeat_state", "off"),
    }
