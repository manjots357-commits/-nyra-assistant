"""
Echo Rejection Guard for Cyber.

Prevents microphone and Wispr Flow from capturing Cyber's own speaker audio
and executing it in an infinite echo loop.
"""
from __future__ import annotations

import re
import time
import threading
from collections import deque
from app.core.logging_setup import get_logger

logger = get_logger("voice.echo_guard")

_RECENT_REPLIES: deque[tuple[str, float]] = deque(maxlen=10)
_LOCK = threading.Lock()


def record_assistant_reply(text: str) -> None:
    """Records a newly spoken or displayed assistant reply with current timestamp."""
    if not text or not text.strip():
        return
    with _LOCK:
        _RECENT_REPLIES.append((text.strip(), time.monotonic()))


def clear_assistant_replies() -> None:
    """Clears history (primarily for unit tests)."""
    with _LOCK:
        _RECENT_REPLIES.clear()


def _tokenize(text: str) -> set[str]:
    clean = re.sub(r"[^\w\s@.]", " ", (text or "").lower())
    tokens = set()
    for w in clean.split():
        w = w.strip("._-")
        if len(w) >= 2:
            tokens.add(w)
    return tokens


def _phonetic_simplify(s: str) -> str:
    s = s.lower()
    # Normalize common numbers & speech artifacts
    s = re.sub(r"\b(?:six\s*three|six-three|6\s*3|6'3)\b", "sixthree", s)
    s = re.sub(r"\b(?:one\s*hundred|100)\b", "onehundred", s)
    s = re.sub(r"\b(?:saibersingh|cyber_singh|cybersingh|cyber\s+singh|ਸਾਈਬਰ\s*ਸਿੰਘ|ਸਾਇਬਰ\s*ਸਿੰਘ)\b", "cybersingh", s)
    # Common Hindi Wispr mishearings of Gurmukhi assistant openings:
    s = re.sub(r"\b(?:मेरे\s+फेਵ\s+जी|ਮੇਰੇ\s+ਫੇਵ\s+ਜੀ|ਮਨਜੋਤ\s+ਜੀ|ਮੇਰੇ\s+ਜੀ)\b", "manjotji", s)
    s = re.sub(r"\b(?:तुम्हारे|ਤੁਹਾਡੇ|ਤੁਹਾਡਾ|ਤੁਹਾਡੀ)\b", "tuhade", s)
    s = re.sub(r"\b(?:ਅਧਿਕਾਰਤ|अधिकारਤ|अधिकारत|official)\b", "official", s)
    s = re.sub(r"\b(?:ਕੁੱਲ|कुल|total)\b", "total", s)
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def is_self_echo(user_text: str, max_age_seconds: float = 30.0) -> bool:
    """
    Checks if user_text is an acoustic echo or Wispr Flow transcription
    of Cyber's own recent speaker playback.
    """
    if not user_text or not user_text.strip():
        return False
    u_clean = user_text.strip().lower()
    if len(u_clean) < 4:
        return False

    # Explicit user queries asking questions, giving commands, or referring to own profile
    # are never assistant echoes (Cyber speaks in 2nd person 'ਤੁਹਾਡੇ / tuhade', not 'ਮੇਰੇ / my').
    if any(q in u_clean for q in (
        "kede", "kehde", "kehri", "kine", "ਕਿਹੜੇ", "ਕਿੰਨੇ", "ਕਿਹੜੀ",
        "ਦੱਸੋ", "dasso", "batao", "which", "how many", "kholo", "labho",
        "open", "search", "khol de", "kadho", "ਕੱਢੋ", "ਲੱਭੋ", "ਖੋਲ੍ਹੋ",
        "my ", "mere ", "meri ", "mera ", "ਮੇਰੇ", "ਮੇਰੀ", "ਮੇਰਾ", "ਮੈਨੂੰ",
        "what", "show", "tell", "list", "who", "find", "read file", "prepare ",
    )):
        return False

    now = time.monotonic()
    u_simp = _phonetic_simplify(user_text)
    u_words = [w for w in u_simp.split() if len(w) >= 2]
    u_word_set = set(u_words)

    with _LOCK:
        recent = list(_RECENT_REPLIES)

    for reply_text, ts in reversed(recent):
        if (now - ts) > max_age_seconds:
            continue

        r_clean = reply_text.lower()
        r_simp = _phonetic_simplify(reply_text)
        r_words = [w for w in r_simp.split() if len(w) >= 2]
        r_word_set = set(r_words)

        # Distinct character prompt echo signature (Wispr capturing English prompt audio)
        if "sixthree" in u_simp or "onehundred" in u_simp:
            logger.info("Self-echo blocked: character prompt audio signature in '%s'", user_text[:60])
            return True

        # Short user inputs (< 5 words or < 25 chars) are normal commands (e.g. 'my social media', 'singha di photo')
        # unless they explicitly begin with assistant address + readout phrases.
        if len(u_words) < 5 or len(u_clean) < 25:
            if u_simp.startswith(("manjotji tuhade", "tuhade instagram", "tuhade facebook", "tuhade social")):
                logger.info("Self-echo blocked: assistant greeting echo '%s'", user_text[:60])
                return True
            continue

        # 1. Long direct or simplified substring (>= 30 chars, full sentence fragment)
        if len(u_clean) >= 30 and (u_clean in r_clean or u_clean in r_simp):
            logger.info("Self-echo blocked: '%s' is long substring of recent reply", user_text[:60])
            return True
        if len(u_simp) >= 30 and (u_simp in r_simp or u_simp in r_clean):
            logger.info("Self-echo blocked: '%s' long simplified in recent reply", user_text[:60])
            return True

        # 2. Sequential phrase match (4+ consecutive words matching assistant output)
        if len(u_words) >= 4:
            for i in range(len(u_words) - 3):
                quad = " ".join(u_words[i:i+4])
                if quad in r_simp:
                    logger.info("Self-echo blocked: sequence '%s' found in recent reply", quad)
                    return True

        # 3. High token overlap for multi-word utterances (>= 5 words, >= 50% overlap)
        if len(u_word_set) >= 5 and r_word_set:
            overlap = len(u_word_set & r_word_set) / len(u_word_set)
            if overlap >= 0.50:
                logger.info("Self-echo blocked: token overlap %.2f for '%s'", overlap, user_text[:60])
                return True

        # 4. Check platform readout echoes from assistant
        if ("instagram" in u_clean and "instagram" in r_clean) or ("facebook" in u_clean and "facebook" in r_clean):
            if any(k in u_clean for k in ("official", "अधिकारत", "ਅਧਿਕਾਰਤ", "ਕੁੱਲ", "कुल", "@saibersingh", "@cyber_singh")):
                logger.info("Self-echo blocked: platform account readout echo '%s'", user_text[:60])
                return True

    return False
