"""Google Gemini LLM provider (default free-tier compatible provider)."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.services.llm.base import BaseLLMProvider, LLMProviderError, parse_json_response

HTTP_TIMEOUT_MS = 75_000  # google-genai HttpOptions.timeout 단위는 밀리초(ms)
MAX_OUTPUT_TOKENS = 8192


def format_gemini_error(exc: BaseException) -> LLMProviderError:
    """Gemini 오류를 사용자가 원인을 바로 알 수 있는 한국어 메시지로 변환(원시 스택트레이스 노출 방지)."""
    code = getattr(exc, "code", None) if isinstance(getattr(exc, "code", None), int) else None
    status = str(getattr(exc, "status", "") or "")
    text = str(exc)
    if isinstance(exc, (httpx.TimeoutException, asyncio.TimeoutError, TimeoutError)) or (
        code is None and "timed out" in text.lower()
    ):
        return LLMProviderError(f"Gemini 응답 시간 초과({HTTP_TIMEOUT_MS // 1000}초). 잠시 후 다시 시도하거나 문헌 수를 줄여 보세요.",
                                retryable=True)
    if code == 429 or "RESOURCE_EXHAUSTED" in status or "RESOURCE_EXHAUSTED" in text:
        return LLMProviderError("Gemini 할당량/요청 한도를 초과했습니다(429). 잠시 후 다시 시도하거나 API 키의 요금제·할당량을 확인하세요.",
                                status_code=429)
    if code == 404 or "NOT_FOUND" in status:
        return LLMProviderError("Gemini 모델을 찾을 수 없습니다(404). 'AI 설정'의 모델명을 확인하세요.", status_code=404)
    if code in (401, 403) or "PERMISSION_DENIED" in status or "UNAUTHENTICATED" in status:
        return LLMProviderError(f"Gemini 인증/권한 오류({code or ''}). API 키를 확인하세요.".replace("()", ""), status_code=code)
    if code is not None and code >= 500:
        return LLMProviderError(f"Gemini 서버 오류({code}). 잠시 후 다시 시도하세요.", status_code=code, retryable=True)
    if isinstance(exc, (httpx.TransportError, ConnectionError)):
        return LLMProviderError("Gemini 서버 연결에 실패했습니다. 네트워크 상태를 확인하세요.", retryable=True)
    if code is not None:
        return LLMProviderError(f"Gemini 요청 오류({code}): {str(getattr(exc, 'message', '') or text)[:200]}", status_code=code)
    return LLMProviderError(f"Gemini 호출 오류({type(exc).__name__}): {text[:200]}")


class GeminiProvider(BaseLLMProvider):
    provider_name = "gemini"

    def __init__(self, api_key: str, model: str = "gemini-3.5-flash-lite") -> None:
        if not api_key:
            raise ValueError("GEMINI_API_KEY is required for GeminiProvider.")
        self.model_name = model
        self._client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=HTTP_TIMEOUT_MS))
        self._thinking_off_supported = True  # 모델이 thinking_budget을 거부하면 False로 전환(1회 재시도)

    def _config(self, system_prompt: str, *, thinking_off: bool) -> types.GenerateContentConfig:
        kwargs: dict[str, Any] = {}
        if thinking_off:  # Flash/Flash-Lite: 불필요한 deep thinking 비활성화(지연 단축)
            kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
        return types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.1,
            max_output_tokens=MAX_OUTPUT_TOKENS,
            response_mime_type="application/json",
            **kwargs,
        )

    @staticmethod
    def _rejects_thinking_budget(exc: BaseException) -> bool:
        return getattr(exc, "code", None) == 400 and "thinking" in str(exc).lower()

    def _call_sync(self, system_prompt: str, user_prompt: str) -> str:
        use_thinking_off = self._thinking_off_supported
        while True:
            try:
                response = self._client.models.generate_content(
                    model=self.model_name,
                    contents=user_prompt,
                    config=self._config(system_prompt, thinking_off=use_thinking_off),
                )
                return response.text or "{}"
            except genai_errors.APIError as exc:
                if use_thinking_off and self._rejects_thinking_budget(exc):
                    self._thinking_off_supported = False
                    use_thinking_off = False
                    continue  # thinking_config 없이 1회 재시도
                raise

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
        try:
            raw = await asyncio.to_thread(self._call_sync, system_prompt, user_prompt)
        except LLMProviderError:
            raise
        except Exception as exc:
            raise format_gemini_error(exc) from exc
        return parse_json_response(raw)
