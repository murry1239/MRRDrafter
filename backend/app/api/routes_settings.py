"""FastAPI routes for user-selectable AI provider, API key management, model listing, and connection testing."""

from __future__ import annotations

import asyncio
from typing import Optional

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

from app.config import get_settings
from app.services.llm.factory import build_provider
from app.storage.ai_settings import (
    PROVIDER_CATALOG,
    ProviderId,
    load_ai_settings,
    mask_api_key,
    resolve_effective_llm_config,
    save_ai_settings,
)


router = APIRouter(prefix="/api/settings", tags=["settings"])


class AISettingsUpdateRequest(BaseModel):
    active_provider: ProviderId
    model: Optional[str] = None
    api_key: Optional[str] = None
    clear_api_key: bool = False


class AIConnectionTestRequest(BaseModel):
    provider: ProviderId
    model: Optional[str] = None
    api_key: Optional[str] = None


class AIModelListRequest(BaseModel):
    provider: ProviderId
    api_key: Optional[str] = None


def _serialize_settings_response() -> dict:
    cfg = get_settings()
    stored = load_ai_settings(cfg)
    eff_provider, eff_model, eff_key, eff_source = resolve_effective_llm_config(cfg)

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

    providers_out = []
    for pid, meta in PROVIDER_CATALOG.items():
        ui_key = (stored.api_keys.get(pid) or "").strip()
        env_key = env_keys.get(pid, "")
        active_key = ui_key or env_key
        key_source = "ui" if ui_key else ("env" if env_key else "none")
        selected_model = (stored.models.get(pid) or env_models.get(pid) or meta["default_model"]).strip()
        providers_out.append(
            {
                "id": pid,
                "name": meta["name"],
                "label": meta["label"],
                "badge": meta["badge"],
                "key_url": meta["key_url"],
                "key_url_label": meta["key_url_label"],
                "default_model": meta["default_model"],
                "selected_model": selected_model,
                "suggested_models": meta["suggested_models"],
                "help_text": meta["help_text"],
                "has_key": bool(active_key),
                "key_source": key_source,
                "key_preview": mask_api_key(active_key),
            }
        )

    return {
        "active_provider": eff_provider,
        "active_model": eff_model,
        "has_active_key": bool(eff_key),
        "active_key_source": eff_source,
        "providers": providers_out,
    }


@router.get("/ai")
async def get_ai_settings() -> dict:
    return _serialize_settings_response()


@router.put("/ai")
async def update_ai_settings(payload: AISettingsUpdateRequest) -> dict:
    stored = load_ai_settings()
    stored.active_provider = payload.active_provider

    if payload.model is not None and payload.model.strip():
        stored.models[payload.active_provider] = payload.model.strip()

    if payload.clear_api_key:
        stored.api_keys.pop(payload.active_provider, None)
    elif payload.api_key is not None and payload.api_key.strip():
        stored.api_keys[payload.active_provider] = payload.api_key.strip()

    save_ai_settings(stored)
    return _serialize_settings_response()


def _resolve_key_for_action(provider: ProviderId, provided_key: Optional[str]) -> str:
    if provided_key and provided_key.strip():
        return provided_key.strip()
    cfg = get_settings()
    stored = load_ai_settings(cfg)
    ui_key = (stored.api_keys.get(provider) or "").strip()
    if ui_key:
        return ui_key
    if provider == "gemini":
        return cfg.gemini_api_key.strip()
    if provider == "openai":
        return cfg.openai_api_key.strip()
    if provider == "anthropic":
        return cfg.anthropic_api_key.strip()
    return ""


@router.post("/ai/test")
async def test_ai_connection(payload: AIConnectionTestRequest) -> dict:
    if payload.provider == "mock":
        return {
            "ok": True,
            "provider": "mock",
            "model": "mrrdrafter-deterministic-v0.1",
            "message": "Mock/로컬 파서 모드는 API 키 없이 바로 사용할 수 있습니다.",
        }

    api_key = _resolve_key_for_action(payload.provider, payload.api_key)
    if not api_key:
        return {
            "ok": False,
            "provider": payload.provider,
            "model": payload.model or "",
            "message": "API 키가 입력되지 않았습니다. 발급 링크에서 키를 받아 입력해 주세요.",
        }

    model = (payload.model or PROVIDER_CATALOG[payload.provider]["default_model"]).strip()
    try:
        from app.services.egress_guard import log_egress

        llm = build_provider(payload.provider, api_key, model)
        log_egress(f"{payload.provider}/{model}", "connection_test", items=1, chars=32, note="health_ping_no_pii")
        res = await llm.generate_json(
            "Respond only with JSON: {\"status\": \"ok\"}",
            "Reply with {\"status\": \"ok\"}.",
            task_name="connection_test",
        )
        return {
            "ok": True,
            "provider": payload.provider,
            "model": model,
            "message": f"연결 성공! ({PROVIDER_CATALOG[payload.provider]['name']} · {model})",
            "response": res,
        }
    except Exception as exc:
        return {
            "ok": False,
            "provider": payload.provider,
            "model": model,
            "message": f"연결 실패: {exc}",
        }


@router.post("/ai/models")
async def fetch_available_models(payload: AIModelListRequest) -> dict:
    """Query the selected AI provider for models accessible with the user's API key."""
    if payload.provider == "mock":
        return {"models": PROVIDER_CATALOG["mock"]["suggested_models"]}

    api_key = _resolve_key_for_action(payload.provider, payload.api_key)
    if not api_key:
        raise HTTPException(status_code=400, detail="모델 목록을 불러오려면 먼저 API 키를 입력해 주세요.")

    try:
        from app.services.egress_guard import log_egress

        log_egress(f"{payload.provider}/models", "list_models", items=0, chars=0, note="metadata_only")

        if payload.provider == "gemini":
            from google import genai

            def _list_gemini() -> list[str]:
                client = genai.Client(api_key=api_key)
                names = []
                for m in client.models.list():
                    raw_name = getattr(m, "name", "") or ""
                    short = raw_name.replace("models/", "")
                    actions = getattr(m, "supported_actions", None) or []
                    if "gemini" in short.lower() and (not actions or "generateContent" in actions):
                        names.append(short)
                return sorted(set(names))

            models = await asyncio.to_thread(_list_gemini)
            return {"models": models or PROVIDER_CATALOG["gemini"]["suggested_models"]}

        if payload.provider == "openai":
            from openai import AsyncOpenAI

            client = AsyncOpenAI(api_key=api_key)
            resp = await client.models.list()
            models = sorted(
                {m.id for m in resp.data if any(p in m.id for p in ("gpt-", "o1", "o3", "o4"))}
            )
            return {"models": models or PROVIDER_CATALOG["openai"]["suggested_models"]}

        if payload.provider == "anthropic":
            from anthropic import AsyncAnthropic

            client = AsyncAnthropic(api_key=api_key)
            resp = await client.models.list()
            models = [m.id for m in resp.data]
            return {"models": models or PROVIDER_CATALOG["anthropic"]["suggested_models"]}

        return {"models": []}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"모델 목록 조회 실패: {exc}")


class ConsensusKeyUpdateRequest(BaseModel):
    api_key: Optional[str] = None
    clear: bool = False


@router.put("/consensus-key")
async def update_consensus_api_key(payload: ConsensusKeyUpdateRequest) -> dict:
    """Persist or clear CONSENSUS_API_KEY in local project-root .env (never echoes raw secret)."""
    import os
    from dotenv import set_key, unset_key
    from app.runtime_paths import get_env_file_path
    from app.api.routes_pubmed import _resolve_consensus_api_key

    env_path = get_env_file_path()

    if payload.clear:
        if env_path.exists():
            unset_key(str(env_path), "CONSENSUS_API_KEY")
        os.environ.pop("CONSENSUS_API_KEY", None)
    else:
        cleaned = (payload.api_key or "").strip()
        if not cleaned:
            raise HTTPException(status_code=400, detail="저장할 Consensus API Key를 입력해 주세요.")
        if not env_path.exists():
            env_path.touch()
        set_key(str(env_path), "CONSENSUS_API_KEY", cleaned)
        os.environ["CONSENSUS_API_KEY"] = cleaned

    get_settings.cache_clear()
    effective = _resolve_consensus_api_key()
    return {
        "configured": bool(effective),
        "key_preview": mask_api_key(effective),
        "env_file": str(env_path.name),
    }


@router.get("/egress-log")
async def get_egress_audit_logs(limit: int = 30) -> dict:
    """Return read-only external transmission audit logs (metadata only, zero content/PII)."""
    from app.services.egress_guard import ALLOWED_LLM_TASKS, read_egress_logs

    return {
        "policy": "zero_ai_zero_pii_except_public_literature_translation",
        "allowed_llm_tasks": sorted(ALLOWED_LLM_TASKS),
        "logs": read_egress_logs(limit=limit),
    }


# --------------------------------------------------------------------------- PV08B MRR template
MAX_MRR_TEMPLATE_BYTES = 20 * 1024 * 1024


def _sanitize_template_filename(raw: str) -> str:
    import re
    from pathlib import PurePosixPath

    name = PurePosixPath((raw or "").replace("\\", "/")).name
    name = re.sub(r'[<>:"|?*\x00-\x1f]', "_", name).strip(" .")
    stem = name[:-5] if name.lower().endswith(".docx") else name
    stem = stem.strip(" .")[:120] or "PV08B_template"
    return f"{stem}.docx"


def _clear_uploaded_mrr_templates(folder) -> None:
    if folder.is_dir():
        for old in folder.glob("*.docx"):
            try:
                old.unlink()
            except OSError:
                pass


@router.get("/mrr-template")
async def get_mrr_template() -> dict:
    from app.exporters.mrr.pv08b_renderer import get_mrr_template_status

    return get_mrr_template_status()


@router.post("/mrr-template")
async def upload_mrr_template(file: UploadFile = File(...)) -> dict:
    from io import BytesIO

    from docx import Document

    from app.exporters.mrr.pv08b_renderer import get_mrr_template_status
    from app.runtime_paths import get_uploaded_mrr_template_dir

    if not file.filename or not file.filename.lower().endswith(".docx"):
        raise HTTPException(status_code=400, detail="Word 문서(.docx) 파일만 업로드할 수 있습니다.")
    content = await file.read(MAX_MRR_TEMPLATE_BYTES + 1)
    if len(content) > MAX_MRR_TEMPLATE_BYTES:
        raise HTTPException(status_code=400, detail="파일 크기가 20MB를 초과합니다.")
    if not content.startswith(b"PK\x03\x04"):
        raise HTTPException(status_code=400, detail="올바른 .docx(ZIP) 형식의 파일이 아닙니다.")
    try:
        doc = Document(BytesIO(content))
    except Exception:
        raise HTTPException(status_code=400, detail="Word 문서를 열 수 없습니다. 파일이 손상되었는지 확인해 주세요.")
    if not (len(doc.tables) >= 3 and len(doc.tables[0].rows) >= 17):
        raise HTTPException(
            status_code=400,
            detail="PV08B-V03 양식 구조와 일치하지 않습니다. (표 3개 이상, 첫 번째 표 17행 이상 필요) 사내 PV08B 양식 파일을 선택해 주세요.",
        )

    folder = get_uploaded_mrr_template_dir(get_settings().resolved_data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    _clear_uploaded_mrr_templates(folder)
    (folder / _sanitize_template_filename(file.filename)).write_bytes(content)
    return get_mrr_template_status()


@router.delete("/mrr-template")
async def delete_mrr_template() -> dict:
    from app.exporters.mrr.pv08b_renderer import get_mrr_template_status
    from app.runtime_paths import get_uploaded_mrr_template_dir

    _clear_uploaded_mrr_templates(get_uploaded_mrr_template_dir(get_settings().resolved_data_dir))
    return get_mrr_template_status()
