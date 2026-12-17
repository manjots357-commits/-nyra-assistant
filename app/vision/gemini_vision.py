"""
Vision brain (Phase 2/3) -- sends ONE image plus a question to Gemini and
returns Cyber's spoken answer.

Deliberately reuses what already exists rather than adding a second AI
stack: the same GEMINI_API_KEY and GEMINI_MODEL from app/core/config.py
that app/ai/providers.py::GeminiProvider uses, the same
generativelanguage.googleapis.com generateContent endpoint, the same
httpx client, and CYBER_PERSONA from app/ai/brain.py as the system
instruction -- so a photo gets answered in the same Majha Punjabi voice
as every other reply, with no separate personality to keep in sync.

Gemini is the only provider wired here on purpose: on this machine it is
the one with a working key (OpenAI and Claude are both out of credits),
and its free tier accepts images.
"""
from __future__ import annotations

import base64
import time

import httpx

from app.core.config import settings
from app.core.logging_setup import get_logger

logger = get_logger("vision.gemini")

DEFAULT_TIMEOUT_SECONDS = 30.0
MAX_OUTPUT_TOKENS = 400

NOT_CONFIGURED_REPLY = (
    "Mera vision brain set nai hoya Sir. .env vich GEMINI_API_KEY paa deyi."
)
FAILED_REPLY = "Vekh nai saki Sir, vision brain ne jawab nai ditta."


def is_configured() -> bool:
    return bool((settings.gemini_api_key or "").strip())


def describe_image(
    image_bytes: bytes,
    question: str,
    *,
    mime_type: str = "image/jpeg",
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    client_factory=httpx.Client,
) -> str:
    """
    Returns Cyber's spoken answer about `image_bytes`, or a plain Punjabi
    error sentence. Never raises: the voice pipeline must always have
    something safe to say (same discipline as
    app/voice/pipeline.py::_build_response).

    `client_factory` exists so tests inject a fake httpx client and never
    touch the network.
    """
    if not image_bytes:
        return "Koi tasveer hi nai mili Sir."

    if not is_configured():
        return NOT_CONFIGURED_REPLY

    try:
        from app.ai.brain import CYBER_PERSONA

        system_instruction = CYBER_PERSONA
    except Exception:  # pragma: no cover - persona is always importable in practice
        system_instruction = ""

    model = (settings.gemini_model or "gemini-3.6-flash").strip()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {
                        "inline_data": {
                            "mime_type": mime_type,
                            "data": base64.b64encode(image_bytes).decode("ascii"),
                        }
                    },
                    {"text": question.strip() or "Eh tasveer vich ki dikh reha?"},
                ],
            }
        ],
        "generationConfig": {"maxOutputTokens": MAX_OUTPUT_TOKENS},
    }
    if system_instruction:
        payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}

    headers = {
        "x-goog-api-key": (settings.gemini_api_key or "").strip(),
        "Content-Type": "application/json",
    }

    started = time.perf_counter()
    try:
        with client_factory(timeout=timeout) as client:
            resp = client.post(url, headers=headers, json=payload)
    except Exception as exc:
        logger.warning("Vision request failed: %s", exc)
        return FAILED_REPLY

    latency = time.perf_counter() - started
    status = getattr(resp, "status_code", 0)
    if status != 200:
        body = (getattr(resp, "text", "") or "")[:300]
        logger.warning("Vision API error %s: %s", status, body)
        return FAILED_REPLY

    try:
        data = resp.json()
        candidates = data.get("candidates", [])
        parts = candidates[0]["content"]["parts"] if candidates else []
        answer = "".join(p.get("text", "") for p in parts).strip()
    except Exception as exc:
        logger.warning("Could not parse vision response: %s", exc)
        return FAILED_REPLY

    logger.info("Vision answer in %.2fs (%d chars).", latency, len(answer))
    return answer or FAILED_REPLY
