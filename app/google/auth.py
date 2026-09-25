"""
Google OAuth2 authentication for NYRA.

Handles token storage, refresh, and consent URL generation for Gmail
and Google Drive access. Uses the installed-app (desktop) OAuth flow
so the user authorizes once in a browser and NYRA stores the refresh
token locally.

Setup:
  1. Go to https://console.cloud.google.com → APIs & Services → Credentials
  2. Create an OAuth 2.0 Client ID (type: Desktop app)
  3. Enable Gmail API + Google Drive API + Google Calendar API in the same project
  4. Set in .env:
       GOOGLE_CLIENT_ID=<your-client-id>
       GOOGLE_CLIENT_SECRET=<your-client-secret>
  5. Run: python -m app.google.auth
     → opens browser → authorize → saves refresh token to .env

Security:
  - Tokens are stored in data/google_token.json (gitignored).
  - Only the scopes listed in SCOPES are requested.
  - No credentials are ever logged or sent via Telegram/voice.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Optional

from app.core.config import settings
from app.core.logging_setup import get_logger

logger = get_logger("google.auth")

# Minimal scopes — read email, send email, read drive files, calendar
SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/calendar",
]

TOKEN_FILE = settings.data_dir / "google_token.json"

# Google OAuth endpoints
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"


def is_configured() -> bool:
    """True when Google OAuth client credentials are present in .env."""
    client_id = (getattr(settings, "google_client_id", "") or "").strip()
    client_secret = (getattr(settings, "google_client_secret", "") or "").strip()
    return bool(client_id and client_secret)


def has_token() -> bool:
    """True when a saved token file exists (user has authorized)."""
    return TOKEN_FILE.exists()


def _load_token() -> Optional[dict]:
    """Load the saved token from disk."""
    if not TOKEN_FILE.exists():
        return None
    try:
        data = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
        return data
    except Exception as exc:
        logger.warning("Token file load failed: %s", exc)
        return None


def _save_token(token_data: dict) -> None:
    """Save token to disk."""
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(json.dumps(token_data, indent=2), encoding="utf-8")
    logger.info("Google token saved to %s", TOKEN_FILE)


def _is_expired(token_data: dict) -> bool:
    """Check if the access token has expired."""
    expires_at = token_data.get("expires_at", 0)
    return time.time() >= (expires_at - 60)  # 60s buffer


def refresh_access_token(token_data: dict) -> dict:
    """
    Refresh the access token using the refresh token.
    Returns updated token_data with new access_token and expires_at.
    """
    import urllib.request
    import urllib.parse

    refresh_token = token_data.get("refresh_token")
    if not refresh_token:
        raise GoogleAuthError("Refresh token nai mileya. Dubara authorize karo.")

    client_id = (settings.google_client_id or "").strip()
    client_secret = (settings.google_client_secret or "").strip()

    body = urllib.parse.urlencode({
        "client_id": client_id,
        "client_secret": client_secret,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }).encode()

    req = urllib.request.Request(
        TOKEN_URL,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            result = json.loads(resp.read().decode())
    except Exception as exc:
        raise GoogleAuthError(f"Token refresh fail ho gyi: {exc}") from exc

    token_data["access_token"] = result["access_token"]
    token_data["expires_at"] = time.time() + result.get("expires_in", 3600)
    # refresh_token may or may not be returned
    if "refresh_token" in result:
        token_data["refresh_token"] = result["refresh_token"]

    _save_token(token_data)
    return token_data


def get_valid_token() -> str:
    """
    Returns a valid access token, refreshing if needed.
    Raises GoogleAuthError if not configured or not authorized.
    """
    if not is_configured():
        raise GoogleAuthError(
            "Google credentials set nai hoye. .env vich GOOGLE_CLIENT_ID te "
            "GOOGLE_CLIENT_SECRET paa deyi."
        )

    token_data = _load_token()
    if not token_data:
        raise GoogleAuthError(
            "Google authorize nai hoya. Dashboard te 'Google Authorize' click karo "
            "ya command line te python -m app.google.auth chalao."
        )

    if _is_expired(token_data):
        token_data = refresh_access_token(token_data)

    return token_data["access_token"]


def get_consent_url() -> str:
    """Generate the Google OAuth consent URL for the user to visit."""
    import urllib.parse

    client_id = (settings.google_client_id or "").strip()
    if not client_id:
        raise GoogleAuthError("GOOGLE_CLIENT_ID set nai hoya .env vich.")

    params = {
        "client_id": client_id,
        "redirect_uri": "urn:ietf:wg:oauth:2.0:oob",
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "prompt": "consent",
    }
    return f"{AUTH_URL}?{urllib.parse.urlencode(params)}"


def exchange_code(auth_code: str) -> dict:
    """
    Exchange the authorization code for tokens.
    Saves tokens to disk and returns the token data.
    """
    import urllib.request
    import urllib.parse

    client_id = (settings.google_client_id or "").strip()
    client_secret = (settings.google_client_secret or "").strip()

    body = urllib.parse.urlencode({
        "client_id": client_id,
        "client_secret": client_secret,
        "code": auth_code.strip(),
        "grant_type": "authorization_code",
        "redirect_uri": "urn:ietf:wg:oauth:2.0:oob",
    }).encode()

    req = urllib.request.Request(
        TOKEN_URL,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            result = json.loads(resp.read().decode())
    except Exception as exc:
        raise GoogleAuthError(f"Code exchange fail ho gyi: {exc}") from exc

    token_data = {
        "access_token": result["access_token"],
        "refresh_token": result.get("refresh_token", ""),
        "expires_at": time.time() + result.get("expires_in", 3600),
        "token_type": result.get("token_type", "Bearer"),
    }
    _save_token(token_data)
    return token_data


class GoogleAuthError(Exception):
    """Raised when Google authentication fails."""
    pass


# ---------------------------------------------------------------------------
# Standalone CLI entry point — run once to authorize
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys
    import webbrowser

    if not is_configured():
        print("GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET not set in .env")
        sys.exit(1)

    url = get_consent_url()
    print(f"\nBrowser khul jaayega. Google account naal sign in karo:\n{url}\n")
    webbrowser.open(url)

    code = input("Authorization code paste karo: ").strip()
    if not code:
        print("Koi code nai ditti.")
        sys.exit(1)

    try:
        tokens = exchange_code(code)
        print(f"\nAuthorization successful! Token saved to {TOKEN_FILE}")
    except GoogleAuthError as exc:
        print(f"Error: {exc}")
        sys.exit(1)
