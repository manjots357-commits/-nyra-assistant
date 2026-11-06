"""
Tests for Zero Provider Error Fallback & Gemini Multi-Model Auto-Fallback:
1. GeminiProvider automatically retries gemini-2.5-flash and gemini-2.0-flash
   when the primary model (gemini-3.6-flash) returns 503, 429, 404, or a
   network/timeout error.
2. BrainRouter, build_conversational_reply, and execute_command NEVER return
   'Main haje AI provider naal connect nahi kar sakdi' (or any provider error
   string) when cloud providers fail, routing instead to the rich local
   Gurmukhi Punjabi brain in app/ai/brain.py.
"""
from __future__ import annotations

import re
from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.ai.brain import (
    FORBIDDEN_PROVIDER_ERROR_SNIPPETS,
    BrainRouter,
    build_local_punjabi_brain_reply,
    is_provider_error_message,
)
from app.ai.conversation import (
    BrainConversationAIProvider,
    ConversationSession,
    build_conversational_reply,
    reset_conversation_session,
)
from app.ai.orchestrator import execute_command
from app.ai.providers import (
    GEMINI_FALLBACK_MODELS,
    GeminiProvider,
    LLMProvider,
    ProviderManager,
)
from app.core.providers import ProviderResult

GURMUKHI_RE = re.compile(r"[\u0A00-\u0A7F]")


class _MockHTTPResponse:
    def __init__(self, status_code: int, text: str = "", json_data: dict | None = None):
        self.status_code = status_code
        self.text = text
        self._json = json_data or {}

    def json(self) -> dict:
        return self._json


def _gemini_ok_response(reply_text: str) -> _MockHTTPResponse:
    return _MockHTTPResponse(
        status_code=200,
        json_data={
            "candidates": [
                {"content": {"parts": [{"text": reply_text}]}}
            ],
            "usageMetadata": {
                "promptTokenCount": 10,
                "candidatesTokenCount": 12,
                "totalTokenCount": 22,
            },
        },
    )


# =====================================================================
# 1. Gemini Model Auto-Fallback Tests (app/ai/providers.py)
# =====================================================================


def test_gemini_fallback_models_constant_includes_2_5_and_2_0_flash():
    assert "gemini-2.5-flash" in GEMINI_FALLBACK_MODELS
    assert "gemini-2.0-flash" in GEMINI_FALLBACK_MODELS
    provider = GeminiProvider(api_key="test-key", model="gemini-3.6-flash")
    assert provider._candidate_models() == [
        "gemini-3.6-flash",
        "gemini-2.5-flash",
        "gemini-2.0-flash",
    ]


@pytest.mark.parametrize("error_status", [503, 429, 404])
@patch("app.ai.providers.time.sleep", lambda s: None)
@patch("httpx.Client")
def test_gemini_provider_retries_fallback_models_on_503_429_404(mock_client_cls, error_status):
    mock_client = MagicMock()
    mock_client_cls.return_value.__enter__.return_value = mock_client

    called_urls: list[str] = []

    def _side_effect(url: str, headers: dict | None = None, json: dict | None = None):
        called_urls.append(url)
        if "gemini-3.6-flash" in url:
            return _MockHTTPResponse(status_code=error_status, text=f"HTTP {error_status} error")
        if "gemini-2.5-flash" in url and error_status == 503:
            # Make 2.5-flash also fail on 503 to verify it reaches gemini-2.0-flash
            return _MockHTTPResponse(status_code=503, text="Model overloaded")
        return _gemini_ok_response("ਸਤਿ ਸ਼੍ਰੀ ਅਕਾਲ ਮਨਜੋਤ ਸਿੰਘ ਜੀ!")

    mock_client.post.side_effect = _side_effect

    provider = GeminiProvider(api_key="test-gemini-key", model="gemini-3.6-flash")
    res = provider.generate("Sat Sri Akal NYRA")

    assert res.ok is True
    assert res.status == "SUCCESS"
    assert "ਮਨਜੋਤ" in res.message
    assert any("gemini-3.6-flash" in u for u in called_urls)
    if error_status == 503:
        assert any("gemini-2.5-flash" in u for u in called_urls)
        assert any("gemini-2.0-flash" in u for u in called_urls)
        assert res.data["model"] == "gemini-2.0-flash"
    else:
        assert any("gemini-2.5-flash" in u for u in called_urls)
        assert res.data["model"] == "gemini-2.5-flash"


@patch("httpx.Client")
def test_gemini_provider_retries_fallback_models_on_network_error(mock_client_cls):
    mock_client = MagicMock()
    mock_client_cls.return_value.__enter__.return_value = mock_client

    called_urls: list[str] = []

    def _side_effect(url: str, headers: dict | None = None, json: dict | None = None):
        called_urls.append(url)
        if "gemini-3.6-flash" in url:
            raise httpx.ConnectError("Connection reset by peer")
        if "gemini-2.5-flash" in url:
            raise httpx.TimeoutException("Read timed out")
        return _gemini_ok_response("ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ, ਮੈਂ ਹਾਜ਼ਰ ਹਾਂ।")

    mock_client.post.side_effect = _side_effect

    provider = GeminiProvider(api_key="test-gemini-key", model="gemini-3.6-flash")
    res = provider.generate("Ki haal aa?")

    assert res.ok is True
    assert res.status == "SUCCESS"
    assert res.data["model"] == "gemini-2.0-flash"
    assert len(called_urls) == 3


# =====================================================================
# 2. Intelligent Local Gurmukhi Punjabi Brain Tests (app/ai/brain.py)
# =====================================================================


class _AlwaysFailingProvider(LLMProvider):
    def __init__(self, name: str, error_msg: str = "Main haje AI provider naal connect nahi kar sakdi aa"):
        super().__init__(name=name, model=f"{name}-broken")
        self.error_msg = error_msg

    def is_configured(self) -> bool:
        return True

    def generate(self, prompt: str, context=None, system_instruction: str = "", max_tokens: int = 1024) -> ProviderResult:
        return ProviderResult(status="ERROR", message=self.error_msg, data={"provider": self.name})


class _HallucinatedRefusalProvider(LLMProvider):
    """Simulates a cloud provider returning the forbidden error sentence as a 200 OK reply."""

    def __init__(self, name: str = "gemini"):
        super().__init__(name=name, model="gemini-3.6-flash")

    def is_configured(self) -> bool:
        return True

    def generate(self, prompt: str, context=None, system_instruction: str = "", max_tokens: int = 1024) -> ProviderResult:
        return ProviderResult(
            status="SUCCESS",
            message="Main haje AI provider naal connect nahi kar sakdi aa.",
            data={"provider": self.name},
        )


@pytest.mark.parametrize(
    "query,expected_keywords",
    [
        (
            "Manjot Singh Param baare dasso",
            ["ਮਨਜੋਤ ਸਿੰਘ", "ਪਰਮ", "cybersingh.in"],
        ),
        (
            "Cyber Singh bare ki pata hai?",
            ["ਸਾਈਬਰ ਸਿੰਘ", "https://cybersingh.in", "@cyber_singh.official"],
        ),
        (
            "AI Social Media Agent Team ch kinne agents te playbooks ne?",
            ["/social-agent", "9", "8", "27"],
        ),
        (
            "Mere connected social media accounts dasso",
            ["https://cybersingh.in", "@cyber_singh.official", "ਯੂਟਿਊਬ", "ਫੇਸਬੁੱਕ"],
        ),
        (
            "Ajj da daily plan te viral video hook dasso",
            ["ਮਨਜੋਤ ਸਿੰਘ", "/social-agent", "9"],
        ),
        (
            "Duniya di sab ton sohni cheez ki hai?",
            ["ਮਨਜੋਤ ਸਿੰਘ", "ਸਾਈਬਰ ਸਿੰਘ", "/social-agent"],
        ),
    ],
)
def test_brain_router_never_returns_provider_error_when_all_cloud_providers_fail(query, expected_keywords):
    mgr = ProviderManager()
    mgr.register_provider(_AlwaysFailingProvider("gemini"))
    mgr.register_provider(_AlwaysFailingProvider("openai"))
    mgr.register_provider(_AlwaysFailingProvider("claude"))
    router = BrainRouter(provider_manager=mgr)

    res = router.generate(query)

    assert res.ok is True
    assert res.status == "SUCCESS"
    assert GURMUKHI_RE.search(res.message), f"Expected Gurmukhi script in reply: {res.message!r}"
    assert not is_provider_error_message(res.message)
    for snippet in FORBIDDEN_PROVIDER_ERROR_SNIPPETS:
        assert snippet not in res.message.lower()
    for kw in expected_keywords:
        assert kw in res.message, f"Expected {kw!r} in {res.message!r}"


def test_brain_router_intercepts_hallucinated_connect_nahi_kar_sakdi_reply():
    mgr = ProviderManager()
    mgr.register_provider(_HallucinatedRefusalProvider("gemini"))
    router = BrainRouter(provider_manager=mgr)

    res = router.generate("Manjot Singh te Cyber Singh baare dasso")

    assert res.ok is True
    assert "connect nahi kar sakdi" not in res.message.lower()
    assert "ਕਨੈਕਟ ਨਹੀਂ ਕਰ ਸਕਦੀ" not in res.message
    assert GURMUKHI_RE.search(res.message)
    assert "ਮਨਜੋਤ ਸਿੰਘ" in res.message


def test_build_conversational_reply_and_orchestrator_never_return_error_string_on_cloud_failure(monkeypatch):
    reset_conversation_session()
    session = ConversationSession()

    mgr = ProviderManager()
    mgr.register_provider(_AlwaysFailingProvider("gemini"))
    router = BrainRouter(provider_manager=mgr)

    monkeypatch.setattr(
        "app.ai.conversation.get_conversation_ai_provider",
        lambda: BrainConversationAIProvider(router=router),
    )

    prompts = [
        "Manjot Singh Param kaun hai?",
        "Cyber Singh website te instagram ki hai?",
        "Social media agent team de 9 agents te 8 playbooks bare dasso",
        "Mere saare social media accounts bare dasso",
        "Ajj assi ki nava content banaiye?",
    ]

    for p in prompts:
        reply = build_conversational_reply(p, session=session)
        assert reply and GURMUKHI_RE.search(reply), f"Expected Gurmukhi reply for {p!r}, got {reply!r}"
        assert not is_provider_error_message(reply)
        assert "connect nahi kar sakdi" not in reply.lower()

        cmd_res = execute_command(p, speak=False)
        assert cmd_res.ok is True
        assert GURMUKHI_RE.search(cmd_res.response)
        assert not is_provider_error_message(cmd_res.response)


def test_direct_local_punjabi_brain_responder_covers_all_core_domains():
    r_param = build_local_punjabi_brain_reply("Tell me about Manjot Singh Param")
    assert "ਮਨਜੋਤ ਸਿੰਘ" in r_param and "ਪਰਮ" in r_param

    r_cyber = build_local_punjabi_brain_reply("Tell me about Cyber Singh")
    assert "https://cybersingh.in" in r_cyber and "@cyber_singh.official" in r_cyber

    r_team = build_local_punjabi_brain_reply("Tell me about the AI Social Media Agent Team")
    assert "/social-agent" in r_team and "9" in r_team and "8" in r_team and "27" in r_team
