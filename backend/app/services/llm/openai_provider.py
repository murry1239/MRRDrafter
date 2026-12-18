"""OpenAI LLM provider adapter."""

from __future__ import annotations

from typing import Any

from openai import AsyncOpenAI

from app.services.llm.base import BaseLLMProvider, parse_json_response


class OpenAIProvider(BaseLLMProvider):
    provider_name = "openai"

    def __init__(self, api_key: str, model: str = "gpt-4o-mini") -> None:
        if not api_key:
            raise ValueError("OPENAI_API_KEY is required for OpenAIProvider.")
        self.model_name = model
        self._client = AsyncOpenAI(api_key=api_key, timeout=75.0, max_retries=1)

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
        response = await self._client.chat.completions.create(
            model=self.model_name,
            temperature=0.1,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        )
        raw = response.choices[0].message.content or "{}"
        return parse_json_response(raw)
