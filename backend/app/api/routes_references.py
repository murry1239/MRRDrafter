"""선택 문헌 원문(오픈액세스) 로컬 저장·수동 첨부·열기 및 외부 AI 기반 [저장 및 요약] API."""
from __future__ import annotations

import json
from typing import Optional

from fastapi import APIRouter, Body, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from app.schemas.case import CaseRecord
from app.services import literature_analysis, reference_store
from app.services.llm.factory import get_llm_provider
from app.storage.repository import CaseRepository

router = APIRouter(prefix="/api/cases", tags=["references"])
repo = CaseRepository()


class LiteratureSummarizeRequest(BaseModel):
    """5-3 [문헌조사 작성] 요청 본문: 4단계 문헌검색기4MRR에서 실제 검색에 사용한 약물명·이상사례명(선택)."""

    drug_terms: Optional[list[str] | str] = None
    ae_terms: Optional[list[str] | str] = None
    fetch_missing_fulltext: bool = False  # 기본 False = 빠른 모드(저장된 원문만 사용, 없으면 즉시 초록)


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
    targets = [
        art for art in literature_analysis.selected_articles(case)
        if not (art.fulltext_status == "pdf" and art.fulltext_source == "수동 첨부")  # 사용자가 직접 첨부한 PDF는 유지
    ]
    await reference_store.fetch_fulltexts_parallel(targets, ref_dir, max_concurrency=literature_analysis.FETCH_CONCURRENCY)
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


@router.post("/{case_id}/literature-survey/summarize")
async def summarize_literature(
    case_id: str,
    payload: Optional[LiteratureSummarizeRequest] = Body(default=None),
) -> StreamingResponse:
    """[저장 및 요약]: 선택 문헌 원문 저장 → 외부 AI([문헌검색기4MRR] 엔진)로 문헌별 분석 → [문헌조사] 초안 생성(NDJSON).
    외부 AI에는 화이트리스트 필드(4단계 검색 의심약물명·이상사례명 우선/미검색 시 추출값·인과성 등급/사유·공개 문헌)만 전송된다."""
    case = _case(case_id)
    req_drug_terms = payload.drug_terms if payload is not None else None
    req_ae_terms = payload.ae_terms if payload is not None else None
    req_fetch_missing = bool(payload.fetch_missing_fulltext) if payload is not None else False
    missing = literature_analysis.readiness(case, drug_terms=req_drug_terms, ae_terms=req_ae_terms)
    if missing:
        raise HTTPException(status_code=400, detail=" / ".join(missing))
    llm = get_llm_provider(allow_fallback_to_mock=True)
    if llm.provider_name == "mock":
        raise HTTPException(status_code=400, detail="외부 AI가 설정되어 있지 않습니다. 상단 'AI 설정'에서 문헌검색기4MRR용 AI 키를 먼저 설정하세요.")
    ref_dir = repo.references_dir(case_id)

    async def gen():
        try:
            async for ev in literature_analysis.stream_summary(
                case, ref_dir, llm, drug_terms=req_drug_terms, ae_terms=req_ae_terms,
                fetch_missing_fulltext=req_fetch_missing,
            ):
                yield json.dumps(ev, ensure_ascii=False) + "\n"
                if (ev.get("stage") and ev.get("stage") != "phase") or ev.get("finished"):
                    repo.save(case)
        except literature_analysis.PayloadPolicyError as exc:
            yield json.dumps({"error": str(exc)}, ensure_ascii=False) + "\n"
        except Exception as exc:
            yield json.dumps({"error": f"외부 AI 분석 중 오류({type(exc).__name__}): {exc}"}, ensure_ascii=False) + "\n"

    return StreamingResponse(gen(), media_type="application/x-ndjson")
