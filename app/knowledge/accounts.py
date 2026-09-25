"""
Phase 26: Connected Accounts and Project Resource Metadata.

Maintains NON-SECRET project identifiers, URLs, channel IDs, and social handles.
NEVER stores or exposes:
- passwords
- API keys
- access tokens / refresh tokens
- cookies / session secrets
"""
from __future__ import annotations

import re
from typing import Any

from app.core.config import settings

# Canonical Cyber Singh public web & social destinations
DEFAULT_WEBSITE_URL = "https://cybersingh.com"
DEFAULT_YOUTUBE_CHANNEL_ID = "UC_CYBER_SINGH_OFFICIAL"
DEFAULT_YOUTUBE_HANDLE = "@cybersinghai"

_SECRET_PATTERN = re.compile(
    r"(?i)(password|token|api[_-]?key|secret|credential|bearer|cookie|auth)",
)


def redact_secrets(data: Any) -> Any:
    """Recursively redact any key or string matching secret patterns."""
    if isinstance(data, dict):
        cleaned = {}
        for k, v in data.items():
            if _SECRET_PATTERN.search(str(k)):
                cleaned[k] = "[REDACTED]"
            else:
                cleaned[k] = redact_secrets(v)
        return cleaned
    elif isinstance(data, list):
        return [redact_secrets(item) for item in data]
    elif isinstance(data, str):
        if _SECRET_PATTERN.search(data) and ("=" in data or ":" in data):
            return "[REDACTED]"
        return data
    return data


def get_website_url() -> str:
    """Return the canonical project website URL."""
    return DEFAULT_WEBSITE_URL


def get_youtube_channel_info() -> dict[str, str]:
    """Return non-secret YouTube channel metadata."""
    return {
        "channel_id": DEFAULT_YOUTUBE_CHANNEL_ID,
        "channel_name": "Cyber Singh AI",
        "handle": DEFAULT_YOUTUBE_HANDLE,
        "url": f"https://www.youtube.com/{DEFAULT_YOUTUBE_HANDLE}",
    }


def get_connected_accounts_metadata() -> dict[str, Any]:
    """
    Return a safe dictionary of non-secret project and account identifiers.
    Guaranteed to contain zero secrets, keys, or passwords.
    """
    ai_provider = getattr(settings, "ai_provider", "none") or "none"
    image_provider = getattr(settings, "image_provider", "none") or "none"
    video_provider = getattr(settings, "video_provider", "none") or "none"
    tts_provider = getattr(settings, "tts_provider", "local") or "local"

    meta = {
        "project_name": "Cyber Singh",
        "primary_source_root": "E:\\CYBER SINGH\\CYBER SINGH",
        "website": {
            "url": get_website_url(),
            "status": "online",
        },
        "youtube": get_youtube_channel_info(),
        "social": {
            "instagram": "@cybersingh.official",
            "x_twitter": "@cybersinghai",
            "facebook": "cybersinghai",
            "linkedin": "cyber-singh-ai",
        },
        "configured_providers": {
            "ai_provider": ai_provider,
            "image_provider": image_provider,
            "video_provider": video_provider,
            "tts_provider": tts_provider,
        },
    }
    return redact_secrets(meta)
