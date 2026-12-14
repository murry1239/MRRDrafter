"""FastAPI routes for E2B(R3) validation and PV08B-V03 MRR (.docx) / ICH E2B(R3) (.xml) export."""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from app.exporters.e2b_xml.builder import build_e2b_r3_xml
from app.exporters.e2b_xml.validator import validate_case_for_e2b_r3
from app.exporters.mrr.pv08b_renderer import build_mrr_filename, render_pv08b_mrr_docx
from app.schemas.case import ExportValidationResult
from app.services.lit_search_4mrr import build_literature_excel_bytes
from app.storage.repository import CaseRepository


router = APIRouter(prefix="/api/cases", tags=["export"])
repo = CaseRepository()


def _content_disposition(filename: str) -> str:
    ascii_fallback = filename.encode("ascii", "ignore").decode("ascii").strip() or "MRRDrafter_Export"
    utf8_encoded = quote(filename)
    return f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{utf8_encoded}'


@router.get("/{case_id}/validate-e2b", response_model=ExportValidationResult)
async def validate_e2b(case_id: str) -> ExportValidationResult:
    case = repo.get(case_id)
    if not case:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found.")
    return validate_case_for_e2b_r3(case)


@router.get("/{case_id}/export/json")
async def export_case_json(case_id: str) -> Response:
    """Download the 100% locally parsed Pydantic Case/E2B JSON."""
    case = repo.get(case_id)
    if not case:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found.")

    payload = case.model_dump(exclude={"source_document": {"raw_pages", "markdown_text"}})
    import json

    json_bytes = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    protocol = case.e2b.study.c_5_3_sponsor_study_number or case.case_id
    filename = f"SAE_JSON_{protocol}_{case.case_id}.json"
    return Response(
        content=json_bytes,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": _content_disposition(filename)},
    )


@router.get("/{case_id}/export/literature-excel")
async def export_literature_excel(case_id: str) -> Response:
    """Download 문헌검색기4MRR search results as LTR-ID 2-sheet Excel (.xlsx) with 번호 1..N."""
    case = repo.get(case_id)
    if not case:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found.")

    xlsx_bytes, filename = build_literature_excel_bytes(case)
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": _content_disposition(filename)},
    )


@router.get("/{case_id}/export/mrr-docx")
async def export_mrr_docx(case_id: str) -> Response:
    case = repo.get(case_id)
    if not case:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found.")

    docx_bytes = render_pv08b_mrr_docx(case)
    filename = build_mrr_filename(case)

    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": _content_disposition(filename)},
    )


@router.get("/{case_id}/export/e2b-xml")
async def export_e2b_xml(case_id: str) -> Response:
    case = repo.get(case_id)
    if not case:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found.")

    validation = validate_case_for_e2b_r3(case)
    xml_bytes = build_e2b_r3_xml(case)

    protocol = case.e2b.study.c_5_3_sponsor_study_number or case.case_id
    filename = f"ICSR_E2B_R3_{protocol}_{case.case_id}.xml"
    return Response(
        content=xml_bytes,
        media_type="application/xml; charset=utf-8",
        headers={
            "Content-Disposition": _content_disposition(filename),
            "X-E2B-Valid": "true" if validation.is_valid_for_e2b else "false",
            "X-E2B-Error-Count": str(validation.error_count),
            "X-E2B-Warning-Count": str(validation.warning_count),
        },
    )
