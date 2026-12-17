"""
Cyber Google Drive integration — list, search, and get file info.

Uses the Google Drive REST API v3 directly with the OAuth2 token from
app/google/auth.py. Read-only scope — Cyber cannot modify or delete
any Drive files.

Voice commands:
  - "drive vich ki aa" / "drive files" → list recent files
  - "drive search <query>" → search files by name
  - "drive status" → storage usage summary
"""
from __future__ import annotations

import json
import urllib.request
import urllib.parse
from typing import Optional

from app.core.logging_setup import get_logger

logger = get_logger("google.drive")

DRIVE_API = "https://www.googleapis.com/drive/v3"


class DriveError(Exception):
    """Raised when a Drive API call fails."""
    pass


def _drive_request(
    endpoint: str,
    access_token: str,
    method: str = "GET",
) -> dict:
    """Make an authenticated request to Drive API."""
    url = f"{DRIVE_API}/{endpoint}"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {access_token}",
        },
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        error_body = exc.read().decode() if exc.fp else str(exc)
        logger.warning("Drive API error %s: %s", exc.code, error_body)
        raise DriveError(f"Drive API error ({exc.code}): {error_body}") from exc
    except Exception as exc:
        raise DriveError(f"Drive request fail ho gyi: {exc}") from exc


def list_recent_files(max_results: int = 10) -> str:
    """
    List recent files from Google Drive.
    Returns a Punjabi-formatted summary.
    """
    from app.google.auth import get_valid_token, GoogleAuthError

    try:
        token = get_valid_token()
    except GoogleAuthError as exc:
        return str(exc)

    try:
        params = urllib.parse.urlencode({
            "pageSize": max_results,
            "orderBy": "modifiedTime desc",
            "fields": "files(id,name,mimeType,modifiedTime,size)",
            "q": "trashed=false",
        })
        result = _drive_request(f"files?{params}", token)

        files = result.get("files", [])
        if not files:
            return "Drive vich koi file nai mili Sir."

        lines = [f"Tuhade Drive vich {len(files)} recent files:\n"]

        for i, f in enumerate(files, 1):
            name = f.get("name", "Unknown")
            mime = f.get("mimeType", "")
            # Simplify mime type for voice
            ftype = _friendly_type(mime)
            size = _friendly_size(f.get("size"))
            lines.append(f"{i}. {name} ({ftype}{size})")

        return "\n".join(lines)

    except DriveError as exc:
        return f"Drive files check nai ho sake: {exc}"
    except Exception as exc:
        logger.warning("Drive list_recent failed: %s", exc)
        return "Drive files check vich masla aa gya Sir."


def search_files(query: str, max_results: int = 10) -> str:
    """
    Search files in Google Drive by name.
    Returns a Punjabi-formatted summary.
    """
    from app.google.auth import get_valid_token, GoogleAuthError

    try:
        token = get_valid_token()
    except GoogleAuthError as exc:
        return str(exc)

    try:
        # Search by name contains
        drive_query = f"name contains '{query}' and trashed=false"
        params = urllib.parse.urlencode({
            "pageSize": max_results,
            "q": drive_query,
            "fields": "files(id,name,mimeType,modifiedTime,size)",
            "orderBy": "modifiedTime desc",
        })
        result = _drive_request(f"files?{params}", token)

        files = result.get("files", [])
        if not files:
            return f"'{query}' naal koi file nai mili Drive vich."

        lines = [f"'{query}' naal {len(files)} file(s) miliyan:\n"]

        for i, f in enumerate(files, 1):
            name = f.get("name", "Unknown")
            ftype = _friendly_type(f.get("mimeType", ""))
            size = _friendly_size(f.get("size"))
            lines.append(f"{i}. {name} ({ftype}{size})")

        return "\n".join(lines)

    except DriveError as exc:
        return f"Drive search fail ho gyi: {exc}"
    except Exception as exc:
        logger.warning("Drive search failed: %s", exc)
        return "Drive search vich masla aa gya Sir."


def get_storage_info() -> str:
    """
    Get Drive storage usage summary.
    Returns a Punjabi-formatted status.
    """
    from app.google.auth import get_valid_token, GoogleAuthError

    try:
        token = get_valid_token()
    except GoogleAuthError as exc:
        return str(exc)

    try:
        result = _drive_request(
            "about?fields=storageQuota,user", token
        )

        quota = result.get("storageQuota", {})
        usage = int(quota.get("usage", 0))
        limit = int(quota.get("limit", 0))
        user = result.get("user", {}).get("displayName", "Unknown")

        usage_gb = usage / (1024 ** 3)
        limit_gb = limit / (1024 ** 3) if limit else 0

        if limit_gb:
            pct = (usage / limit) * 100
            return (
                f"Google Drive ({user}):\n"
                f"Used: {usage_gb:.1f} GB / {limit_gb:.1f} GB ({pct:.0f}%)\n"
                f"Free: {limit_gb - usage_gb:.1f} GB baaki aa."
            )
        return (
            f"Google Drive ({user}):\n"
            f"Used: {usage_gb:.1f} GB"
        )

    except DriveError as exc:
        return f"Drive storage check nai ho saki: {exc}"
    except Exception as exc:
        logger.warning("Drive storage check failed: %s", exc)
        return "Drive storage check vich masla aa gya."


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_MIME_MAP = {
    "application/vnd.google-apps.document": "Google Doc",
    "application/vnd.google-apps.spreadsheet": "Google Sheet",
    "application/vnd.google-apps.presentation": "Google Slides",
    "application/vnd.google-apps.folder": "Folder",
    "application/vnd.google-apps.form": "Google Form",
    "application/pdf": "PDF",
    "image/jpeg": "Image",
    "image/png": "Image",
    "video/mp4": "Video",
    "text/plain": "Text",
    "application/zip": "ZIP",
}


def _friendly_type(mime: str) -> str:
    """Convert MIME type to a human-friendly label."""
    if mime in _MIME_MAP:
        return _MIME_MAP[mime]
    if mime.startswith("image/"):
        return "Image"
    if mime.startswith("video/"):
        return "Video"
    if mime.startswith("audio/"):
        return "Audio"
    if "spreadsheet" in mime or "excel" in mime:
        return "Spreadsheet"
    if "document" in mime or "word" in mime:
        return "Document"
    return "File"


def _friendly_size(size_str: Optional[str]) -> str:
    """Convert byte count to human-readable size."""
    if not size_str:
        return ""
    try:
        size = int(size_str)
    except (TypeError, ValueError):
        return ""
    if size < 1024:
        return f", {size} B"
    if size < 1024 ** 2:
        return f", {size / 1024:.0f} KB"
    if size < 1024 ** 3:
        return f", {size / (1024 ** 2):.1f} MB"
    return f", {size / (1024 ** 3):.1f} GB"
