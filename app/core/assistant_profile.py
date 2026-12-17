"""Cyber persona / tone-of-voice profile chosen in the dashboard.

Stored in <data_dir>/assistant_profile.json and appended to the Gemini agent's
system instruction so the selected tone actually changes how Cyber replies.
"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

from app.core.config import settings

logger = logging.getLogger(__name__)

PERSONAS = {
    "os_agent": "OS Laptop Agent: focus on controlling the laptop, apps, files and Chrome.",
    "executive": "Executive Assistant: focus on emails, schedule, reminders and crisp summaries.",
    "briefing": "Daily Briefing: focus on news, weather and the user's day; summarise clearly.",
    "developer": "Developer Mode: the user is a developer; technical terms and code names are fine.",
}
TONES = {
    "friendly_punjabi": "Reply warmly in friendly Majha Punjabi, like a helpful friend.",
    "professional": "Reply politely and professionally in Punjabi; no slang or jokes.",
    "concise": "Reply in as few words as possible: one short sentence, no filler.",
}
LANGUAGES = {"punjabi": "Punjabi", "hindi": "Hindi", "english": "English"}

DEFAULTS = {
    "persona": "os_agent",
    "tone": "friendly_punjabi",
    "name": "",
    "role": "",
    "language": "punjabi",
}

_lock = threading.Lock()
_cache: dict | None = None


def _path() -> Path:
    return Path(settings.data_dir) / "assistant_profile.json"


def get_profile() -> dict:
    global _cache
    with _lock:
        if _cache is None:
            data = dict(DEFAULTS)
            try:
                stored = json.loads(_path().read_text(encoding="utf-8"))
                if isinstance(stored, dict):
                    data.update(_clean(stored))
            except FileNotFoundError:
                pass
            except Exception as exc:
                logger.warning("assistant_profile: could not read profile: %s", exc)
            _cache = data
        return dict(_cache)


def _clean(values: dict) -> dict:
    out: dict = {}
    if values.get("persona") in PERSONAS:
        out["persona"] = values["persona"]
    if values.get("tone") in TONES:
        out["tone"] = values["tone"]
    if values.get("language") in LANGUAGES:
        out["language"] = values["language"]
    for key in ("name", "role"):
        if key in values and isinstance(values[key], str):
            out[key] = values[key].strip()[:60]
    return out


def update_profile(values: dict) -> dict:
    global _cache
    current = get_profile()
    current.update(_clean(values or {}))
    with _lock:
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(current, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
        _cache = current
    return dict(current)


def profile_prompt_suffix(profile: dict | None = None) -> str:
    """Extra system-instruction lines for the selected persona and tone."""
    p = profile or get_profile()
    lines = [
        "",
        "USER PREFERENCES (from the dashboard):",
        "- Persona: " + PERSONAS.get(p.get("persona"), PERSONAS["os_agent"]),
        "- Tone: " + TONES.get(p.get("tone"), TONES["friendly_punjabi"]),
    ]
    if p.get("name"):
        lines.append(f"- The user's name is {p['name']}.")
    if p.get("role"):
        lines.append(f"- The user's role: {p['role']}.")
    lang = p.get("language", "punjabi")
    if lang != "punjabi":
        lines.append(f"- Preferred reply language: {LANGUAGES.get(lang, 'Punjabi')}.")
    return "\n".join(lines)
