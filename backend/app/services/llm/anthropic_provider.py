"""Anthropic Claude LLM provider adapter."""

from __future__ import annotations

from typing import Any

from anthropic import AsyncAnthropic

from app.services.llm.base import BaseLLMProvider, parse_json_response


class AnthropicProvider(BaseLLMProvider):
    provider_name = "anthropic"

    def __init__(self, api_key: str, model: str = "claude-3-5-sonnet-latest") -> None:
        if not api_key:
            raise ValueError("ANTHROPIC_API_KEY is required for AnthropicProvider.")
        self.model_name = model
        self._client = AsyncAnthropic(api_key=api_key, timeout=75.0, max_retries=1)

    async def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        task_name: str = "",
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        from app.services.egress_guard import assert_llm_task_allowed

        assert_llm_task_allowed(task_name, self.provider_name)
        response = await self._client.messages.create(
            model=self.model_name,
            max_tokens=8192,
            temperature=0.1,
            system=system_prompt + "\n\nRespond ONLY with a single valid JSON object.",
            messages=[{"role": "user", "content": user_prompt}],
        )
        text_chunks = [block.text for block in response.content if hasattr(block, "text")]
        return parse_json_response("\n".join(text_chunks))
