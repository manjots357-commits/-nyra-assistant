"""
Phase 2: Unified Multi-Model Provider Architecture for Cyber.

Provides a clean, provider-independent LLM layer for:
- Anthropic Claude
- OpenAI
- Google Gemini
- Future LLM providers

Every provider implements the LLMProvider abstraction and returns
app.core.providers.ProviderResult. Deterministic commands and Phase 1
rules remain completely separated: this layer only handles open-ended
generative queries routed to it by the BrainRouter.
"""
from __future__ import annotations

import os
import time
from abc import ABC, abstractmethod
from typing import Any

import httpx

from app.core.config import settings
from app.core.logging_setup import get_logger
from app.core.providers import ProviderResult

logger = get_logger("ai.providers")


def current_datetime_line(now=None) -> str:
    """One line telling the model the real local date/time. Without it the
    model guessed ("Ajj 20 May aa" on 24 Sept 2026)."""
    from datetime import datetime

    now = now or datetime.now().astimezone()
    tz = now.tzname() or ""
    return (
        "CURRENT DATE AND TIME (user's local clock, always trust this): "
        f"{now.strftime('%A, %d %B %Y, %I:%M %p')} {tz}".strip()
        + ". Use it whenever he asks the date, day, month, year or time."
    )


def with_current_datetime(system_instruction: str) -> str:
    if not system_instruction:
        return system_instruction
    try:
        return f"{system_instruction}\n\n{current_datetime_line()}"
    except Exception:  # never let a clock problem break a reply
        return system_instruction


# --- Gemini latency / reliability helpers ---------------------------------
# Gemini 3.x "flash" models think at a medium level by default, which adds
# several seconds to every spoken reply (real log 2026-09-23 at "low":
# STT 3-6s, replies 2-10s). A voice assistant needs short, fast answers,
# so we ask for the lowest thinking level the model accepts. Gemini 2.5
# flash models use a token budget instead (0 = off). A model that rejects
# a level (HTTP 400) is stepped down automatically, so this can never
# break a working setup.
GEMINI_RETRY_STATUSES = (500, 503)
GEMINI_RETRY_DELAY_SECONDS = 0.8
GEMINI_FALLBACK_MODELS: tuple[str, ...] = ("gemini-2.5-flash", "gemini-2.0-flash")
# google-genai SDK path: short per-attempt timeout (voice must not wait 45s) and a
# cooldown so a model that just 429/503'd is skipped instead of retried every turn.
GEMINI_SDK_TIMEOUT_SECONDS = 10.0  # API rejects deadlines under 10s
GEMINI_COOLDOWN_SECONDS = 60.0
GEMINI_USE_SDK = os.getenv("CYBER_GEMINI_SDK", "1") != "0"
# Primary SDK fallback chain: gemini-3.8-flash immediately backs up
# gemini-3.5-flash-lite before older fallback models are attempted.
GEMINI_SDK_PRIMARY_FALLBACKS: tuple[str, ...] = ("gemini-3.8-flash",)
# gemini-2.5-flash is closed to new API keys; this one answers in ~1s there.
GEMINI_SDK_EXTRA_FALLBACKS: tuple[str, ...] = ("gemini-3.1-flash-lite",)
_gemini_cooldown: dict[str, float] = {}
_genai_clients: dict[str, Any] = {}


def _genai_client(api_key: str):
    """One reused google-genai client per key (keeps the HTTP connection warm)."""
    client = _genai_clients.get(api_key)
    if client is None:
        from google import genai
        client = _genai_clients[api_key] = genai.Client(api_key=api_key)
    return client
GEMINI_MODEL_FALLBACK_STATUSES: tuple[int, ...] = (404, 429, 500, 502, 503, 504)


# Gemini 3.x: try the fastest level first ("minimal" = almost no thinking,
# lowest latency), then "low", then no thinkingConfig at all. The first
# level a model rejects is remembered per model for the life of the
# process, so a rejection costs one extra request once -- not every turn.
GEMINI_3_THINKING_LEVELS = ("minimal", "low")
_gemini_thinking_step: dict[str, int] = {}


def gemini_thinking_config(model: str) -> dict | None:
    name = (model or "").lower()
    if name.startswith("gemini-3"):
        step = _gemini_thinking_step.get(name, 0)
        if step >= len(GEMINI_3_THINKING_LEVELS):
            return None
        return {"thinkingLevel": GEMINI_3_THINKING_LEVELS[step]}
    if name.startswith("gemini-2.5-flash"):
        if _gemini_thinking_step.get(name, 0) >= 1:
            return None
        return {"thinkingBudget": 0}
    return None


def reset_gemini_thinking_memory() -> None:
    _gemini_thinking_step.clear()


def _model_from_url(url: str) -> str:
    try:
        return url.split("/models/", 1)[1].split(":", 1)[0].lower()
    except Exception:
        return ""


def gemini_post(client: httpx.Client, url: str, headers: dict, payload: dict) -> httpx.Response:
    """POST to generateContent with two safety nets:

    - 400 mentioning "thinking" -> step down to the next thinking level
      (or none) and resend; the step-down is remembered per model.
    - 500/503 (model overloaded) -> wait briefly and try exactly once more
      before the caller falls back to another provider.
    """
    resp = client.post(url, headers=headers, json=payload)
    model = _model_from_url(url)
    for _ in range(len(GEMINI_3_THINKING_LEVELS) + 1):
        gen_cfg = payload.get("generationConfig") or {}
        if not (
            resp.status_code == 400
            and "thinkingConfig" in gen_cfg
            and "thinking" in (resp.text or "").lower()
        ):
            break
        if model:
            _gemini_thinking_step[model] = _gemini_thinking_step.get(model, 0) + 1
            next_cfg = gemini_thinking_config(model)
        else:
            next_cfg = None
        logger.info("Gemini rejected thinkingConfig %s; retrying with %s.", gen_cfg.get("thinkingConfig"), next_cfg)
        gen_cfg = {k: v for k, v in gen_cfg.items() if k != "thinkingConfig"}
        if next_cfg:
            gen_cfg["thinkingConfig"] = next_cfg
        payload = {**payload, "generationConfig": gen_cfg}
        resp = client.post(url, headers=headers, json=payload)
    if resp.status_code in GEMINI_RETRY_STATUSES:
        logger.info("Gemini returned %d; retrying once.", resp.status_code)
        time.sleep(GEMINI_RETRY_DELAY_SECONDS)
        resp = client.post(url, headers=headers, json=payload)
    return resp


class LLMProvider(ABC):
    """
    Common abstraction for conversational LLM providers.
    Reuses app.core.providers.ProviderResult for all outcomes.
    """

    def __init__(self, name: str, model: str, timeout: float | None = None) -> None:
        self.name = name
        self.model = model
        self.timeout = timeout if timeout is not None else settings.ai_timeout_seconds

    @abstractmethod
    def is_configured(self) -> bool:
        """True when necessary credentials and configuration exist."""
        raise NotImplementedError

    @abstractmethod
    def generate(
        self,
        prompt: str,
        context: list[dict] | None = None,
        system_instruction: str = "",
        max_tokens: int = 1024,
    ) -> ProviderResult:
        """
        Generate a text response given a prompt and optional conversation history.
        Never raises: network/API errors return ProviderResult(status="ERROR", ...).
        """
        raise NotImplementedError

    def _format_result(
        self,
        status: str,
        message: str,
        latency: float = 0.0,
        usage: dict | None = None,
        error: str = "",
    ) -> ProviderResult:
        data: dict[str, Any] = {
            "provider": self.name,
            "model": self.model,
            "latency_seconds": round(latency, 3),
            "usage": usage or {},
        }
        if error:
            data["error"] = error
        return ProviderResult(status=status, message=message, data=data)


class ClaudeProvider(LLMProvider):
    """
    Anthropic Claude adapter via Messages API.
    """

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
    ) -> None:
        super().__init__(
            name="claude",
            model=model or settings.claude_model or "claude-3-5-sonnet-20241022",
            timeout=timeout,
        )
        self.api_key = (api_key if api_key is not None else settings.anthropic_api_key).strip()

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def generate(
        self,
        prompt: str,
        context: list[dict] | None = None,
        system_instruction: str = "",
        max_tokens: int = 1024,
    ) -> ProviderResult:
        if not self.is_configured():
            return self._format_result(
                status="PROVIDER_NOT_CONFIGURED",
                message="Anthropic Claude is not configured. Set ANTHROPIC_API_KEY in .env.",
            )

        messages: list[dict] = []
        if context:
            for turn in context:
                role = "assistant" if turn.get("role") in ("cyber", "assistant") else "user"
                content = (turn.get("text") or turn.get("content") or "").strip()
                if content:
                    messages.append({"role": role, "content": content})

        # Append current prompt if not already the last message
        prompt_str = prompt.strip()
        if prompt_str and (not messages or messages[-1]["content"] != prompt_str):
            messages.append({"role": "user", "content": prompt_str})

        if not messages:
            return self._format_result(
                status="ERROR",
                message="Empty prompt and conversation context.",
            )

        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "messages": messages,
        }
        if system_instruction:
            payload["system"] = system_instruction

        start_time = time.perf_counter()
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(
                    "https://api.anthropic.com/v1/messages",
                    headers=headers,
                    json=payload,
                )
            latency = time.perf_counter() - start_time

            if resp.status_code != 200:
                err_text = resp.text[:300]
                logger.warning("Claude API error %d: %s", resp.status_code, err_text)
                return self._format_result(
                    status="ERROR",
                    message=f"Claude request failed (status {resp.status_code}).",
                    latency=latency,
                    error=err_text,
                )

            data = resp.json()
            content_blocks = data.get("content", [])
            reply_text = "".join(
                b.get("text", "") for b in content_blocks if b.get("type") == "text"
            ).strip()

            raw_usage = data.get("usage", {})
            usage = {
                "prompt_tokens": raw_usage.get("input_tokens", 0),
                "completion_tokens": raw_usage.get("output_tokens", 0),
                "total_tokens": raw_usage.get("input_tokens", 0) + raw_usage.get("output_tokens", 0),
            }

            return self._format_result(
                status="SUCCESS",
                message=reply_text,
                latency=latency,
                usage=usage,
            )

        except httpx.TimeoutException:
            latency = time.perf_counter() - start_time
            logger.warning("Claude API call timed out after %.2fs", latency)
            return self._format_result(
                status="ERROR",
                message="Claude request timed out.",
                latency=latency,
                error="TimeoutException",
            )
        except Exception as exc:
            latency = time.perf_counter() - start_time
            logger.warning("Claude API network error: %s", exc)
            return self._format_result(
                status="ERROR",
                message="Could not reach Claude API.",
                latency=latency,
                error=str(exc),
            )


class OpenAIProvider(LLMProvider):
    """
    OpenAI adapter via Chat Completions API.
    """

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
    ) -> None:
        super().__init__(
            name="openai",
            model=model or settings.openai_model or "gpt-4o",
            timeout=timeout,
        )
        self.api_key = (api_key if api_key is not None else settings.openai_api_key).strip()

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def generate(
        self,
        prompt: str,
        context: list[dict] | None = None,
        system_instruction: str = "",
        max_tokens: int = 1024,
    ) -> ProviderResult:
        if not self.is_configured():
            return self._format_result(
                status="PROVIDER_NOT_CONFIGURED",
                message="OpenAI is not configured. Set OPENAI_API_KEY in .env.",
            )

        messages: list[dict] = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})

        if context:
            for turn in context:
                role = "assistant" if turn.get("role") in ("cyber", "assistant") else "user"
                content = (turn.get("text") or turn.get("content") or "").strip()
                if content:
                    messages.append({"role": role, "content": content})

        prompt_str = prompt.strip()
        if prompt_str and (not messages or messages[-1]["content"] != prompt_str):
            messages.append({"role": "user", "content": prompt_str})

        if not messages:
            return self._format_result(
                status="ERROR",
                message="Empty prompt and conversation context.",
            )

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "max_tokens": max_tokens,
            "messages": messages,
        }

        start_time = time.perf_counter()
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers=headers,
                    json=payload,
                )
            latency = time.perf_counter() - start_time

            if resp.status_code != 200:
                err_text = resp.text[:300]
                logger.warning("OpenAI API error %d: %s", resp.status_code, err_text)
                return self._format_result(
                    status="ERROR",
                    message=f"OpenAI request failed (status {resp.status_code}).",
                    latency=latency,
                    error=err_text,
                )

            data = resp.json()
            choices = data.get("choices", [])
            reply_text = ""
            if choices and "message" in choices[0]:
                reply_text = (choices[0]["message"].get("content") or "").strip()

            raw_usage = data.get("usage", {})
            usage = {
                "prompt_tokens": raw_usage.get("prompt_tokens", 0),
                "completion_tokens": raw_usage.get("completion_tokens", 0),
                "total_tokens": raw_usage.get("total_tokens", 0),
            }

            return self._format_result(
                status="SUCCESS",
                message=reply_text,
                latency=latency,
                usage=usage,
            )

        except httpx.TimeoutException:
            latency = time.perf_counter() - start_time
            logger.warning("OpenAI API call timed out after %.2fs", latency)
            return self._format_result(
                status="ERROR",
                message="OpenAI request timed out.",
                latency=latency,
                error="TimeoutException",
            )
        except Exception as exc:
            latency = time.perf_counter() - start_time
            logger.warning("OpenAI API network error: %s", exc)
            return self._format_result(
                status="ERROR",
                message="Could not reach OpenAI API.",
                latency=latency,
                error=str(exc),
            )


class GeminiProvider(LLMProvider):
    """
    Google Gemini adapter via GenerateContent API with automatic model fallback
    (e.g. gemini-3.6-flash -> gemini-2.5-flash -> gemini-2.0-flash) on 503, 429,
    404, or network/timeout errors.
    """

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
        fallback_models: tuple[str, ...] | list[str] | None = None,
    ) -> None:
        super().__init__(
            name="gemini",
            model=model or settings.gemini_model or "gemini-3.5-flash-lite",
            timeout=timeout,
        )
        self.api_key = (api_key if api_key is not None else settings.gemini_api_key).strip()
        self.fallback_models = list(
            fallback_models if fallback_models is not None else GEMINI_FALLBACK_MODELS
        )

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _candidate_models(self) -> list[str]:
        candidates: list[str] = [self.model]
        for fb in self.fallback_models:
            if fb and fb.lower() != self.model.lower() and fb not in candidates:
                candidates.append(fb)
        return candidates

    def generate(
        self,
        prompt: str,
        context: list[dict] | None = None,
        system_instruction: str = "",
        max_tokens: int = 1024,
    ) -> ProviderResult:
        """Official google-genai SDK path (reused client, per-model cooldown,
        no-thinking config). Falls back to the legacy REST path if the SDK
        isn't installed."""
        if not self.is_configured():
            return self._format_result(
                status="PROVIDER_NOT_CONFIGURED",
                message="Google Gemini is not configured. Set GEMINI_API_KEY in .env.",
            )
        try:
            if not GEMINI_USE_SDK:
                raise ImportError("SDK disabled")
            from google import genai
            from google.genai import types as gtypes
        except ImportError:
            return self._generate_rest(prompt, context, system_instruction, max_tokens)

        contents: list[dict] = []
        for turn in context or []:
            role = "model" if turn.get("role") in ("cyber", "assistant", "model") else "user"
            text = (turn.get("text") or turn.get("content") or "").strip()
            if text:
                contents.append({"role": role, "parts": [{"text": text}]})
        if prompt.strip():
            contents.append({"role": "user", "parts": [{"text": prompt.strip()}]})
        if not contents:
            return self._format_result(status="ERROR", message="Empty prompt and conversation context.")

        client = _genai_client(self.api_key)
        start = time.perf_counter()
        ordered_sdk = [
            self.model,
            *GEMINI_SDK_PRIMARY_FALLBACKS,
            *self.fallback_models,
            *GEMINI_SDK_EXTRA_FALLBACKS,
        ]
        models: list[str] = []
        for m in ordered_sdk:
            if m and m not in models:
                models.append(m)
        now = time.monotonic()
        live = [m for m in models if _gemini_cooldown.get(m, 0) <= now] or models
        last: ProviderResult | None = None

        for idx, model in enumerate(live):
            remaining = self.timeout - (time.perf_counter() - start)
            if idx > 0 and remaining < 1.0:
                break
            name = model.lower()
            cfg: dict[str, Any] = {"max_output_tokens": max_tokens}
            if system_instruction:
                cfg["system_instruction"] = system_instruction
            if name.startswith("gemini-2.5-flash"):
                cfg["thinking_config"] = gtypes.ThinkingConfig(thinking_budget=0)
            elif name.startswith("gemini-3"):
                cfg["thinking_config"] = gtypes.ThinkingConfig(thinking_level="minimal")
            attempt_timeout = max(10.0, min(remaining, GEMINI_SDK_TIMEOUT_SECONDS))
            try:
                resp = client.models.generate_content(
                    model=model,
                    contents=contents,
                    config=gtypes.GenerateContentConfig(
                        http_options=gtypes.HttpOptions(timeout=int(attempt_timeout * 1000)),
                        **cfg,
                    ),
                )
                latency = time.perf_counter() - start
                um = getattr(resp, "usage_metadata", None)
                usage = {
                    "prompt_tokens": getattr(um, "prompt_token_count", 0) or 0,
                    "completion_tokens": getattr(um, "candidates_token_count", 0) or 0,
                    "total_tokens": getattr(um, "total_token_count", 0) or 0,
                }
                logger.info("Gemini SDK (%s) reply in %.2fs", model, latency)
                res = self._format_result(
                    status="SUCCESS", message=(resp.text or "").strip(), latency=latency, usage=usage
                )
                if res.data:
                    res.data["model"] = model
                return res
            except Exception as exc:
                code = getattr(exc, "code", None)
                latency = time.perf_counter() - start
                if code == 404:
                    _gemini_cooldown[model] = time.monotonic() + 3600
                elif code in (429, 500, 502, 503, 504) or code is None:
                    _gemini_cooldown[model] = time.monotonic() + GEMINI_COOLDOWN_SECONDS
                logger.warning("Gemini SDK (%s) failed (%s): %s", model, code, str(exc)[:200])
                last = self._format_result(
                    status="ERROR",
                    message=f"Gemini request failed ({code or 'network'}).",
                    latency=latency,
                    error=str(exc)[:300],
                )
                if last.data:
                    last.data["model"] = model
                if code in (400, 401, 403):  # key/request problem: other models won't help
                    return last
        return last or self._format_result(status="ERROR", message="Could not reach Gemini API.")

    def _generate_rest(
        self,
        prompt: str,
        context: list[dict] | None = None,
        system_instruction: str = "",
        max_tokens: int = 1024,
    ) -> ProviderResult:
        """Legacy raw-REST path, kept as a fallback when google-genai is missing."""
        contents: list[dict] = []
        if context:
            for turn in context:
                role = "model" if turn.get("role") in ("cyber", "assistant", "model") else "user"
                content = (turn.get("text") or turn.get("content") or "").strip()
                if content:
                    contents.append({"role": role, "parts": [{"text": content}]})

        prompt_str = prompt.strip()
        if prompt_str:
            contents.append({"role": "user", "parts": [{"text": prompt_str}]})

        if not contents:
            return self._format_result(
                status="ERROR",
                message="Empty prompt and conversation context.",
            )

        headers = {
            "x-goog-api-key": self.api_key,
            "Content-Type": "application/json",
        }

        candidate_models = self._candidate_models()
        start_time = time.perf_counter()
        last_error_result: ProviderResult | None = None

        for idx, current_model in enumerate(candidate_models):
            has_next = idx < len(candidate_models) - 1
            payload: dict[str, Any] = {
                "contents": contents,
                "generationConfig": {
                    "maxOutputTokens": max_tokens,
                },
            }
            thinking = gemini_thinking_config(current_model)
            if thinking:
                payload["generationConfig"]["thinkingConfig"] = thinking
            if system_instruction:
                payload["systemInstruction"] = {
                    "parts": [{"text": system_instruction}]
                }

            url = f"https://generativelanguage.googleapis.com/v1beta/models/{current_model}:generateContent"

            # One overall deadline for the whole fallback chain: a slow/failing
            # Gemini must not cost AI_TIMEOUT_SECONDS once PER model before
            # Cyber falls back to her local reply.
            remaining = self.timeout - (time.perf_counter() - start_time)
            if idx > 0 and remaining < 1.0:
                logger.info("Gemini fallback chain out of time budget (%.1fs); giving up.", self.timeout)
                break

            try:
                with httpx.Client(timeout=max(1.0, remaining)) as client:
                    resp = gemini_post(client, url, headers, payload)
                latency = time.perf_counter() - start_time

                if resp.status_code != 200:
                    err_text = (resp.text or "")[:300]
                    logger.warning("Gemini API (%s) error %d: %s", current_model, resp.status_code, err_text)
                    last_error_result = self._format_result(
                        status="ERROR",
                        message=f"Gemini request failed (status {resp.status_code}).",
                        latency=latency,
                        error=err_text,
                    )
                    if last_error_result.data:
                        last_error_result.data["model"] = current_model
                    if resp.status_code in GEMINI_MODEL_FALLBACK_STATUSES and has_next:
                        logger.info(
                            "Gemini model %s returned %d; automatically retrying with fallback model %s.",
                            current_model,
                            resp.status_code,
                            candidate_models[idx + 1],
                        )
                        continue
                    return last_error_result

                data = resp.json()
                candidates = data.get("candidates", [])
                reply_text = ""
                if candidates and "content" in candidates[0]:
                    parts = candidates[0]["content"].get("parts", [])
                    reply_text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()

                raw_usage = data.get("usageMetadata", {})
                usage = {
                    "prompt_tokens": raw_usage.get("promptTokenCount", 0),
                    "completion_tokens": raw_usage.get("candidatesTokenCount", 0),
                    "total_tokens": raw_usage.get("totalTokenCount", 0),
                }

                logger.info("Gemini (%s) reply received in %.2fs", current_model, latency)
                res = self._format_result(
                    status="SUCCESS",
                    message=reply_text,
                    latency=latency,
                    usage=usage,
                )
                if res.data:
                    res.data["model"] = current_model
                return res

            except httpx.TimeoutException:
                latency = time.perf_counter() - start_time
                logger.warning("Gemini (%s) API call timed out after %.2fs", current_model, latency)
                last_error_result = self._format_result(
                    status="ERROR",
                    message="Gemini request timed out.",
                    latency=latency,
                    error="TimeoutException",
                )
                if last_error_result.data:
                    last_error_result.data["model"] = current_model
                if has_next:
                    logger.info(
                        "Gemini model %s timed out; automatically retrying with fallback model %s.",
                        current_model,
                        candidate_models[idx + 1],
                    )
                    continue
                return last_error_result
            except Exception as exc:
                latency = time.perf_counter() - start_time
                logger.warning("Gemini (%s) API network error: %s", current_model, exc)
                last_error_result = self._format_result(
                    status="ERROR",
                    message="Could not reach Gemini API.",
                    latency=latency,
                    error=str(exc),
                )
                if last_error_result.data:
                    last_error_result.data["model"] = current_model
                if has_next:
                    logger.info(
                        "Gemini model %s network error; automatically retrying with fallback model %s.",
                        current_model,
                        candidate_models[idx + 1],
                    )
                    continue
                return last_error_result

        return last_error_result or self._format_result(
            status="ERROR",
            message="Could not reach Gemini API.",
        )


class ProviderManager:
    """
    Manages registration, health tracking, cooldown, and fallback across
    multiple conversational LLM providers.
    """

    COOLDOWN_DURATION: float = 60.0
    MAX_CONSECUTIVE_FAILURES: int = 3

    def __init__(
        self,
        cooldown_duration: float = 60.0,
        max_consecutive_failures: int = 3,
        **kwargs,
    ) -> None:
        self.cooldown_duration = kwargs.get("cooldown_seconds", cooldown_duration)
        self.max_consecutive_failures = kwargs.get("failure_threshold", max_consecutive_failures)
        self._providers: dict[str, LLMProvider] = {}
        self._failure_counts: dict[str, int] = {}
        self._cooldown_until: dict[str, float] = {}

    def register_provider(self, provider: LLMProvider) -> None:
        self._providers[provider.name.lower()] = provider
        if provider.name.lower() not in self._failure_counts:
            self._failure_counts[provider.name.lower()] = 0
            self._cooldown_until[provider.name.lower()] = 0.0

    def get_provider(self, name: str) -> LLMProvider | None:
        return self._providers.get(name.lower())

    def is_in_cooldown(self, name: str) -> bool:
        name = name.lower()
        until = self._cooldown_until.get(name, 0.0)
        return time.time() < until

    def cooldown_remaining(self, name: str) -> float:
        name = name.lower()
        until = self._cooldown_until.get(name, 0.0)
        return max(0.0, until - time.time())

    def record_failure(self, name: str, is_fatal: bool = False) -> None:
        name = name.lower()
        count = self._failure_counts.get(name, 0) + 1
        self._failure_counts[name] = count
        if is_fatal or count >= self.max_consecutive_failures:
            cooldown_time = 300.0 if is_fatal else self.cooldown_duration
            self._cooldown_until[name] = time.time() + cooldown_time
            logger.warning(
                "Provider %s entered cooldown for %.0fs (fatal=%s, consecutive=%d).",
                name,
                cooldown_time,
                is_fatal,
                count,
            )

    def record_success(self, name: str) -> None:
        name = name.lower()
        self._failure_counts[name] = 0
        self._cooldown_until[name] = 0.0

    def generate_with_fallback(
        self,
        prompt: str,
        context: list[dict] | None = None,
        order: list[str] | None = None,
        system_instruction: str = "",
        max_tokens: int = 1024,
    ) -> ProviderResult:
        """
        Executes generate() along the candidate provider order, falling back
        safely if a provider encounters an error.
        """
        system_instruction = with_current_datetime(system_instruction)
        candidate_names = order or [
            p.strip().lower()
            for p in settings.cyber_default_provider_order.split(",")
            if p.strip()
        ]

        configured_candidates = [
            name
            for name in candidate_names
            if name in self._providers and self._providers[name].is_configured()
        ]

        if not configured_candidates:
            # None configured
            return ProviderResult(
                status="PROVIDER_NOT_CONFIGURED",
                message=(
                    "No AI provider is connected yet. Set ANTHROPIC_API_KEY, "
                    "OPENAI_API_KEY, or GEMINI_API_KEY in .env to enable open-ended conversation."
                ),
                data={"candidate_order": candidate_names},
            )

        # Separate available from cooldown
        active_candidates = [
            name for name in configured_candidates if not self.is_in_cooldown(name)
        ]

        # If all configured are in cooldown, try the one whose cooldown expires soonest
        if not active_candidates:
            logger.info("All configured providers in cooldown; trying primary anyway.")
            active_candidates = configured_candidates

        last_error_result: ProviderResult | None = None

        for name in active_candidates:
            provider = self._providers[name]
            logger.info("Attempting generative turn via provider: %s (%s)", name, provider.model)
            result = provider.generate(
                prompt=prompt,
                context=context,
                system_instruction=system_instruction,
                max_tokens=max_tokens,
            )
            if result.ok:
                self.record_success(name)
                return result

            err_msg = ""
            if result.data and isinstance(result.data, dict):
                err_msg = str(result.data.get("error", ""))
            err_msg = (err_msg + " " + (result.message or "")).lower()
            is_fatal = any(
                phrase in err_msg
                for phrase in (
                    "status 401",
                    "status 403",
                    "authentication_error",
                    "invalid x-api-key",
                    "credit_balance_exhausted",
                    "insufficient_quota",
                )
            )

            self.record_failure(name, is_fatal=is_fatal)
            last_error_result = result
            logger.warning(
                "Provider %s returned %s: %s; falling back to next provider.",
                name,
                result.status,
                result.message,
            )

        return last_error_result or ProviderResult(
            status="ERROR",
            message="All configured AI providers failed to generate a response.",
        )

    def get_status(self) -> dict[str, Any]:
        """
        Exposes safe internal provider status for HUD / diagnostics without credentials.
        """
        provider_info: dict[str, Any] = {}
        for name, p in self._providers.items():
            in_cooldown = self.is_in_cooldown(name)
            provider_info[name] = {
                "name": p.name,
                "model": p.model,
                "configured": p.is_configured(),
                "failures": self._failure_counts.get(name, 0),
                "in_cooldown": in_cooldown,
                "cooldown_remaining_seconds": round(self.cooldown_remaining(name), 1),
            }

        active_configured = [name for name, p in self._providers.items() if p.is_configured()]

        return {
            "configured_providers": active_configured,
            "default_order": [
                p.strip().lower()
                for p in settings.cyber_default_provider_order.split(",")
                if p.strip()
            ],
            "providers": provider_info,
        }


def create_default_provider_manager() -> ProviderManager:
    """Instantiates and registers standard Cyber multi-model providers."""
    manager = ProviderManager()
    manager.register_provider(ClaudeProvider())
    manager.register_provider(OpenAIProvider())
    manager.register_provider(GeminiProvider())
    return manager
