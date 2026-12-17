"""Google Gemini LLM provider (default free-tier compatible provider)."""

from __future__ import annotations

import asyncio
from typing import Any

from google import genai
from google.genai import types

from app.services.llm.base import BaseLLMProvider, parse_json_response


class GeminiProvider(BaseLLMProvider):
    provider_name = "gemini"

    def __init__(self, api_key: str, model: str = "gemini-3.5-flash-lite") -> None:
        if not api_key:
            raise ValueError("GEMINI_API_KEY is required for GeminiProvider.")
        self.model_name = model
        self._client = genai.Client(api_key=api_key)

    def _call_sync(self, system_prompt: str, user_prompt: str) -> str:
        response = self._client.models.generate_content(
            model=self.model_name,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=0.1,
                max_output_tokens=32768,
                response_mime_type="application/json",
            ),
        )
        return response.text or "{}"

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
        raw = await asyncio.to_thread(self._call_sync, system_prompt, user_prompt)
        return parse_json_response(raw)
