"""FastAPI routes for SAE PDF upload, Test Mode execution, and HITL case management."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from app.config import get_settings
from app.schemas.case import CaseRecord
from app.services.extractor import extract_case_from_pdf, refresh_case_checks
from app.services.literature_screener import run_pubmed_screening
from app.services.llm.factory import get_llm_provider
from app.services.sample_generator import SAMPLE_PDF_FILENAME, generate_sample_sae_pdf
from app.storage.repository import CaseRepository


router = APIRouter(prefix="/api/cases", tags=["cases"])
repo = CaseRepository()


class ApprovalPayload(BaseModel):
    reviewer_name: str
    reviewer_notes: Optional[str] = None
    approved_for_export: bool = True


@router.get("/system-status")
async def get_system_status() -> dict:
    from app.storage.ai_settings import resolve_effective_llm_config

    cfg = get_settings()
    eff_provider, eff_model, eff_key, eff_source = resolve_effective_llm_config(cfg)
    has_key = bool(eff_key)
    return {
        "app": "MRRDrafter_0.1",
        "configured_llm_provider": eff_provider,
        "configured_llm_model": eff_model,
        "has_active_api_key": has_key,
        "key_source": eff_source,
        "effective_mode": eff_provider if (has_key or eff_provider == "mock") else "mock_fallback",
        "pubmed_email_configured": bool(cfg.ncbi_email),
        "custom_mrr_template_active": bool(cfg.custom_mrr_template_path.strip()),
    }


@router.get("", response_model=list[CaseRecord])
async def list_cases() -> list[CaseRecord]:
    return repo.list_all()


def _load_test_mode_pdf() -> tuple[str, bytes]:
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[3]
    samples_dir = repo_root / "templates" / "sae_samples"
    if samples_dir.exists():
        pdfs = sorted(samples_dir.glob("*.pdf"))
        if pdfs:
            return pdfs[0].name, pdfs[0].read_bytes()
    return SAMPLE_PDF_FILENAME, generate_sample_sae_pdf()


@router.get("/sample-pdf")
async def download_sample_sae_pdf() -> Response:
    """Download the active sample CDMS SAE Report PDF."""
    filename, pdf_bytes = _load_test_mode_pdf()
    from urllib.parse import quote

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


@router.post("/upload", response_model=CaseRecord)
async def upload_sae_pdf(
    file: UploadFile = File(...),
    run_pubmed: bool = Query(default=True, description="Automatically run PubMed screening after extraction"),
    use_mock_llm: bool = Query(default=False, description="Force deterministic mock LLM"),
) -> CaseRecord:
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="PDF 파일(.pdf)만 업로드할 수 있습니다.")

    pdf_bytes = await file.read()
    if not pdf_bytes:
        raise HTTPException(status_code=400, detail="업로드된 PDF 파일이 비어 있습니다.")

    llm = get_llm_provider(force_mock=use_mock_llm, allow_fallback_to_mock=True)
    try:
        case = await extract_case_from_pdf(pdf_bytes, file.filename, llm, is_sample_mode=False)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail=f"PDF 파싱/추출 중 오류가 발생했습니다 ({type(exc).__name__}): {exc}",
        ) from exc

    repo.save_upload(case.case_id, file.filename, pdf_bytes)

    if run_pubmed:
        try:
            case.medical_assessment = await run_pubmed_screening(case, llm)
            case.status = "screened"
        except Exception as exc:
            case.medical_assessment.pubmed.source_status = "api_error"
            case.medical_assessment.pubmed.error_message = f"PubMed 스크리닝 중 오류 발생: {exc}"

    repo.save(case)
    return case


@router.post("/test-mode", response_model=CaseRecord)
async def run_test_mode_sample(
    run_pubmed: bool = Query(default=True, description="Run real NCBI PubMed screening on the sample case"),
    use_mock_llm: bool = Query(default=False, description="Force mock LLM even if API key exists"),
) -> CaseRecord:
    """Load sample CDMS SAE Report PDF (templates/sae_samples/) and execute the full pipeline."""
    filename, pdf_bytes = _load_test_mode_pdf()
    llm = get_llm_provider(force_mock=use_mock_llm, allow_fallback_to_mock=True)
    case = await extract_case_from_pdf(pdf_bytes, filename, llm, is_sample_mode=True)
    repo.save_upload(case.case_id, filename, pdf_bytes)

    if run_pubmed:
        case.medical_assessment = await run_pubmed_screening(case, llm)
        case.status = "screened"

    repo.save(case)
    return case


@router.get("/{case_id}", response_model=CaseRecord)
async def get_case(case_id: str) -> CaseRecord:
    case = repo.get(case_id)
    if not case:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found.")
    return case


@router.put("/{case_id}", response_model=CaseRecord)
async def update_case(case_id: str, updated: CaseRecord) -> CaseRecord:
    existing = repo.get(case_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found.")
    updated.case_id = case_id
    # Preserve raw PDF pages if omitted in client payload
    if not updated.source_document.raw_pages and existing.source_document.raw_pages:
        updated.source_document.raw_pages = existing.source_document.raw_pages
    if updated.status == "extracted":
        updated.status = "in_review"
    updated = refresh_case_checks(updated)
    repo.save(updated)
    return updated


@router.post("/{case_id}/approve", response_model=CaseRecord)
async def approve_case(case_id: str, payload: ApprovalPayload) -> CaseRecord:
    case = repo.get(case_id)
    if not case:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found.")
    case.review_metadata.reviewer_name = payload.reviewer_name.strip() or "Medical Reviewer"
    case.review_metadata.reviewer_notes = payload.reviewer_notes
    case.review_metadata.reviewed_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    case.review_metadata.approved_for_export = payload.approved_for_export
    case.status = "approved" if payload.approved_for_export else "in_review"
    case = refresh_case_checks(case)
    repo.save(case)
    return case


@router.post("/{case_id}/regenerate-narratives", response_model=CaseRecord)
async def regenerate_narratives(case_id: str) -> CaseRecord:
    case = repo.get(case_id)
    if not case:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found.")
    llm = get_llm_provider(allow_fallback_to_mock=True)
    result = await llm.generate_json(
        "You are a Pharmacovigilance Medical Writer. Rewrite concise, accurate English (h_1_case_narrative_en) and Korean (case_narrative_ko) narratives strictly from the provided verified E2B JSON without fabricating missing values. Return JSON with keys h_1_case_narrative_en and case_narrative_ko.",
        case.e2b.model_dump_json(indent=2),
        task_name="regenerate_narratives",
        context={"case_data": case.model_dump()},
    )
    if result.get("h_1_case_narrative_en"):
        case.narratives.h_1_case_narrative_en = str(result["h_1_case_narrative_en"])
    if result.get("case_narrative_ko"):
        case.narratives.case_narrative_ko = str(result["case_narrative_ko"])
    repo.save(case)
    return case


@router.delete("/{case_id}")
async def delete_case(case_id: str) -> dict:
    if not repo.delete(case_id):
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found.")
    return {"deleted": case_id}
