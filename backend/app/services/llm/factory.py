"""Factory for instantiating the configured LLM provider with graceful fallback."""

from __future__ import annotations

from app.config import Settings, get_settings
from app.services.llm.anthropic_provider import AnthropicProvider
from app.services.llm.base import BaseLLMProvider
from app.services.llm.gemini_provider import GeminiProvider
from app.services.llm.mock_provider import MockLLMProvider
from app.services.llm.openai_provider import OpenAIProvider


def get_llm_provider(
    settings: Settings | None = None,
    *,
    force_mock: bool = False,
    allow_fallback_to_mock: bool = True,
) -> BaseLLMProvider:
    cfg = settings or get_settings()

    if force_mock or cfg.llm_provider == "mock":
        return MockLLMProvider()

    if cfg.llm_provider == "gemini":
        if cfg.gemini_api_key.strip():
            return GeminiProvider(api_key=cfg.gemini_api_key.strip(), model=cfg.gemini_model)
        if allow_fallback_to_mock:
            return MockLLMProvider()
        raise ValueError("GEMINI_API_KEY is not configured in .env")

    if cfg.llm_provider == "openai":
        if cfg.openai_api_key.strip():
            return OpenAIProvider(api_key=cfg.openai_api_key.strip(), model=cfg.openai_model)
        if allow_fallback_to_mock:
            return MockLLMProvider()
        raise ValueError("OPENAI_API_KEY is not configured in .env")

    if cfg.llm_provider == "anthropic":
        if cfg.anthropic_api_key.strip():
            return AnthropicProvider(api_key=cfg.anthropic_api_key.strip(), model=cfg.anthropic_model)
        if allow_fallback_to_mock:
            return MockLLMProvider()
        raise ValueError("ANTHROPIC_API_KEY is not configured in .env")

    return MockLLMProvider()
