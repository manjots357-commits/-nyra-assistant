"""
Spotify OAuth2 authentication for Cyber.

Uses the Authorization Code Flow for desktop apps.
The user authorizes once in a browser and Cyber stores the refresh token.

Setup:
  1. Go to https://developer.spotify.com/dashboard
  2. Create an app → get Client ID & Client Secret
  3. Set Redirect URI to http://127.0.0.1:8888/callback in the app settings
  4. Set in .env:
       SPOTIFY_CLIENT_ID=<your-client-id>
       SPOTIFY_CLIENT_SECRET=<your-client-secret>
  5. Run: python -m app.spotify.auth
     → opens browser → authorize → saves refresh token

Security:
  - Tokens are stored in data/spotify_token.json (gitignored).
  - Only the scopes listed in SCOPES are requested.
"""
from __future__ import annotations

import base64
import json
import time
import urllib.request
import urllib.parse
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from threading import Thread
from typing import Optional

from app.core.config import settings
from app.core.logging_setup import get_logger

logger = get_logger("spotify.auth")

# Spotify scopes for playback control + reading
SCOPES = [
    "user-read-playback-state",
    "user-modify-playback-state",
    "user-read-currently-playing",
    "user-read-recently-played",
    "playlist-read-private",
    "playlist-read-collaborative",
]

TOKEN_FILE = settings.data_dir / "spotify_token.json"
REDIRECT_URI = "http://127.0.0.1:8888/callback"

# Spotify OAuth endpoints
AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"


class SpotifyAuthError(Exception):
    """Raised when Spotify authentication fails."""
    pass


def is_configured() -> bool:
    """True when Spotify client credentials are present in .env."""
    client_id = (getattr(settings, "spotify_client_id", "") or "").strip()
    client_secret = (getattr(settings, "spotify_client_secret", "") or "").strip()
    return bool(client_id and client_secret)


def has_token() -> bool:
    """True when a saved Spotify token file exists."""
    return TOKEN_FILE.exists()


def _load_token() -> Optional[dict]:
    """Load the saved token from disk."""
    if not TOKEN_FILE.exists():
        return None
    try:
        return json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("Spotify token load failed: %s", exc)
        return None


def _save_token(token_data: dict) -> None:
    """Save token to disk."""
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(json.dumps(token_data, indent=2), encoding="utf-8")
    logger.info("Spotify token saved to %s", TOKEN_FILE)


def _is_expired(token_data: dict) -> bool:
    """Check if the access token has expired."""
    expires_at = token_data.get("expires_at", 0)
    return time.time() >= (expires_at - 60)


def _auth_header() -> str:
    """Base64-encoded client_id:client_secret for token requests."""
    client_id = (getattr(settings, "spotify_client_id", "") or "").strip()
    client_secret = (getattr(settings, "spotify_client_secret", "") or "").strip()
    raw = f"{client_id}:{client_secret}"
    return base64.b64encode(raw.encode()).decode()


def refresh_access_token(token_data: dict) -> dict:
    """Refresh the access token using the refresh token."""
    refresh_token = token_data.get("refresh_token")
    if not refresh_token:
        raise SpotifyAuthError("Refresh token nai mileya. Dubara authorize karo.")

    body = urllib.parse.urlencode({
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
    }).encode()

    req = urllib.request.Request(
        TOKEN_URL,
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": f"Basic {_auth_header()}",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            result = json.loads(resp.read().decode())
    except Exception as exc:
        raise SpotifyAuthError(f"Token refresh fail: {exc}") from exc

    token_data["access_token"] = result["access_token"]
    token_data["expires_at"] = time.time() + result.get("expires_in", 3600)
    if "refresh_token" in result:
        token_data["refresh_token"] = result["refresh_token"]

    _save_token(token_data)
    return token_data


def get_valid_token() -> str:
    """
    Returns a valid Spotify access token, refreshing if needed.
    Raises SpotifyAuthError if not configured or not authorized.
    """
    if not is_configured():
        raise SpotifyAuthError(
            "Spotify credentials set nai hoye. .env vich SPOTIFY_CLIENT_ID te "
            "SPOTIFY_CLIENT_SECRET paa deyi."
        )

    token_data = _load_token()
    if not token_data:
        raise SpotifyAuthError(
            "Spotify authorize nai hoya. Dashboard te 'Spotify Authorize' click karo "
            "ya command line te python -m app.spotify.auth chalao."
        )

    if _is_expired(token_data):
        token_data = refresh_access_token(token_data)

    return token_data["access_token"]


def get_consent_url() -> str:
    """Generate the Spotify OAuth consent URL."""
    client_id = (getattr(settings, "spotify_client_id", "") or "").strip()
    if not client_id:
        raise SpotifyAuthError("SPOTIFY_CLIENT_ID set nai hoya .env vich.")

    params = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": REDIRECT_URI,
        "scope": " ".join(SCOPES),
        "show_dialog": "true",
    }
    return f"{AUTH_URL}?{urllib.parse.urlencode(params)}"


def exchange_code(auth_code: str) -> dict:
    """Exchange the authorization code for tokens."""
    body = urllib.parse.urlencode({
        "grant_type": "authorization_code",
        "code": auth_code.strip(),
        "redirect_uri": REDIRECT_URI,
    }).encode()

    req = urllib.request.Request(
        TOKEN_URL,
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": f"Basic {_auth_header()}",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            result = json.loads(resp.read().decode())
    except Exception as exc:
        raise SpotifyAuthError(f"Code exchange fail: {exc}") from exc

    token_data = {
        "access_token": result["access_token"],
        "refresh_token": result.get("refresh_token", ""),
        "expires_at": time.time() + result.get("expires_in", 3600),
        "token_type": result.get("token_type", "Bearer"),
    }
    _save_token(token_data)
    return token_data


# ---------------------------------------------------------------------------
# Standalone CLI entry point — run once to authorize
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys
    import webbrowser

    if not is_configured():
        print("SPOTIFY_CLIENT_ID / SPOTIFY_CLIENT_SECRET not set in .env")
        sys.exit(1)

    # Start a temporary local server to catch the callback
    _auth_code_holder = {"code": None}

    class CallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            qs = urllib.parse.urlparse(self.path).query
            params = urllib.parse.parse_qs(qs)
            code = params.get("code", [None])[0]
            _auth_code_holder["code"] = code

            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            if code:
                self.wfile.write(b"<h2>Authorization successful! Browser band kar sakde ho.</h2>")
            else:
                error = params.get("error", ["unknown"])[0]
                self.wfile.write(f"<h2>Error: {error}</h2>".encode())

        def log_message(self, format, *args):
            pass  # Suppress HTTP log noise

    url = get_consent_url()
    print(f"\nBrowser khul jaayega. Spotify naal sign in karo:\n{url}\n")
    webbrowser.open(url)

    server = HTTPServer(("127.0.0.1", 8888), CallbackHandler)
    print("Callback da wait kar rahe aa port 8888 te...")
    server.handle_request()  # Handle exactly one request
    server.server_close()

    code = _auth_code_holder["code"]
    if not code:
        print("Authorization code nai mileya.")
        sys.exit(1)

    try:
        tokens = exchange_code(code)
        print(f"\nSpotify authorization successful! Token saved to {TOKEN_FILE}")
    except SpotifyAuthError as exc:
        print(f"Error: {exc}")
        sys.exit(1)
