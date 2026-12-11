"""Factory for instantiating the user-selected LLM provider (UI settings -> .env -> mock fallback)."""

from __future__ import annotations

from app.config import Settings, get_settings
from app.services.llm.anthropic_provider import AnthropicProvider
from app.services.llm.base import BaseLLMProvider
from app.services.llm.gemini_provider import GeminiProvider
from app.services.llm.mock_provider import MockLLMProvider
from app.services.llm.openai_provider import OpenAIProvider
from app.storage.ai_settings import resolve_effective_llm_config


def build_provider(provider_id: str, api_key: str, model: str) -> BaseLLMProvider:
    if provider_id == "gemini":
        return GeminiProvider(api_key=api_key, model=model)
    if provider_id == "openai":
        return OpenAIProvider(api_key=api_key, model=model)
    if provider_id == "anthropic":
        return AnthropicProvider(api_key=api_key, model=model)
    return MockLLMProvider()


def get_llm_provider(
    settings: Settings | None = None,
    *,
    force_mock: bool = False,
    allow_fallback_to_mock: bool = True,
) -> BaseLLMProvider:
    cfg = settings or get_settings()
    if force_mock:
        return MockLLMProvider()

    provider_id, model, api_key, _ = resolve_effective_llm_config(cfg)

    if provider_id == "mock":
        return MockLLMProvider()

    if api_key:
        return build_provider(provider_id, api_key, model)

    if allow_fallback_to_mock:
        return MockLLMProvider()
    raise ValueError(f"API key for provider '{provider_id}' is not configured.")
