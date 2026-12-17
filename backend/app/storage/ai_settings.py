"""Local persistent AI provider & API key store (saved only on this PC in backend/data/ai_settings.json).

Never committed to Git (.gitignore). UI-saved settings take priority over .env,
while .env environment variables remain supported as seamless fallback.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from app.config import Settings, get_settings


ProviderId = Literal["gemini", "openai", "anthropic", "mock"]

PROVIDER_CATALOG: dict[str, dict[str, Any]] = {
    "gemini": {
        "id": "gemini",
        "name": "Gemini (Google)",
        "label": "🆓 무료/유료 · Google Gemini API (Google AI Studio)",
        "badge": "무료 티어 지원",
        "key_url": "https://aistudio.google.com/api-keys",
        "key_url_label": "Google AI Studio에서 Gemini API 키 발급",
        "default_model": "gemini-3.5-flash-lite",
        "suggested_models": ["gemini-3.5-flash-lite", "gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash", "gemini-flash-latest"],
        "help_text": "Google AI Studio에서 무료 티어 API 키를 발급받아 바로 사용할 수 있습니다.",
        "env_var": "GEMINI_API_KEY",
    },
    "openai": {
        "id": "openai",
        "name": "ChatGPT (OpenAI)",
        "label": "💳 유료 · ChatGPT (OpenAI API)",
        "badge": "유료 API",
        "key_url": "https://platform.openai.com/api-keys",
        "key_url_label": "OpenAI Platform에서 ChatGPT API 키 발급",
        "default_model": "gpt-4o-mini",
        "suggested_models": ["gpt-4o-mini", "gpt-4o", "gpt-5-mini", "gpt-5"],
        "help_text": "OpenAI Platform API 키 필요 (ChatGPT Plus 구독과 별개로 API 크레딧 결제 필요).",
        "env_var": "OPENAI_API_KEY",
    },
    "anthropic": {
        "id": "anthropic",
        "name": "Claude (Anthropic)",
        "label": "💳 유료 · Claude (Anthropic API)",
        "badge": "유료 API",
        "key_url": "https://console.anthropic.com/settings/keys",
        "key_url_label": "Anthropic Console에서 Claude API 키 발급",
        "default_model": "claude-3-5-sonnet-latest",
        "suggested_models": [
            "claude-3-5-sonnet-latest",
            "claude-3-5-haiku-latest",
            "claude-sonnet-4-5",
        ],
        "help_text": "Anthropic Console API 키 필요 (Claude Pro 구독과 별개로 API 크레딧 결제 필요).",
        "env_var": "ANTHROPIC_API_KEY",
    },
    "mock": {
        "id": "mock",
        "name": "Mock / 로컬 파서",
        "label": "🧪 테스트 모드 · API 키 없이 로컬 파서 사용",
        "badge": "키 불필요",
        "key_url": "",
        "key_url_label": "",
        "default_model": "mrrdrafter-deterministic-v0.1",
        "suggested_models": ["mrrdrafter-deterministic-v0.1"],
        "help_text": "API 키 없이 기본 CDMS 샘플 및 로컬 결정론적 파서로 파이프라인을 테스트합니다.",
        "env_var": "",
    },
}


class StoredAISettings(BaseModel):
    active_provider: ProviderId = "gemini"
    models: dict[str, str] = Field(default_factory=dict)
    api_keys: dict[str, str] = Field(default_factory=dict)


def _settings_path(settings: Optional[Settings] = None) -> Path:
    cfg = settings or get_settings()
    return cfg.resolved_data_dir / "ai_settings.json"


def mask_api_key(key: str) -> str:
    s = (key or "").strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "*" * len(s)
    return f"{s[:4]}...{s[-4:]}"


def load_ai_settings(settings: Optional[Settings] = None) -> StoredAISettings:
    cfg = settings or get_settings()
    path = _settings_path(cfg)
    if path.exists():
        try:
            return StoredAISettings.model_validate_json(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return StoredAISettings(
        active_provider=cfg.llm_provider,
        models={
            "gemini": cfg.gemini_model,
            "openai": cfg.openai_model,
            "anthropic": cfg.anthropic_model,
            "mock": "mrrdrafter-deterministic-v0.1",
        },
        api_keys={},
    )


def save_ai_settings(data: StoredAISettings, settings: Optional[Settings] = None) -> StoredAISettings:
    import os

    path = _settings_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data.model_dump_json(indent=2), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return data


def resolve_effective_llm_config(settings: Optional[Settings] = None) -> tuple[ProviderId, str, str, str]:
    """Return (provider_id, model_name, api_key, key_source['ui'|'env'|'none'])."""
    cfg = settings or get_settings()
    stored = load_ai_settings(cfg)
    provider = stored.active_provider

    env_keys = {
        "gemini": cfg.gemini_api_key.strip(),
        "openai": cfg.openai_api_key.strip(),
        "anthropic": cfg.anthropic_api_key.strip(),
        "mock": "",
    }
    env_models = {
        "gemini": cfg.gemini_model,
        "openai": cfg.openai_model,
        "anthropic": cfg.anthropic_model,
        "mock": "mrrdrafter-deterministic-v0.1",
    }

    default_model = PROVIDER_CATALOG[provider]["default_model"]
    model = (stored.models.get(provider) or env_models.get(provider) or default_model).strip()

    ui_key = (stored.api_keys.get(provider) or "").strip()
    if ui_key:
        return provider, model, ui_key, "ui"

    env_key = env_keys.get(provider, "")
    if env_key:
        return provider, model, env_key, "env"

    return provider, model, "", "none"
