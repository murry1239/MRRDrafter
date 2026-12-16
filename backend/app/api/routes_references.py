"""선택 문헌 원문(오픈액세스) 로컬 저장·수동 첨부·열기 및 문헌별 로컬 AI 추출 API."""
from __future__ import annotations

import json

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, StreamingResponse

from app.config import get_settings
from app.schemas.case import CaseRecord
from app.services import local_literature, reference_store
from app.services.local_narrative import LocalAIError, check_settings
from app.storage.repository import CaseRepository

router = APIRouter(prefix="/api/cases", tags=["references"])
repo = CaseRepository()


def _case(case_id: str) -> CaseRecord:
    case = repo.get(case_id)
    if not case:
        raise HTTPException(status_code=404, detail=f"Case {case_id} not found.")
    return case


def _article(case: CaseRecord, number: int):
    for a in case.medical_assessment.pubmed.articles:
        if a.number == number and a.selected_for_mrr:
            return a
    raise HTTPException(status_code=404, detail=f"선택된 문헌 #{number} 이(가) 없습니다.")


@router.post("/{case_id}/references/fetch", response_model=CaseRecord)
async def fetch_references(case_id: str) -> CaseRecord:
    """선택된 문헌의 오픈액세스 원문(PMC → Unpaywall)을 data/cases/{id}/references/ 에 저장. 실패 시 '초록만 사용'."""
    case = _case(case_id)
    ref_dir = repo.references_dir(case_id)
    for art in local_literature.selected_articles(case):
        if art.fulltext_status == "pdf" and art.fulltext_source == "수동 첨부":
            continue  # 사용자가 직접 첨부한 PDF는 유지
        await reference_store.fetch_fulltext(art, ref_dir)
    repo.save(case)
    return case


@router.post("/{case_id}/references/{number}/upload", response_model=CaseRecord)
async def upload_reference_pdf(case_id: str, number: int, file: UploadFile = File(...)) -> CaseRecord:
    case = _case(case_id)
    art = _article(case, number)
    try:
        reference_store.save_manual_pdf(art, repo.references_dir(case_id), await file.read())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    art.extraction, art.extraction_basis = {}, None  # 새 원문 → 재추출 필요
    repo.save(case)
    return case


@router.get("/{case_id}/references/{number}/file")
async def open_reference_file(case_id: str, number: int, kind: str = Query(default="pdf", pattern="^(pdf|xml)$")):
    case = _case(case_id)
    art = _article(case, number)
    path = reference_store.resolve_file(art, repo.references_dir(case_id, create=False), kind)
    if not path:
        raise HTTPException(status_code=404, detail="저장된 원문 파일이 없습니다.")
    media = "application/pdf" if kind == "pdf" else "application/xml"
    return FileResponse(path, media_type=media, filename=path.name, content_disposition_type="inline")


@router.post("/{case_id}/literature-survey/extract")
async def extract_literature(case_id: str) -> StreamingResponse:
    """선택 문헌을 1편씩 로컬 Ollama(127.0.0.1)로 구조화 추출(NDJSON). 입력은 약물·AE·인과성 평가·발췌문뿐."""
    case = _case(case_id)
    if case.narratives.narrative_mode == "manual":
        raise HTTPException(status_code=409, detail="'로컬 AI 미사용'이 선택되어 있습니다. 사용으로 바꾼 뒤 실행하세요.")
    missing = local_literature.readiness(case)
    if missing:
        raise HTTPException(status_code=400, detail=" / ".join(missing))
    try:
        check_settings(get_settings())
    except LocalAIError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    ref_dir = repo.references_dir(case_id, create=False)

    async def gen():
        try:
            async for ev in local_literature.stream_extraction(case, ref_dir):
                yield json.dumps(ev, ensure_ascii=False) + "\n"
                if ev.get("done"):
                    repo.save(case)  # 문헌 1편 단위로 저장(중단돼도 보존)
        except LocalAIError as exc:
            yield json.dumps({"error": str(exc)}, ensure_ascii=False) + "\n"
        except Exception as exc:
            yield json.dumps({"error": f"로컬 Ollama 실행 상태를 확인해 주세요. ({type(exc).__name__})"}, ensure_ascii=False) + "\n"

    return StreamingResponse(gen(), media_type="application/x-ndjson")
