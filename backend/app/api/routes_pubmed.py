"""FastAPI routes for PubMed literature search and 3-element medical assessment."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.schemas.case import CaseRecord
from app.services.literature_screener import run_pubmed_screening
from app.services.llm.factory import get_llm_provider
from app.storage.repository import CaseRepository


router = APIRouter(prefix="/api/cases", tags=["pubmed"])
repo = CaseRepository()


class PubMedSearchRequest(BaseModel):
    custom_query: Optional[str] = None
    max_results: Optional[int] = 8
    use_mock_llm: bool = False


@router.post("/{case_id}/pubmed-screen", response_model=CaseRecord)
async def screen_case_pubmed(case_id: str, payload: PubMedSearchRequest) -> CaseRecord:
    """Trigger live NCBI PubMed E-utilities search & evidence screening for a case."""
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
