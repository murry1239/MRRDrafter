"""Abstract base class for pluggable LLM providers."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from typing import Any


def parse_json_response(raw_text: str) -> dict[str, Any]:
    """Robustly extract a JSON object from an LLM text response."""
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
        return {"data": parsed}
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if match:
            return json.loads(match.group(0))
        raise ValueError(f"LLM did not return valid JSON: {text[:300]}")


class BaseLLMProvider(ABC):
    provider_name: str = "base"
    model_name: str = "unknown"

    @abstractmethod
    async def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        task_name: str = "",
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Generate a structured JSON dictionary from prompts."""
