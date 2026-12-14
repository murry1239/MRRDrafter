"""FastAPI routes for 문헌검색기4MRR (ONLY AI-enabled step) & numbered literature selection."""

from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.config import get_settings
from app.schemas.case import CaseRecord
from app.services.lit_search_4mrr import (
    AIMode,
    SiteId,
    apply_selected_article_numbers,
    run_literature_search_4mrr,
    suggest_default_keywords_from_case,
)
from app.services.literature_screener import run_pubmed_screening
from app.services.llm.factory import get_llm_provider
from app.storage.repository import CaseRepository


router = APIRouter(prefix="/api/cases", tags=["pubmed"])
repo = CaseRepository()


class PubMedSearchRequest(BaseModel):
    custom_query: Optional[str] = None
    max_results: Optional[int] = 8
    use_mock_llm: bool = False


class Literature4MRRSearchRequest(BaseModel):
    site: SiteId = "PubMed"
    drug_terms: str = ""
    ae_terms: str = ""
    date_from: Optional[str] = None  # YYYY-MM-DD
    date_to: Optional[str] = None    # YYYY-MM-DD
    free_full_text: bool = True
    max_results: int = 30
    ai_mode: AIMode = "translate"


class LiteratureSelectionRequest(BaseModel):
    numbers_text: Optional[str] = None
    selected_numbers: Optional[list[int]] = None


def _parse_iso_date(val: Optional[str]) -> Optional[date]:
    if not val or not val.strip():
        return None
    try:
        return date.fromisoformat(val.strip().replace("/", "-").replace(".", "-"))
    except ValueError:
        return None


@router.get("/{case_id}/literature/default-keywords")
async def get_default_literature_keywords(case_id: str) -> dict:
    case = repo.get(case_id)
    if not case:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found.")
    drugs, aes = suggest_default_keywords_from_case(case)
    return {"drug_terms": drugs, "ae_terms": aes}


@router.post("/{case_id}/literature/search", response_model=CaseRecord)
async def search_case_literature_4mrr(case_id: str, payload: Literature4MRRSearchRequest) -> CaseRecord:
    """Run 문헌검색기4MRR ([의심약물명 + 이상사례명]) — the ONLY step in MRRDrafter that uses AI (for abstract translation/summary)."""
    case = repo.get(case_id)
    if not case:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found.")

    cfg = get_settings()
    llm = None
    if payload.ai_mode != "none":
        llm = get_llm_provider(allow_fallback_to_mock=True)

    try:
        result = await run_literature_search_4mrr(
            case,
            site=payload.site,
            drug_terms=payload.drug_terms,
            ae_terms=payload.ae_terms,
            date_from=_parse_iso_date(payload.date_from),
            date_to=_parse_iso_date(payload.date_to),
            free_full_text=payload.free_full_text,
            max_results=max(1, min(payload.max_results, 200)),
            ai_mode=payload.ai_mode,
            llm=llm,
            ncbi_email=cfg.ncbi_email,
            ncbi_api_key=cfg.ncbi_api_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"문헌 검색 중 오류가 발생했습니다: {exc}") from exc

    case.medical_assessment.pubmed = result
    case.medical_assessment.literature_summary_bullets = []
    if case.status == "extracted":
        case.status = "screened"
    repo.save(case)
    return case


@router.post("/{case_id}/literature/select", response_model=CaseRecord)
async def select_case_literature_numbers(case_id: str, payload: LiteratureSelectionRequest) -> CaseRecord:
    """Apply user-entered literature numbers (from reviewed Excel) into CaseRecord."""
    case = repo.get(case_id)
    if not case:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found.")

    raw_input = payload.selected_numbers if payload.selected_numbers is not None else (payload.numbers_text or "")
    apply_selected_article_numbers(case, raw_input)
    if case.status == "extracted":
        case.status = "in_review"
    repo.save(case)
    return case


@router.post("/{case_id}/pubmed-screen", response_model=CaseRecord)
async def screen_case_pubmed(case_id: str, payload: PubMedSearchRequest) -> CaseRecord:
    """Legacy endpoint preserved for backward compatibility."""
    case = repo.get(case_id)
    if not case:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found.")

    llm = get_llm_provider(force_mock=payload.use_mock_llm, allow_fallback_to_mock=True)
    case.medical_assessment = await run_pubmed_screening(
        case,
        llm,
        custom_query=payload.custom_query,
        max_results=payload.max_results,
    )
    if case.status == "extracted":
        case.status = "screened"
    repo.save(case)
    return case
