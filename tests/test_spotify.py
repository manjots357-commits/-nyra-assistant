"""
Tests for NYRA Phase 8: Spotify Control.

Tests the Spotify auth module, player module, voice command handlers,
and command regex patterns. Uses mocked API responses (no real Spotify calls).
"""
from __future__ import annotations

import json
import re
import time
import unittest
from unittest.mock import patch, MagicMock, PropertyMock


# ---------------------------------------------------------------------------
# Spotify Auth tests
# ---------------------------------------------------------------------------

class TestSpotifyAuth(unittest.TestCase):
    """Test app.spotify.auth functions."""

    @patch("app.spotify.auth.settings")
    def test_is_configured_true(self, mock_settings):
        mock_settings.spotify_client_id = "test-id"
        mock_settings.spotify_client_secret = "test-secret"
        from app.spotify.auth import is_configured
        self.assertTrue(is_configured())

    @patch("app.spotify.auth.settings")
    def test_is_configured_false_missing_id(self, mock_settings):
        mock_settings.spotify_client_id = ""
        mock_settings.spotify_client_secret = "test-secret"
        from app.spotify.auth import is_configured
        self.assertFalse(is_configured())

    @patch("app.spotify.auth.settings")
    def test_is_configured_false_missing_secret(self, mock_settings):
        mock_settings.spotify_client_id = "test-id"
        mock_settings.spotify_client_secret = ""
        from app.spotify.auth import is_configured
        self.assertFalse(is_configured())

    @patch("app.spotify.auth.TOKEN_FILE")
    def test_has_token_true(self, mock_file):
        mock_file.exists.return_value = True
        from app.spotify.auth import has_token
        self.assertTrue(has_token())

    @patch("app.spotify.auth.TOKEN_FILE")
    def test_has_token_false(self, mock_file):
        mock_file.exists.return_value = False
        from app.spotify.auth import has_token
        self.assertFalse(has_token())

    def test_is_expired_true(self):
        from app.spotify.auth import _is_expired
        token_data = {"expires_at": time.time() - 100}
        self.assertTrue(_is_expired(token_data))

    def test_is_expired_false(self):
        from app.spotify.auth import _is_expired
        token_data = {"expires_at": time.time() + 3600}
        self.assertFalse(_is_expired(token_data))

    def test_is_expired_within_buffer(self):
        """Token within 60-second buffer should count as expired."""
        from app.spotify.auth import _is_expired
        token_data = {"expires_at": time.time() + 30}
        self.assertTrue(_is_expired(token_data))

    @patch("app.spotify.auth.settings")
    def test_auth_header_format(self, mock_settings):
        mock_settings.spotify_client_id = "myid"
        mock_settings.spotify_client_secret = "mysecret"
        from app.spotify.auth import _auth_header
        import base64
        expected = base64.b64encode(b"myid:mysecret").decode()
        self.assertEqual(_auth_header(), expected)

    @patch("app.spotify.auth.is_configured", return_value=False)
    def test_get_valid_token_not_configured(self, _):
        from app.spotify.auth import get_valid_token, SpotifyAuthError
        with self.assertRaises(SpotifyAuthError) as ctx:
            get_valid_token()
        self.assertIn("credentials set nai", str(ctx.exception))

    @patch("app.spotify.auth._load_token", return_value=None)
    @patch("app.spotify.auth.is_configured", return_value=True)
    def test_get_valid_token_no_token(self, *_):
        from app.spotify.auth import get_valid_token, SpotifyAuthError
        with self.assertRaises(SpotifyAuthError) as ctx:
            get_valid_token()
        self.assertIn("authorize nai hoya", str(ctx.exception))

    @patch("app.spotify.auth._load_token")
    @patch("app.spotify.auth.is_configured", return_value=True)
    def test_get_valid_token_fresh(self, _, mock_load):
        mock_load.return_value = {
            "access_token": "fresh-token",
            "expires_at": time.time() + 3600,
        }
        from app.spotify.auth import get_valid_token
        self.assertEqual(get_valid_token(), "fresh-token")

    @patch("app.spotify.auth.settings")
    def test_get_consent_url(self, mock_settings):
        mock_settings.spotify_client_id = "test-client-id"
        from app.spotify.auth import get_consent_url
        url = get_consent_url()
        self.assertIn("accounts.spotify.com/authorize", url)
        self.assertIn("test-client-id", url)
        self.assertIn("user-read-playback-state", url)

    @patch("app.spotify.auth.settings")
    def test_get_consent_url_missing_id(self, mock_settings):
        mock_settings.spotify_client_id = ""
        from app.spotify.auth import get_consent_url, SpotifyAuthError
        with self.assertRaises(SpotifyAuthError):
            get_consent_url()

    @patch("app.spotify.auth._save_token")
    @patch("urllib.request.urlopen")
    @patch("app.spotify.auth.settings")
    def test_exchange_code(self, mock_settings, mock_urlopen, mock_save):
        mock_settings.spotify_client_id = "cid"
        mock_settings.spotify_client_secret = "csec"
        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps({
            "access_token": "new-at",
            "refresh_token": "new-rt",
            "expires_in": 3600,
            "token_type": "Bearer",
        }).encode()
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)
        mock_urlopen.return_value = mock_resp

        from app.spotify.auth import exchange_code
        result = exchange_code("auth-code-123")
        self.assertEqual(result["access_token"], "new-at")
        self.assertEqual(result["refresh_token"], "new-rt")
        mock_save.assert_called_once()


# ---------------------------------------------------------------------------
# Spotify Player tests
# ---------------------------------------------------------------------------

class TestSpotifyPlayer(unittest.TestCase):
    """Test app.spotify.player functions with mocked HTTP."""

    def _mock_urlopen(self, response_data, status=200):
        mock_resp = MagicMock()
        if response_data is None:
            mock_resp.read.return_value = b""
        else:
            mock_resp.read.return_value = json.dumps(response_data).encode()
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)
        return mock_resp

    @patch("app.spotify.player.get_valid_token", return_value="fake-token")
    @patch("urllib.request.urlopen")
    def test_get_current_track_nothing_playing(self, mock_urlopen, _):
        mock_urlopen.return_value = self._mock_urlopen(None)
        from app.spotify.player import get_current_track
        result = get_current_track()
        self.assertIn("koi gaana nai chal reha", result)

    @patch("app.spotify.player.get_valid_token", return_value="fake-token")
    @patch("urllib.request.urlopen")
    def test_get_current_track_playing(self, mock_urlopen, _):
        track_data = {
            "is_playing": True,
            "progress_ms": 60000,
            "item": {
                "name": "Tere Bina",
                "artists": [{"name": "Guru Randhawa"}],
                "album": {"name": "Punjabi Hits"},
                "duration_ms": 240000,
            },
        }
        mock_urlopen.return_value = self._mock_urlopen(track_data)
        from app.spotify.player import get_current_track
        result = get_current_track()
        self.assertIn("Tere Bina", result)
        self.assertIn("Guru Randhawa", result)
        self.assertIn("Punjabi Hits", result)
        self.assertIn("Chal reha", result)

    @patch("app.spotify.player.get_valid_token", return_value="fake-token")
    @patch("urllib.request.urlopen")
    def test_get_current_track_paused(self, mock_urlopen, _):
        track_data = {
            "is_playing": False,
            "progress_ms": 30000,
            "item": {
                "name": "Brown Munde",
                "artists": [{"name": "AP Dhillon"}, {"name": "Gurinder Gill"}],
                "album": {"name": "Not by Chance"},
                "duration_ms": 200000,
            },
        }
        mock_urlopen.return_value = self._mock_urlopen(track_data)
        from app.spotify.player import get_current_track
        result = get_current_track()
        self.assertIn("Pause hoya", result)
        self.assertIn("AP Dhillon, Gurinder Gill", result)

    @patch("app.spotify.player.get_valid_token", return_value="fake-token")
    @patch("urllib.request.urlopen")
    def test_play_success(self, mock_urlopen, _):
        mock_urlopen.return_value = self._mock_urlopen(None)
        from app.spotify.player import play
        result = play()
        self.assertIn("chala ditta", result)

    @patch("app.spotify.player.get_valid_token", return_value="fake-token")
    @patch("urllib.request.urlopen")
    def test_pause_success(self, mock_urlopen, _):
        mock_urlopen.return_value = self._mock_urlopen(None)
        from app.spotify.player import pause
        result = pause()
        self.assertIn("pause kar ditta", result)

    @patch("app.spotify.player.get_valid_token", return_value="fake-token")
    @patch("urllib.request.urlopen")
    def test_next_track(self, mock_urlopen, _):
        mock_urlopen.return_value = self._mock_urlopen(None)
        from app.spotify.player import next_track
        result = next_track()
        self.assertIn("Agla gaana", result)

    @patch("app.spotify.player.get_valid_token", return_value="fake-token")
    @patch("urllib.request.urlopen")
    def test_previous_track(self, mock_urlopen, _):
        mock_urlopen.return_value = self._mock_urlopen(None)
        from app.spotify.player import previous_track
        result = previous_track()
        self.assertIn("Pichla gaana", result)

    @patch("app.spotify.player.get_valid_token", return_value="fake-token")
    @patch("urllib.request.urlopen")
    def test_set_volume(self, mock_urlopen, _):
        mock_urlopen.return_value = self._mock_urlopen(None)
        from app.spotify.player import set_volume
        result = set_volume(70)
        self.assertIn("70%", result)

    @patch("app.spotify.player.get_valid_token", return_value="fake-token")
    @patch("urllib.request.urlopen")
    def test_set_volume_clamped(self, mock_urlopen, _):
        mock_urlopen.return_value = self._mock_urlopen(None)
        from app.spotify.player import set_volume
        result = set_volume(150)
        self.assertIn("100%", result)

    @patch("app.spotify.player.get_valid_token", return_value="fake-token")
    @patch("urllib.request.urlopen")
    def test_search_and_play_found(self, mock_urlopen, _):
        search_result = {
            "tracks": {
                "items": [
                    {
                        "name": "Shape of You",
                        "uri": "spotify:track:abc123",
                        "artists": [{"name": "Ed Sheeran"}],
                    }
                ]
            }
        }
        # First call: search, second call: play
        mock_urlopen.side_effect = [
            self._mock_urlopen(search_result),
            self._mock_urlopen(None),
        ]
        from app.spotify.player import search_and_play
        result = search_and_play("Shape of You")
        self.assertIn("Shape of You", result)
        self.assertIn("Ed Sheeran", result)

    @patch("app.spotify.player.get_valid_token", return_value="fake-token")
    @patch("urllib.request.urlopen")
    def test_search_and_play_not_found(self, mock_urlopen, _):
        mock_urlopen.return_value = self._mock_urlopen({"tracks": {"items": []}})
        from app.spotify.player import search_and_play
        result = search_and_play("nonexistent gibberish track")
        self.assertIn("nai labheya", result)

    @patch("app.spotify.player.get_valid_token", return_value="fake-token")
    @patch("urllib.request.urlopen")
    def test_get_recently_played(self, mock_urlopen, _):
        recent = {
            "items": [
                {
                    "track": {
                        "name": "Excuses",
                        "artists": [{"name": "AP Dhillon"}],
                    }
                },
                {
                    "track": {
                        "name": "Lover",
                        "artists": [{"name": "Diljit Dosanjh"}],
                    }
                },
            ]
        }
        mock_urlopen.return_value = self._mock_urlopen(recent)
        from app.spotify.player import get_recently_played
        result = get_recently_played(limit=2)
        self.assertIn("Excuses", result)
        self.assertIn("Diljit Dosanjh", result)
        self.assertIn("2 suneyan", result)

    @patch("app.spotify.player.get_valid_token", return_value="fake-token")
    @patch("urllib.request.urlopen")
    def test_get_recently_played_empty(self, mock_urlopen, _):
        mock_urlopen.return_value = self._mock_urlopen({"items": []})
        from app.spotify.player import get_recently_played
        result = get_recently_played()
        self.assertIn("Koi recently played", result)

    @patch("app.spotify.player.get_valid_token", return_value="fake-token")
    @patch("urllib.request.urlopen")
    def test_get_current_track_raw_none(self, mock_urlopen, _):
        mock_urlopen.return_value = self._mock_urlopen(None)
        from app.spotify.player import get_current_track_raw
        self.assertIsNone(get_current_track_raw())

    @patch("app.spotify.player.get_valid_token", return_value="fake-token")
    @patch("urllib.request.urlopen")
    def test_get_current_track_raw_data(self, mock_urlopen, _):
        track_data = {
            "is_playing": True,
            "progress_ms": 120000,
            "item": {
                "name": "Softly",
                "artists": [{"name": "Karan Aujla"}],
                "album": {
                    "name": "Making Memories",
                    "images": [{"url": "https://img.spotify.com/abc"}],
                },
                "duration_ms": 210000,
                "uri": "spotify:track:xyz",
            },
        }
        mock_urlopen.return_value = self._mock_urlopen(track_data)
        from app.spotify.player import get_current_track_raw
        result = get_current_track_raw()
        self.assertIsNotNone(result)
        self.assertEqual(result["name"], "Softly")
        self.assertEqual(result["artists"], "Karan Aujla")
        self.assertTrue(result["is_playing"])

    def test_format_artists(self):
        from app.spotify.player import _format_artists
        artists = [{"name": "A"}, {"name": "B"}, {"name": "C"}]
        self.assertEqual(_format_artists(artists), "A, B, C")

    def test_format_artists_empty(self):
        from app.spotify.player import _format_artists
        self.assertEqual(_format_artists([]), "")


# ---------------------------------------------------------------------------
# Spotify command pattern tests
# ---------------------------------------------------------------------------

class TestSpotifyCommandPatterns(unittest.TestCase):
    """Test that Spotify voice command regex patterns match expected inputs."""

    def _match(self, pattern_str: str, text: str):
        pat = re.compile(pattern_str, re.IGNORECASE)
        return pat.search(text.lower().strip())

    def test_spotify_current_patterns(self):
        pattern = (
            r"\b(?:spotify|gaana|song|track)\s+(?:ki\s+chal|kihda|konsa|kera)\b"
            r"|\b(?:ki|kera|konsa)\s+(?:gaana|song|track)\s+chal\s+reha\b"
            r"|\b(?:what|which)\s+(?:song|track)\s+(?:is\s+)?playing\b"
            r"|\bcurrently?\s+playing\b"
            r"|\bnow\s+playing\b"
            r"|\bspotify\s+(?:status|info)\b"
        )
        self.assertIsNotNone(self._match(pattern, "ki gaana chal reha"))
        self.assertIsNotNone(self._match(pattern, "spotify ki chal"))
        self.assertIsNotNone(self._match(pattern, "what song is playing"))
        self.assertIsNotNone(self._match(pattern, "now playing"))
        self.assertIsNotNone(self._match(pattern, "currently playing"))
        self.assertIsNotNone(self._match(pattern, "spotify status"))
        self.assertIsNone(self._match(pattern, "hello nyra"))

    def test_spotify_play_patterns(self):
        pattern = (
            r"\b(?:spotify|gaana|music)\s+(?:chalaa|play|resume|start)\s*(?:kar|karo)?\b"
            r"|\b(?:play|resume)\s+(?:spotify|music|gaana)\b"
            r"|\bmusic\s+(?:chalaa|on\s+kar|shuru)\b"
        )
        self.assertIsNotNone(self._match(pattern, "spotify play"))
        self.assertIsNotNone(self._match(pattern, "gaana chalaa"))
        self.assertIsNotNone(self._match(pattern, "resume music"))
        self.assertIsNotNone(self._match(pattern, "music chalaa"))
        self.assertIsNone(self._match(pattern, "pause spotify"))

    def test_spotify_pause_patterns(self):
        pattern = (
            r"\b(?:spotify|gaana|music)\s+(?:pause|rok|band|stop|ruk)\s*(?:kar|karo)?\b"
            r"|\b(?:pause|stop)\s+(?:spotify|music|gaana)\b"
            r"|\bmusic\s+(?:band|off)\s*(?:kar|karo)?\b"
        )
        self.assertIsNotNone(self._match(pattern, "spotify pause"))
        self.assertIsNotNone(self._match(pattern, "gaana rok"))
        self.assertIsNotNone(self._match(pattern, "stop music"))
        self.assertIsNotNone(self._match(pattern, "music band kar"))

    def test_spotify_next_patterns(self):
        pattern = (
            r"\b(?:spotify\s+)?(?:next|agla|skip)\s+(?:track|gaana|song)?\b"
            r"|\b(?:agla|next)\s+(?:gaana|track|song)\b"
            r"|\bskip\s+(?:this\s+)?(?:song|track|gaana)?\b"
            r"|\bgaana\s+skip\s*(?:kar|karo)?\b"
        )
        self.assertIsNotNone(self._match(pattern, "next gaana"))
        self.assertIsNotNone(self._match(pattern, "agla track"))
        self.assertIsNotNone(self._match(pattern, "skip song"))
        self.assertIsNotNone(self._match(pattern, "gaana skip kar"))

    def test_spotify_previous_patterns(self):
        pattern = (
            r"\b(?:spotify\s+)?(?:previous|pichla|back)\s+(?:track|gaana|song)?\b"
            r"|\b(?:pichla|previous)\s+(?:gaana|track|song)\b"
            r"|\bgo\s+back\s+(?:a\s+)?(?:track|song)\b"
        )
        self.assertIsNotNone(self._match(pattern, "pichla gaana"))
        self.assertIsNotNone(self._match(pattern, "previous track"))
        self.assertIsNotNone(self._match(pattern, "go back a track"))

    def test_spotify_volume_patterns(self):
        pattern = (
            r"\bspotify\s+volume\s+(?P<vol>\d+)\b"
            r"|\bspotify\s+volume\s+(?:set\s+)?(?:to\s+)?(?P<vol2>\d+)\s*%?\b"
        )
        m = self._match(pattern, "spotify volume 70")
        self.assertIsNotNone(m)
        m = self._match(pattern, "spotify volume set to 80%")
        self.assertIsNotNone(m)
        # Plain "volume N" is the SYSTEM volume (volume_set), not Spotify.
        self.assertIsNone(self._match(pattern, "volume 50"))
        self.assertIsNone(self._match(pattern, "volume 50 kar de"))

    def test_spotify_search_play_patterns(self):
        pattern = (
            r"^(?!.*\byoutube\b)(?:spotify\s+te\s+)?(?P<query>.+?)\s+(?:chalaa|laa|play)\s*(?:kar|karo|do)?\s*$"
            r"|^(?!.*\byoutube\b).*?\bplay\s+(?P<query2>.+?)\s+(?:on\s+)?spotify\b"
            r"|^(?!.*\byoutube\b).*?\bspotify\s+(?:te\s+)?play\s+(?P<query3>.+)$"
        )
        m = self._match(pattern, "arijit singh chalaa")
        self.assertIsNotNone(m)
        m = self._match(pattern, "play shape of you on spotify")
        self.assertIsNotNone(m)
        m = self._match(pattern, "spotify play brown munde")
        self.assertIsNotNone(m)
        # Any phrase mentioning YouTube belongs to open_youtube, not Spotify.
        self.assertIsNone(self._match(pattern, "youtube te gaana laa"))

    def test_spotify_recent_patterns(self):
        pattern = (
            r"\b(?:spotify\s+)?(?:recently?\s+played|pichle\s+gaane|history)\b"
            r"|\b(?:last|pichle)\s+(?:played\s+)?(?:songs?|tracks?|gaane)\b"
        )
        self.assertIsNotNone(self._match(pattern, "recently played"))
        self.assertIsNotNone(self._match(pattern, "pichle gaane"))
        self.assertIsNotNone(self._match(pattern, "last played songs"))


if __name__ == "__main__":
    unittest.main()
