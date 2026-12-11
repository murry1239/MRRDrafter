"""FastAPI routes for E2B(R3) validation and MRR (.docx) / ICH E2B(R3) (.xml) export."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from app.exporters.e2b_xml.builder import build_e2b_r3_xml
from app.exporters.e2b_xml.validator import validate_case_for_e2b_r3
from app.exporters.mrr.docxtpl_renderer import DocxTplMRRRenderer
from app.exporters.mrr.view_model import build_mrr_view_model
from app.schemas.case import ExportValidationResult
from app.storage.repository import CaseRepository


router = APIRouter(prefix="/api/cases", tags=["export"])
repo = CaseRepository()


@router.get("/{case_id}/validate-e2b", response_model=ExportValidationResult)
async def validate_e2b(case_id: str) -> ExportValidationResult:
    case = repo.get(case_id)
    if not case:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found.")
    return validate_case_for_e2b_r3(case)


@router.get("/{case_id}/export/mrr-docx")
async def export_mrr_docx(case_id: str) -> Response:
    case = repo.get(case_id)
    if not case:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found.")

    view_model = build_mrr_view_model(case)
    renderer = DocxTplMRRRenderer()
    docx_bytes = renderer.render(view_model)

    filename = f"MRR_Draft_{case.case_id}.docx"
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{case_id}/export/e2b-xml")
async def export_e2b_xml(case_id: str) -> Response:
    case = repo.get(case_id)
    if not case:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found.")

    validation = validate_case_for_e2b_r3(case)
    xml_bytes = build_e2b_r3_xml(case)

    filename = f"ICSR_E2B_R3_{case.case_id}.xml"
    return Response(
        content=xml_bytes,
        media_type="application/xml; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-E2B-Valid": "true" if validation.is_valid_for_e2b else "false",
            "X-E2B-Error-Count": str(validation.error_count),
            "X-E2B-Warning-Count": str(validation.warning_count),
        },
    )
