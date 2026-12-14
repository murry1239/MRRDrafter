"""FastAPI routes for SAE PDF upload, Test Mode execution, and HITL case management."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from app.config import get_settings
from app.schemas.case import CaseRecord
from app.services.excel_parser import build_deterministic_narratives, extract_cases_from_excel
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
    from app.api.routes_pubmed import _resolve_consensus_api_key
    from app.storage.ai_settings import resolve_effective_llm_config

    cfg = get_settings()
    eff_provider, eff_model, eff_key, eff_source = resolve_effective_llm_config(cfg)
    has_key = bool(eff_key)
    return {
        "app": "MRRDrafter_0.2",
        "parsing_mode": "zero_ai_zero_pii_local",
        "ai_scope": "literature_search_4mrr_only",
        "configured_llm_provider": eff_provider,
        "configured_llm_model": eff_model,
        "has_active_api_key": has_key,
        "key_source": eff_source,
        "effective_mode": eff_provider if (has_key or eff_provider == "mock") else "mock_fallback",
        "pubmed_email_configured": bool(cfg.ncbi_email),
        "consensus_api_key_configured": bool(_resolve_consensus_api_key()),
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
    run_pubmed: bool = Query(default=False, description="Optionally run PubMed screening after local extraction"),
    use_mock_llm: bool = Query(default=False, description="Force deterministic mock LLM for optional PubMed"),
) -> CaseRecord:
    """Upload a single SAE Report PDF -> 100% Zero-AI & Zero-PII local Python (pdfplumber + Pydantic) JSON parsing."""
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="PDF 파일(.pdf)만 업로드할 수 있습니다. (Excel 파일은 엑셀 업로드를 사용해 주세요.)")

    pdf_bytes = await file.read()
    if not pdf_bytes:
        raise HTTPException(status_code=400, detail="업로드된 PDF 파일이 비어 있습니다.")

    try:
        case = await extract_case_from_pdf(pdf_bytes, file.filename, llm=None, is_sample_mode=False)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail=f"로컬 PDF 파싱 중 오류가 발생했습니다 ({type(exc).__name__}): {exc}",
        ) from exc

    repo.save_upload(case.case_id, file.filename, pdf_bytes)

    if run_pubmed:
        llm = get_llm_provider(force_mock=use_mock_llm, allow_fallback_to_mock=True)
        try:
            case.medical_assessment = await run_pubmed_screening(case, llm)
            case.status = "screened"
        except Exception as exc:
            case.medical_assessment.pubmed.source_status = "api_error"
            case.medical_assessment.pubmed.error_message = f"문헌 스크리닝 중 오류 발생: {exc}"

    repo.save(case)
    return case


@router.post("/upload-excel", response_model=list[CaseRecord])
async def upload_sae_excel(
    file: UploadFile = File(...),
) -> list[CaseRecord]:
    """Upload a multi-SAE CDMS Excel workbook (.xlsx) -> 100% Zero-AI & Zero-PII local openpyxl + Pydantic parsing."""
    if not file.filename or not file.filename.lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(status_code=400, detail="Excel 파일(.xlsx)만 업로드할 수 있습니다.")

    excel_bytes = await file.read()
    if not excel_bytes:
        raise HTTPException(status_code=400, detail="업로드된 Excel 파일이 비어 있습니다.")

    try:
        cases = extract_cases_from_excel(excel_bytes, file.filename)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail=f"로컬 Excel 파싱 중 오류가 발생했습니다 ({type(exc).__name__}): {exc}",
        ) from exc

    for c in cases:
        repo.save(c)
    if cases:
        repo.save_upload(cases[0].case_id, file.filename, excel_bytes)
    return cases


@router.post("/test-mode", response_model=CaseRecord)
async def run_test_mode_sample(
    run_pubmed: bool = Query(default=False, description="Optionally run PubMed screening on the sample case"),
    use_mock_llm: bool = Query(default=False, description="Force mock LLM for optional PubMed"),
) -> CaseRecord:
    """Load sample CDMS SAE Report PDF (templates/sae_samples/) and execute 100% Zero-AI local parsing."""
    filename, pdf_bytes = _load_test_mode_pdf()
    case = await extract_case_from_pdf(pdf_bytes, filename, llm=None, is_sample_mode=True)
    repo.save_upload(case.case_id, filename, pdf_bytes)

    if run_pubmed:
        llm = get_llm_provider(force_mock=use_mock_llm, allow_fallback_to_mock=True)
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
    """Regenerate EN/KO narratives 100% locally (Zero-AI & Zero-PII) from structured E2B JSON."""
    case = repo.get(case_id)
    if not case:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found.")
    rebuilt = build_deterministic_narratives(
        case.e2b,
        existing_ko=case.narratives.case_narrative_ko,
        reporter_comment=case.narratives.h_2_reporter_comments,
    )
    case.narratives.h_1_case_narrative_en = rebuilt.h_1_case_narrative_en
    if not case.narratives.case_narrative_ko.strip():
        case.narratives.case_narrative_ko = rebuilt.case_narrative_ko
    repo.save(case)
    return case


@router.delete("")
async def delete_all_cases() -> dict:
    """Delete all saved SAE cases and uploaded source files (preserves AI settings)."""
    deleted_count = repo.delete_all()
    return {"deleted_count": deleted_count}


@router.delete("/{case_id}")
async def delete_case(case_id: str) -> dict:
    if not repo.delete(case_id):
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found.")
    return {"deleted": case_id}
