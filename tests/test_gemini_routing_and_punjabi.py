import pytest
from unittest.mock import MagicMock, patch

from app.ai.conversation import BrainConversationAIProvider, ConversationTurn
from app.core.providers import ProviderResult
from app.ai.brain import NYRA_PERSONA

def test_gemini_receives_punjabi_system_instruction(monkeypatch):
    mock_router = MagicMock()

    # Needs a mock provider class mimicking LLMProvider that reports is_configured=True
    class MockProv:
        def is_configured(self): return True

    mock_router.manager._providers = {"gemini": MockProv()}

    provider = BrainConversationAIProvider(router=mock_router)

    # Mock OS environ check inside is_configured for BrainConversationAIProvider
    import os
    monkeypatch.setattr(os, "environ", {"GEMINI_API_KEY": "test"})

    provider.reply("Ajj mausam kive aa?", history=[])

    # Verify the router is called with the exact persona
    call_kwargs = mock_router.generate.call_args.kwargs
    assert call_kwargs["system_instruction"] == NYRA_PERSONA
    assert "PURE MAJHA PUNJABI ONLY" in call_kwargs["system_instruction"]

@patch("google.genai.Client")
def test_punjabi_prompt_passed_to_gemini(mock_client_class):
    from app.ai.providers import GeminiProvider

    mock_client_instance = MagicMock()
    mock_client_class.return_value = mock_client_instance

    mock_response = MagicMock()
    mock_response.text = "Haanji, mausam theek aa."
    mock_client_instance.models.generate_content.return_value = mock_response

    provider = GeminiProvider(api_key="AIza-test")
    res = provider.generate("Ajj mausam kive aa?", system_instruction=NYRA_PERSONA)

    assert res.ok is True
    assert res.message == "Haanji, mausam theek aa."

    call_args = mock_client_instance.models.generate_content.call_args
    contents = call_args.kwargs["contents"]

    # Assert the last part of contents is the user prompt
    assert contents[-1].parts[0].text == "Ajj mausam kive aa?"
    # Assert system instruction contains Punjabi persona
    assert "PURE MAJHA PUNJABI ONLY" in call_args.kwargs["config"].system_instruction
