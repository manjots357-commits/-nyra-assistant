"""Smart OS & browser action router (fallback when regex commands miss).

Punjabi/Punglish/garbled-STT phrasing ("YouTube Open Curve", "meri email
kholo", "notepad band kar de") often misses the strict COMMAND_REGISTRY
patterns. This module rewrites such phrasing into a canonical English
command ("open youtube", "close notepad", "volume up") and then re-matches it
against the SAME allowlisted registry -- so execution, permissions and
confirmations are unchanged. No new execution path, no shell.

Order: (1) deterministic site/app detector (no network), (2) Gemini rewrite
(only when the utterance contains an action verb). Destructive requests are
never rewritten into something that skips confirmation: the rewritten phrase
goes through the normal registry, where CONFIRM_REQUIRED commands still ask.
"""

from __future__ import annotations

import logging
import os
import re
import time
from collections import OrderedDict

logger = logging.getLogger(__name__)

# Open/launch verbs in English, Hinglish, Gurmukhi, Devanagari (+ common STT garble).
_OPEN_VERBS = re.compile(
    r"\b(?:open|opne|oepn|launch|start|kholo|kholu|khol|kolo|chalao|chala|chalu|show)\b"
    r"|ਖੋਲ੍ਹ|ਖੋਲ|ਚਲਾ|ਓਪਨ|खोल|चला|ओपन",
    re.IGNORECASE,
)
_CLOSE_VERBS = re.compile(
    r"\b(?:close|band|bandh|exit|quit|kill)\b|ਬੰਦ|बंद|क्लोज",
    re.IGNORECASE,
)
_OTHER_ACTION_VERBS = re.compile(
    r"\b(?:search|find|play|volume|mute|unmute|screenshot|screen\s*shot|louder|quieter|vadha|vadhao|wadha|ghata|ghatao|awaaz|awaz|"
    r"increase|decrease|delete|move|copy|rename|karo|kar\s*de|kardo|laga|chala)\b"
    r"|ਸਰਚ|ਆਵਾਜ਼|ਵਾਲੀਅਮ|ਸਕਰੀਨਸ਼ਾਟ|खोज|आवाज़|वॉल्यूम|स्क्रीनशॉट",
    re.IGNORECASE,
)

# keyword (any script) -> canonical English target used in "open <target>".
_SITE_KEYWORDS: tuple[tuple[str, str], ...] = (
    (r"youtube|you\s*tube|yt|ਯੂਟਿਊਬ|यूट्यूब", "youtube"),
    (r"gmail|g-?mail|e-?mail|mail|ਈਮੇਲ|ਜੀਮੇਲ|ईमेल|जीमेल", "gmail"),
    (r"facebook|fb|face\s*book|ਫੇਸਬੁੱਕ|फेसबुक", "facebook"),
    (r"instagram|insta|ਇੰਸਟਾਗ੍ਰਾਮ|ਇੰਸਟਾ|इंस्टाग्राम|इंस्टा", "instagram"),
    (r"whats\s*app|whatsapp|ਵਟਸਐਪ|व्हाट्सएप|वॉट्सऐप", "whatsapp"),
    (r"google|ਗੂਗਲ|गूगल", "google"),
    (r"github|ਗਿੱਟਹੱਬ|गिटहब", "github"),
    (r"linkedin|ਲਿੰਕਡਇਨ", "linkedin"),
    (r"twitter", "twitter"),
    (r"chatgpt|chat\s*gpt", "chatgpt"),
    (r"spotify|ਸਪੌਟੀਫਾਈ", "spotify"),
)
_SITE_RES = tuple((re.compile(r"(?<![a-z0-9])(?:" + pat + r")(?![a-z0-9])", re.IGNORECASE), tgt)
                  for pat, tgt in _SITE_KEYWORDS)

_APP_KEYWORDS: tuple[tuple[str, str], ...] = (
    (r"chrome|google\s+chrome|ਕਰੋਮ|ਗੂਗਲ\s+ਕਰੋਮ|क्रोम", "chrome"),
    (r"vs\s*code|vscode|versus\s+code|v\.?\s*s\.?\s*code|visual\s+studio\s+code|ਵੀਐਸ\s*ਕੋਡ|ਵੀ\s*ਐਸ\s*ਕੋਡ", "vscode"),
    (r"notepad|ਨੋਟਪੈਡ|नोटपैड", "notepad"),
    (r"calculator|ਕੈਲਕੁਲੇਟਰ|कैलकुलेटर", "calculator"),
    (r"file\s+explorer|explorer|ਫਾਈਲ\s+ਐਕਸਪਲੋਰਰ|ਐਕਸਪਲੋਰਰ", "file explorer"),
    (r"settings|ਸੈਟਿੰਗ(?:ਜ਼|ਸ|ਾਂ)?|सेटिंग(?:्स)?", "settings"),
    (r"terminal|cmd|command\s+prompt|ਟਰਮੀਨਲ", "terminal"),
)
_APP_RES = tuple((re.compile(r"(?<![a-z0-9])(?:" + pat + r")(?![a-z0-9])", re.IGNORECASE), tgt)
                 for pat, tgt in _APP_KEYWORDS)

# Words that mean the user is ASKING ABOUT an account rather than opening it.
_INFO_WORDS = re.compile(
    r"\b(?:kinne|kitne|how\s+many|accounts?|ids?|links?|channels?\s+(?:de|di)|followers?|"
    r"subscribers?|password|login|kive|kiven|kaise|why|kyun|ki\s+hai|what\s+is)\b"
    r"|ਕਿੰਨੇ|ਅਕਾਊਂਟ|कितने|अकाउंट",
    re.IGNORECASE,
)

# "Can you ...?" phrasing: a capability question, not an action request.
_ABILITY_QUESTION = re.compile(
    r"\bsak(?:di|da|de|da|ogi|oge)\b|\bcan\s+you\b|\bcould\s+you\b|ਸਕਦੀ|ਸਕਦਾ|ਸਕਦੇ|सकती|सकता|सकते",
    re.IGNORECASE,
)

_PROMPT = """You are the action router for Cyber, a voice assistant on Windows 11.
The user speaks Punjabi, Hindi, English or a mix; speech-to-text may be garbled.
Convert the request into EXACTLY ONE canonical English command from this list,
or NONE if it is not a request to act on the computer. Output only the command.

open youtube | open gmail | open facebook | open instagram | open google | open whatsapp |
open github | open linkedin | open chatgpt | open spotify | open chrome | open vscode |
open notepad | open calculator | open file explorer | open settings | open downloads |
open terminal | close chrome | close vscode | close notepad | close calculator |
close spotify | search youtube for <query> | search google for <query> |
volume up | volume down | mute

Rules: never invent other commands; never output delete/format/shutdown commands
(output NONE for them); questions or chit-chat -> NONE.

User said: """

_CANONICAL_OK = re.compile(
    r"^(?:open (?:youtube|gmail|facebook|instagram|google|whatsapp|github|linkedin|chatgpt|spotify|"
    r"chrome|vscode|notepad|calculator|file explorer|settings|downloads|terminal)"
    r"|close (?:chrome|vscode|notepad|calculator|spotify)"
    r"|search (?:youtube|google) for .{1,80}"
    r"|volume up|volume down|mute)$"
)

_CACHE: "OrderedDict[str, str | None]" = OrderedDict()
_CACHE_MAX = 64
_manager = None
_gemini_fail_until = 0.0


def _mentions_action(text: str) -> bool:
    return bool(_OPEN_VERBS.search(text) or _CLOSE_VERBS.search(text) or _OTHER_ACTION_VERBS.search(text))


def is_open_request(transcript: str) -> bool:
    """True for 'open/kholo <site>' phrasing (not a question about accounts)."""
    return deterministic_rewrite(transcript) is not None


def deterministic_rewrite(transcript: str) -> str | None:
    """Garble-tolerant site opener: open-verb + known site keyword -> 'open <site>'."""
    # STT punctuation ("chat, GPT, Open,") broke keyword matching and cost a
    # 1.5s Gemini round trip; drop ASCII punctuation (keeps Gurmukhi intact).
    text = re.sub(r"[,.!?;:\"()]+", " ", (transcript or "").lower())
    text = re.sub(r"\s+", " ", text).strip()
    if not text or len(text.split()) > 10:
        return None
    if _INFO_WORDS.search(text) and not _OPEN_VERBS.search(text):
        return None
    if _ABILITY_QUESTION.search(text):
        # "Chrome vi khol sakdi aa?" asks whether Cyber CAN, not to do it now.
        return None
    if not _OPEN_VERBS.search(text) or _CLOSE_VERBS.search(text):
        return None
    for rx, target in _SITE_RES:
        if rx.search(text):
            return f"open {target}"
    for rx, target in _APP_RES:
        if rx.search(text):
            return f"open {target}"
    return None


# "YouTube band karo" closes ONE website TAB. Only an explicit Chrome/browser
# mention ("Chrome band karo") may close the whole browser.
_CHROME_WORDS = re.compile(
    r"(?<![a-z0-9])(?:chrome|google\s+chrome|browser)(?![a-z0-9])|ਕਰੋਮ|ਬ੍ਰਾਊਜ਼ਰ|ਬਰਾਊਜ਼ਰ|क्रोम|ब्राउज़र",
    re.IGNORECASE,
)
_TAB_CLOSE_SITES = ("youtube", "facebook", "instagram", "chatgpt", "gmail", "google", "github",
                    "linkedin", "twitter")
_EXPLICIT_GMAIL = re.compile(r"(?<![a-z0-9])g-?\s?mail(?![a-z0-9])|ਜੀਮੇਲ|जीमेल", re.IGNORECASE)
_NOT_A_CLOSE = re.compile(r"\b(?:play|lagao|laga|search|find|labh|song|gaana)\b", re.IGNORECASE)


def mentions_chrome(transcript: str) -> bool:
    return bool(_CHROME_WORDS.search(transcript or ""))


def website_in(transcript: str) -> str | None:
    """First website named in `transcript` (tab-closable sites only)."""
    text = re.sub(r"[,.!?;:\"()]+", " ", (transcript or "").lower())
    for rx, target in _SITE_RES:
        if target in _TAB_CLOSE_SITES and rx.search(text):
            if target == "gmail" and not _EXPLICIT_GMAIL.search(text):
                continue  # "email band karo" is not "close the Gmail tab"
            return target
    return None


def website_close_target(transcript: str) -> str | None:
    """'YOUTUBE BAND KRO' / 'close Facebook' -> 'youtube' / 'facebook'.
    None when Chrome itself is named, no close verb is said, or it is a question."""
    text = re.sub(r"[,.!?;:\"()]+", " ", (transcript or "").lower())
    text = re.sub(r"\s+", " ", text).strip()
    if not text or len(text.split()) > 10 or not _CLOSE_VERBS.search(text):
        return None
    if mentions_chrome(text) or _ABILITY_QUESTION.search(text) or _OPEN_VERBS.search(text) \
            or _NOT_A_CLOSE.search(text):
        return None
    return website_in(text)


def _gemini_rewrite(transcript: str) -> str | None:
    global _manager, _gemini_fail_until
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("CYBER_OS_ROUTER_LLM", "1") == "0":
        return None
    if time.monotonic() < _gemini_fail_until:
        return None
    try:
        if _manager is None:
            from app.ai.providers import create_default_provider_manager
            _manager = create_default_provider_manager()
        res = _manager.generate_with_fallback(
            _PROMPT + transcript.strip(), order=["gemini"], max_tokens=40
        )
        if getattr(res, "status", "") != "SUCCESS":
            _gemini_fail_until = time.monotonic() + 60.0
            return None
        out = (res.message or "").strip().strip("`\"' .").lower()
        out = out.splitlines()[0].strip() if out else ""
        return out if _CANONICAL_OK.match(out) else None
    except Exception as exc:  # never break command matching
        logger.debug("os_router gemini rewrite failed: %s", exc)
        _gemini_fail_until = time.monotonic() + 60.0
        return None


def rewrite(transcript: str) -> str | None:
    """Return a canonical English command for `transcript`, or None."""
    key = (transcript or "").strip().lower()
    if not key:
        return None
    if key in _CACHE:
        _CACHE.move_to_end(key)
        return _CACHE[key]
    canon = deterministic_rewrite(key)
    if canon is None and len(key.split()) <= 14 and _mentions_action(key):
        canon = _gemini_rewrite(key)
    _CACHE[key] = canon
    if len(_CACHE) > _CACHE_MAX:
        _CACHE.popitem(last=False)
    return canon


def _google_search_command():
    """Synthetic LOW_RISK command: open a Google search in the visible Chrome."""
    from urllib.parse import quote_plus

    from app.ai.commands import Command
    from app.security.permissions import PermissionLevel

    def _handle(match, ctx) -> str:
        q = match.group("q").strip()
        ctx.open_url("https://www.google.com/search?q=" + quote_plus(q))
        return f'Google te "{q}" search kar rahi aan.'

    return Command(
        name="google_search_router",
        permission=PermissionLevel.LOW_RISK,
        pattern=re.compile(r"(?P<q>.+)"),
        handle=_handle,
        description="Router-synthesised Google search in visible Chrome.",
    )


def route(transcript: str, registry) -> tuple[object, object] | tuple[None, None]:
    """Rewrite then re-match against `registry`. Returns (command, match) or (None, None)."""
    canon = rewrite(transcript)
    if not canon:
        return None, None
    if canon == "close chrome" and not mentions_chrome(transcript):
        # A garbled "YouTube band karo" must never become "kill all of Chrome".
        logger.info("os_router: refused %r -> 'close chrome' (Chrome not named)", transcript)
        return None, None
    gm = re.match(r"search google for (.{1,80})$", canon)
    if gm:
        return _google_search_command(), re.compile(r"(?P<q>.+)").search(gm.group(1))
    if canon.startswith("search youtube for "):
        from app.ai.commands import _clean_spoken_query

        yt_q = _clean_spoken_query(canon[len("search youtube for "):])
        if not yt_q or yt_q.lower() in ("youtube", "you tube", "yt"):
            canon = "open youtube"
        else:
            canon = f"search {yt_q} on youtube"
    for command in registry:
        m = command.match(canon)
        if m:
            logger.info("os_router: %r -> %r -> %s", transcript, canon, command.name)
            return command, m
    return None, None
