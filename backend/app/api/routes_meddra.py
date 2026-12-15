"""FastAPI routes for offline local SQLite MedDRA 29.1 (EN + KO) search and hierarchy."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from app.services.meddra_service import (
    get_meddra_hierarchy,
    get_meddra_status,
    search_meddra,
)

router = APIRouter(prefix="/api/meddra", tags=["meddra"])


@router.get("/status")
async def meddra_status() -> dict:
    """Return loaded MedDRA versions, active version, term counts, and DB availability."""
    return get_meddra_status()


@router.get("/search")
async def meddra_search(
    q: str = Query(default="", description="한국어명, 영문명 또는 8자리 LLT/PT 코드"),
    version: Optional[str] = Query(default=None, description="MedDRA 버전 (기본값: 활성 버전)"),
    current_only: bool = Query(default=True, description="Current LLT(llt_currency='Y')만 검색"),
    limit: int = Query(default=30, ge=1, le=200, description="최대 반환 건수"),
) -> dict:
    """Search offline MedDRA DB (exact code -> exact name -> prefix -> substring)."""
    return search_meddra(q, version=version, current_only=current_only, limit=limit)


@router.get("/hierarchy/{pt_code}")
async def meddra_hierarchy(
    pt_code: str,
    version: Optional[str] = Query(default=None, description="MedDRA 버전 (기본값: 활성 버전)"),
) -> dict:
    """Return full MedDRA hierarchy (LLTs + PT -> HLT -> HLGT -> Primary/Secondary SOCs)."""
    status = get_meddra_status()
    if not status.get("available"):
        raise HTTPException(
            status_code=503,
            detail="MedDRA DB가 아직 적재되지 않았습니다 (data/meddra.db).",
        )
    data = get_meddra_hierarchy(pt_code, version=version)
    if data is None:
        raise HTTPException(
            status_code=404,
            detail=f"MedDRA PT 코드 '{pt_code}'에 해당하는 계층 정보를 찾을 수 없습니다.",
        )
    return data
