"""FastAPI routes for 문헌검색기4MRR (ONLY AI-enabled step) & numbered literature selection."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
from typing import Literal, Optional

from dotenv import dotenv_values
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.config import get_settings
from app.schemas.assessment import PubMedSearchResult
from app.schemas.case import CaseRecord
from app.services.lit_search_4mrr import (
    AIMode,
    ConsensusAPIError,
    SearchSource,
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
    search_source: Optional[SearchSource] = None  # "pubmed" | "consensus"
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


def _resolve_consensus_api_key() -> str:
    cfg = get_settings()
    if cfg.consensus_api_key.strip():
        return cfg.consensus_api_key.strip()
    # Also check project-root / backend .env directly so edits take effect immediately
    repo_root = Path(__file__).resolve().parents[3]
    for env_path in (repo_root / ".env", repo_root / "backend" / ".env"):
        if env_path.exists():
            vals = dotenv_values(env_path)
            key = str(vals.get("CONSENSUS_API_KEY") or "").strip()
            if key:
                return key
    return ""


@router.get("/{case_id}/literature/default-keywords")
async def get_default_literature_keywords(case_id: str) -> dict:
    case = repo.get(case_id)
    if not case:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found.")
    drugs, aes = suggest_default_keywords_from_case(case)
    return {"drug_terms": drugs, "ae_terms": aes}


@router.post("/{case_id}/literature/search", response_model=CaseRecord)
async def search_case_literature_4mrr(case_id: str, payload: Literature4MRRSearchRequest) -> CaseRecord:
    """Run 문헌검색기4MRR single-source search (PubMed OR Consensus) — ONLY step that uses AI (abstract translation)."""
    case = repo.get(case_id)
    if not case:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found.")

    cfg = get_settings()
    llm = None
    if payload.ai_mode != "none":
        llm = get_llm_provider(allow_fallback_to_mock=True)

    resolved_source: SearchSource = (
        payload.search_source
        if payload.search_source in ("pubmed", "consensus")
        else ("consensus" if payload.site == "Consensus" else "pubmed")
    )
    effective_site: SiteId = "Consensus" if resolved_source == "consensus" else payload.site
    consensus_key = _resolve_consensus_api_key() if resolved_source == "consensus" else ""

    try:
        result = await run_literature_search_4mrr(
            case,
            search_source=resolved_source,
            site=effective_site,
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
            consensus_api_key=consensus_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (ConsensusAPIError, Exception) as exc:
        # Never crash the app; reset stale results from previous source and return clear error message
        searched_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        msg = str(exc) if isinstance(exc, ConsensusAPIError) else f"{effective_site} 문헌 검색 중 오류가 발생했습니다: {exc}"
        result = PubMedSearchResult(
            search_source=resolved_source,
            site=effective_site,
            drug_terms=[t.strip() for t in payload.drug_terms.split(",") if t.strip()],
            ae_terms=[t.strip() for t in payload.ae_terms.split(",") if t.strip()],
            date_from=payload.date_from,
            date_to=payload.date_to,
            ai_mode="none",
            selected_numbers=[],
            queries_used=[],
            searched_at=searched_at,
            source_status="api_error",
            error_message=msg,
            articles=[],
        )

    case.medical_assessment.pubmed = result
    case.medical_assessment.literature_summary_bullets = []
    case.medical_assessment.relatedness.supporting_pmids = []
    case.medical_assessment.expectedness.supporting_pmids = []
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
