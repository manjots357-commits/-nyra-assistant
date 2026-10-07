"""
NYRA Phase 2 Test Suite: AI Brain / Multi-Model Layer
Tests provider contracts, Claude, OpenAI, Gemini adapters, fallback routing,
failure tracking and cooldown, task routing, conversation integration,
command priority preservation, and HUD diagnostics.
"""

import dataclasses
import time
from unittest.mock import MagicMock, patch

import pytest
from starlette.testclient import TestClient

from app.ai.brain import BrainRouter, get_brain_router, reset_brain_router
from app.ai.conversation import (
    BrainConversationAIProvider,
    ConversationIntent,
    ConversationSession,
    ConversationTurn,
    NullConversationAIProvider,
    build_conversational_reply,
    classify_intent,
    get_conversation_ai_provider,
)
from app.ai.orchestrator import find_command
from app.ai.providers import (
    ClaudeProvider,
    GeminiProvider,
    LLMProvider,
    OpenAIProvider,
    ProviderManager,
    create_default_provider_manager,
)
from app.core.config import Settings, settings
from app.core.providers import ProviderResult
from app.dashboard.server import app


# ---------------------------------------------------------------------------
# 1. Config and Redaction Tests
# ---------------------------------------------------------------------------


def test_settings_contains_phase2_provider_fields():
    assert hasattr(settings, "anthropic_api_key")
    assert hasattr(settings, "openai_api_key")
    assert hasattr(settings, "gemini_api_key")
    assert hasattr(settings, "nyra_default_provider_order")
    assert hasattr(settings, "claude_model")
    assert hasattr(settings, "openai_model")
    assert hasattr(settings, "gemini_model")
    assert hasattr(settings, "ai_timeout_seconds")


def test_settings_redacted_snapshot_masks_all_provider_keys():
    s = Settings(
        anthropic_api_key="sk-ant-api03-1234567890abcdef",
        openai_api_key="sk-proj-1234567890abcdef",
        gemini_api_key="AIzaSyA1234567890abcdef",
    )
    redacted = s.redacted()
    assert "sk-ant" not in redacted["anthropic_api_key"]
    assert "1234567890" not in redacted["anthropic_api_key"]
    assert redacted["anthropic_api_key"] == "SET"

    assert "sk-proj" not in redacted["openai_api_key"]
    assert "1234567890" not in redacted["openai_api_key"]
    assert redacted["openai_api_key"] == "SET"

    assert "AIza" not in redacted["gemini_api_key"]
    assert "1234567890" not in redacted["gemini_api_key"]
    assert redacted["gemini_api_key"] == "SET"


# ---------------------------------------------------------------------------
# 2. Individual Provider Contract and Mocked Execution Tests
# ---------------------------------------------------------------------------


class MockResponse:
    def __init__(self, status_code: int, json_data: dict | None = None, text: str = ""):
        self.status_code = status_code
        self._json_data = json_data or {}
        self.text = text or ""

    def json(self):
        return self._json_data


def test_provider_is_configured_check():
    claude = ClaudeProvider(api_key="")
    assert not claude.is_configured()
    claude_configured = ClaudeProvider(api_key="test-key")
    assert claude_configured.is_configured()

    openai = OpenAIProvider(api_key="  ")
    assert not openai.is_configured()
    openai_configured = OpenAIProvider(api_key="test-key")
    assert openai_configured.is_configured()

    gemini = GeminiProvider(api_key="")
    assert not gemini.is_configured()
    gemini_configured = GeminiProvider(api_key="test-key")
    assert gemini_configured.is_configured()


def test_unconfigured_provider_returns_safe_error():
    claude = ClaudeProvider(api_key="")
    res = claude.generate("Hello")
    assert res.ok is False
    assert res.status == "PROVIDER_NOT_CONFIGURED"


@patch("httpx.Client")
def test_claude_provider_successful_generation(mock_client_class):
    mock_client = MagicMock()
    mock_client_class.return_value.__enter__.return_value = mock_client
    mock_client.post.return_value = MockResponse(
        status_code=200,
        json_data={
            "content": [{"type": "text", "text": "Hello from Claude!"}],
            "model": "claude-3-5-sonnet-20241022",
            "usage": {"input_tokens": 15, "output_tokens": 8},
        },
    )

    provider = ClaudeProvider(api_key="sk-ant-test")
    res = provider.generate("How are you?", context=[{"role": "user", "content": "Hi"}], system_instruction="Be brief.")
    assert res.ok is True
    assert res.status == "SUCCESS"
    assert res.message == "Hello from Claude!"
    assert res.data["provider"] == "claude"
    assert res.data["usage"]["prompt_tokens"] == 15
    assert res.data["usage"]["completion_tokens"] == 8

    # Verify Anthropic payload structure
    call_args = mock_client.post.call_args
    assert call_args is not None
    payload = call_args.kwargs["json"]
    assert payload["system"] == "Be brief."
    assert payload["messages"][-1]["content"] == "How are you?"


@patch("httpx.Client")
def test_openai_provider_successful_generation(mock_client_class):
    mock_client = MagicMock()
    mock_client_class.return_value.__enter__.return_value = mock_client
    mock_client.post.return_value = MockResponse(
        status_code=200,
        json_data={
            "choices": [{"message": {"content": "Hello from OpenAI!"}}],
            "model": "gpt-4o",
            "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
        },
    )

    provider = OpenAIProvider(api_key="sk-test")
    res = provider.generate("Tell me a fact", system_instruction="Be witty.")
    assert res.ok is True
    assert res.status == "SUCCESS"
    assert res.message == "Hello from OpenAI!"
    assert res.data["provider"] == "openai"
    assert res.data["usage"]["total_tokens"] == 30

    # Verify OpenAI payload structure
    call_args = mock_client.post.call_args
    assert call_args is not None
    payload = call_args.kwargs["json"]
    assert payload["messages"][0] == {"role": "system", "content": "Be witty."}


@patch("google.genai.Client")
def test_gemini_provider_successful_generation(mock_client_class):
    # Mocking SDK behavior
    mock_client_instance = MagicMock()
    mock_client_class.return_value = mock_client_instance

    mock_response = MagicMock()
    mock_response.text = "Hello from Gemini!"
    mock_response.usage_metadata.prompt_token_count = 12
    mock_response.usage_metadata.candidates_token_count = 6
    mock_response.usage_metadata.total_token_count = 18
    mock_client_instance.models.generate_content.return_value = mock_response

    provider = GeminiProvider(api_key="AIza-test")
    res = provider.generate("What is gravity?", system_instruction="Be scientific.")

    assert res.ok is True
    assert res.status == "SUCCESS"
    assert res.message == "Hello from Gemini!"
    assert res.data["provider"] == "gemini"
    assert res.data["usage"]["total_tokens"] == 18

    # Verify SDK was called correctly
    call_args = mock_client_instance.models.generate_content.call_args
    assert call_args is not None
    assert call_args.kwargs["config"].system_instruction == "Be scientific."


@patch("httpx.Client")
def test_provider_handles_http_errors_gracefully(mock_client_class):
    mock_client = MagicMock()
    mock_client_class.return_value.__enter__.return_value = mock_client
    mock_client.post.return_value = MockResponse(
        status_code=429,
        text="Rate limit exceeded",
    )

    provider = ClaudeProvider(api_key="sk-ant-test")
    res = provider.generate("Test prompt")
    assert res.ok is False
    assert res.status == "ERROR"
    assert "status 429" in res.message


@patch("httpx.Client")
def test_provider_handles_network_timeout(mock_client_class):
    import httpx

    mock_client = MagicMock()
    mock_client_class.return_value.__enter__.return_value = mock_client
    mock_client.post.side_effect = httpx.TimeoutException("Connection timed out")

    provider = OpenAIProvider(api_key="sk-test")
    res = provider.generate("Test prompt")
    assert res.ok is False
    assert "timed out" in res.message.lower()


@patch("google.genai.Client")
def test_gemini_provider_handles_sdk_errors_gracefully(mock_client_class):
    # Mocking SDK error behavior
    mock_client_instance = MagicMock()
    mock_client_class.return_value = mock_client_instance

    mock_client_instance.models.generate_content.side_effect = Exception("API rate limit exceeded")

    provider = GeminiProvider(api_key="AIza-test")
    res = provider.generate("Test prompt")

    assert res.ok is False
    assert res.status == "ERROR"
    assert "API rate limit exceeded" in res.message


@patch("google.genai.Client")
def test_gemini_provider_handles_sdk_timeout(mock_client_class):
    # Mocking SDK timeout behavior
    mock_client_instance = MagicMock()
    mock_client_class.return_value = mock_client_instance

    mock_client_instance.models.generate_content.side_effect = Exception("Deadline Exceeded")

    provider = GeminiProvider(api_key="AIza-test")
    res = provider.generate("Test prompt")

    assert res.ok is False
    assert res.status == "ERROR"
    assert "timed out" in res.message.lower()


def test_provider_empty_prompt_and_context_safe_return():
    provider = ClaudeProvider(api_key="sk-ant-test")
    res = provider.generate("   ")
    assert res.ok is False
    assert "empty" in res.message.lower()


# ---------------------------------------------------------------------------
# 3. ProviderManager and Fallback and Cooldown Tests
# ---------------------------------------------------------------------------


class DummyProvider(LLMProvider):
    def __init__(self, name: str, configured: bool = True, succeed: bool = True, response_text: str = ""):
        super().__init__(name=name, model=f"{name}-model")
        self.configured = configured
        self.succeed = succeed
        self.response_text = response_text or f"Response from {name}"
        self.call_count = 0

    def is_configured(self) -> bool:
        return self.configured

    def generate(self, prompt: str, **kwargs) -> ProviderResult:
        self.call_count += 1
        if not self.configured:
            return self._format_result("PROVIDER_NOT_CONFIGURED", f"{self.name} not configured")
        if not self.succeed:
            return self._format_result("ERROR", f"{self.name} encountered an error")
        return self._format_result("SUCCESS", self.response_text)


def test_manager_fallback_order_on_failure():
    manager = ProviderManager()
    p1 = DummyProvider("claude", configured=True, succeed=False)
    p2 = DummyProvider("openai", configured=True, succeed=True, response_text="Success from OpenAI")
    p3 = DummyProvider("gemini", configured=True, succeed=True)

    manager.register_provider(p1)
    manager.register_provider(p2)
    manager.register_provider(p3)

    res = manager.generate_with_fallback(prompt="Hello", order=["claude", "openai", "gemini"])
    assert res.ok is True
    assert res.message == "Success from OpenAI"
    assert p1.call_count == 1
    assert p2.call_count == 1
    assert p3.call_count == 0


def test_manager_all_providers_failing():
    manager = ProviderManager()
    p1 = DummyProvider("claude", configured=True, succeed=False)
    p2 = DummyProvider("openai", configured=True, succeed=False)

    manager.register_provider(p1)
    manager.register_provider(p2)

    res = manager.generate_with_fallback(prompt="Hello", order=["claude", "openai"])
    assert res.ok is False
    assert p1.call_count == 1
    assert p2.call_count == 1


def test_manager_cooldown_after_three_failures():
    manager = ProviderManager(cooldown_seconds=30.0, failure_threshold=3)
    p1 = DummyProvider("claude", configured=True, succeed=False)
    p2 = DummyProvider("openai", configured=True, succeed=True)

    manager.register_provider(p1)
    manager.register_provider(p2)

    for _ in range(3):
        manager.generate_with_fallback(prompt="Test", order=["claude", "openai"])

    assert manager.is_in_cooldown("claude") is True
    assert manager.cooldown_remaining("claude") > 0.0
    assert p1.call_count == 3
    assert p2.call_count == 3

    res = manager.generate_with_fallback(prompt="Test", order=["claude", "openai"])
    assert res.ok is True
    assert p1.call_count == 3
    assert p2.call_count == 4


def test_manager_success_clears_failures_and_cooldown():
    manager = ProviderManager(cooldown_seconds=30.0, failure_threshold=2)
    p1 = DummyProvider("claude", configured=True, succeed=False)
    manager.register_provider(p1)

    manager.generate_with_fallback(prompt="Test", order=["claude"])
    assert manager._failure_counts["claude"] == 1

    p1.succeed = True
    res = manager.generate_with_fallback(prompt="Test", order=["claude"])
    assert res.ok is True
    assert manager._failure_counts["claude"] == 0
    assert manager.is_in_cooldown("claude") is False


def test_manager_safe_status_never_exposes_credentials():
    manager = create_default_provider_manager()
    status = manager.get_status()

    assert "providers" in status
    assert "default_order" in status
    for name, p_info in status["providers"].items():
        assert "name" in p_info
        assert "model" in p_info
        assert "configured" in p_info
        assert "failures" in p_info
        assert "in_cooldown" in p_info
        assert "api_key" not in p_info
        assert "key" not in p_info


def test_create_default_provider_manager():
    manager = create_default_provider_manager()
    assert manager.get_provider("claude") is not None
    assert manager.get_provider("openai") is not None
    assert manager.get_provider("gemini") is not None


# ---------------------------------------------------------------------------
# 4. BrainRouter Routing and Task Classification Tests
# ---------------------------------------------------------------------------


def test_brain_router_task_classification():
    router = BrainRouter()
    assert router.classify_task("Write a python function to parse JSON") == "coding"
    assert router.classify_task("Debug this error: syntax error line 5") == "coding"
    assert router.classify_task("quick answer: what year did WWII end?") == "quick"
    assert router.classify_task("summarize in one word") == "quick"
    assert router.classify_task("What is the nature of time?") == "conversation"


def test_brain_router_explicit_model_routing():
    router = BrainRouter()
    order1 = router.determine_order("Ask Claude about relativity", "conversation")
    assert order1[0] == "claude"

    order2 = router.determine_order("Ask OpenAI how to bake bread", "conversation")
    assert order2[0] == "openai"

    order3 = router.determine_order("Ask Gemini for a fast summary", "quick")
    assert order3[0] == "gemini"


def test_brain_router_task_defaults():
    router = BrainRouter()
    order_coding = router.determine_order("Write a script", "coding")
    assert order_coding[:2] == ["claude", "openai"]

    order_quick = router.determine_order("Fast answer", "quick")
    assert order_quick[:2] == ["gemini", "claude"]


def test_brain_router_singleton_and_reset():
    r1 = get_brain_router()
    r2 = get_brain_router()
    assert r1 is r2
    reset_brain_router()
    r3 = get_brain_router()
    assert r3 is not r1
    reset_brain_router()


# ---------------------------------------------------------------------------
# 5. Conversation Context and Formatting Integration Tests
# ---------------------------------------------------------------------------


def test_conversation_session_format_provider_messages():
    session = ConversationSession(max_context_turns=5, max_context_chars=1000)
    session.add_turn("user", "Hello Nyra")
    session.add_turn("nyra", "Hello! How can I help?")
    session.add_turn("user", "What is an atom?")

    formatted = session.format_provider_messages(current_prompt="What is an atom?")
    assert len(formatted) == 2
    assert formatted[0] == {"role": "user", "content": "Hello Nyra"}
    assert formatted[1] == {"role": "assistant", "content": "Hello! How can I help?"}


def test_conversation_session_bounds_context():
    session = ConversationSession(max_context_turns=2, max_context_chars=100)
    session.add_turn("user", "Turn 1")
    session.add_turn("nyra", "Reply 1")
    session.add_turn("user", "Turn 2")
    session.add_turn("nyra", "Reply 2")

    formatted = session.format_provider_messages()
    assert len(formatted) <= 2


def test_brain_conversation_provider_with_mock():
    mock_router = MagicMock()
    mock_router.manager._providers = {"mock": DummyProvider("mock", configured=True, succeed=True)}
    mock_router.generate.return_value = ProviderResult(
        status="SUCCESS",
        message="Generated conversation response",
        data={"provider": "mock"},
    )

    provider = BrainConversationAIProvider(router=mock_router)
    assert provider.is_configured() is True
    res = provider.reply("Tell me something", history=[ConversationTurn("user", "Hi")])
    assert res.ok is True
    assert res.message == "Generated conversation response"


def test_brain_conversation_provider_unconfigured_message():
    mock_router = MagicMock()
    mock_router.manager._providers = {"mock": DummyProvider("mock", configured=False)}
    provider = BrainConversationAIProvider(router=mock_router)
    assert provider.is_configured() is False
    res = provider.reply("Tell me something", history=[])
    assert res.ok is False
    assert res.status == "PROVIDER_NOT_CONFIGURED"


# ---------------------------------------------------------------------------
# 6. Command Priority and Security Preservation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "command_phrase",
    [
        "Chrome kholo",
        "YouTube kholo",
        "Episode 5 bana",
        "downloads folder kholo",
        "DaVinci kholo",
    ],
)
def test_deterministic_commands_never_reach_brain_router(command_phrase):
    intent = classify_intent(command_phrase)
    assert intent == ConversationIntent.COMMAND

    cmd, _ = find_command(command_phrase)
    assert cmd is not None


def test_conversation_cannot_trigger_shell_or_privilege_escalation():
    from app.ai.commands import COMMAND_REGISTRY
    from app.security.permissions import PermissionLevel

    confirm_commands = [c for c in COMMAND_REGISTRY if c.permission >= PermissionLevel.CONFIRM_REQUIRED]
    assert confirm_commands

    for phrase in ["run cmd.exe", "powershell format C:", "rmdir /s /q"]:
        intent = classify_intent(phrase)
        assert intent != ConversationIntent.COMMAND


# ---------------------------------------------------------------------------
# 7. Dashboard HUD AI Provider Status Integration
# ---------------------------------------------------------------------------


def test_hud_status_endpoint_reports_phase2_brain_structure():
    client = TestClient(app)
    auth_header = {"Authorization": "Bearer test-dashboard-token"}

    with patch("app.dashboard.server._check_token", return_value=None):
        resp = client.get("/api/status", headers=auth_header)
        assert resp.status_code == 200
        data = resp.json()
        assert "ai_provider" in data
        ai = data["ai_provider"]
        assert "provider" in ai
        assert "configured" in ai
        assert "conversational_ai" in ai
        assert "detail" in ai
        assert "brain" in ai


def test_hud_status_reflects_ready_when_provider_configured():
    from app.ai.brain import get_brain_router, reset_brain_router
    router = get_brain_router()
    dummy = DummyProvider("claude", configured=True, succeed=True)
    router.manager.register_provider(dummy)

    try:
        client = TestClient(app)
        with patch("app.dashboard.server._check_token", return_value=None):
            resp = client.get("/api/status")
            ai = resp.json()["ai_provider"]
            assert ai["configured"] is True
            assert ai["conversational_ai"] == "READY"
            assert "claude" in ai["detail"]
            assert "claude" in ai["brain"]["configured_providers"]
    finally:
        reset_brain_router()
