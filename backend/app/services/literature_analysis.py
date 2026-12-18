"""[문헌조사] 분석 — [문헌검색기4MRR]와 같은 외부 AI 엔진(사용자가 설정한 LLM)으로 수행.

외부로 나가는 데이터는 4단계(문헌검색기4MRR) + 5단계(인과성·예측성 평가) 입력 중 '화이트리스트 필터'를 통과한 아래 필드뿐이다(Zero-PII):
  - drug_substances : 4단계 [문헌검색기4MRR]에서 실제 검색에 사용한 의심약물명 (미검색 시 추출 의심약물 성분명 G.k.2.3.r fallback)
  - adverse_events  : 4단계 [문헌검색기4MRR]에서 실제 검색에 사용한 이상사례명 (미검색 시 추출 이상사례명 E.i.1.1a fallback)
  - causality       : 5단계 1. 인과성 평가의 등급 + 의학적 사유(날짜 마스킹, 식별값 검사)
  - expectedness    : 5단계 2. 예측성 평가의 판정 + 참조유형 + 사유(날짜 마스킹, 식별값 검사; 허가사항 갱신일 등 원시 날짜는 미전송)
  - literature      : 번호·제목·저널·연도·본문 텍스트(공개 문헌 전문 발췌 또는 초록)
피험자번호·이니셜·생년월일·기관명·연구자·의뢰자 관리번호·Case Narrative 원문 등은 프롬프트 구성 코드가 접근조차 하지 않으며,
케이스의 식별값이 (사유/검색어/문헌 텍스트에) 섞여 있으면 차단 또는 제외한다.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from pathlib import Path
from typing import AsyncIterator, Callable, Iterable, Optional

import httpx

from app.schemas.assessment import PubMedArticle
from app.schemas.case import CaseRecord
from app.services import reference_store
from app.services.egress_guard import _MAX_TERM_LEN, _PATTERNS, extract_case_forbidden_tokens, log_egress
from app.services.llm.base import BaseLLMProvider

_log = logging.getLogger("mrrdrafter.literature")

TASK = "lit_4mrr_analyze"
FULLTEXT_MAX_CHARS = 15000  # 문헌당 전달 상한: 핵심 발생률/기전/결과 문단 위주의 로컬 발췌(LLM 지연 단축)
LLM_CALL_TIMEOUT_SEC = 75.0  # LLM 1회 호출 제한 시간
LLM_MAX_RETRIES = 1  # 일시적 타임아웃/5xx/네트워크 오류에 한해 최대 1회 재시도
TOTAL_SUMMARY_TIMEOUT_SEC = 210.0  # 문헌조사 작성 전체 하드 데드라인
FULLTEXT_CONCURRENCY = 3  # 전문 문헌 LLM 병렬 호출 상한
FETCH_CONCURRENCY = 4  # 원문 다운로드 병렬 상한
FETCH_PHASE_TIMEOUT_SEC = 90.0  # 원문 다운로드 단계 상한(분석 시간을 남기기 위함)
ABSTRACT_BATCH_MAX = 10  # 한 번의 배치 호출에 담는 초록 문헌 수 상한(출력 토큰 초과 방지)
ABSTRACT_MAX_CHARS = 6000
NO_INCIDENCE = "해당 문헌에 발생률 수치 미기재"
NO_MECHANISM = "해당 문헌에 기전 미기재"
LABELS = ["약물-이상사례 관련성 요약", "발생률/빈도", "병태생리/기전", "인과관계 평가 근거 연결"]

# 외부 AI 요청 본문에 허용되는 필드(이 외의 키가 있으면 전송 차단)
ALLOWED_TOP_FIELDS = frozenset({"drug_substances", "adverse_events", "causality", "expectedness", "literature"})
ALLOWED_CAUSALITY_FIELDS = frozenset({"grade", "rationale"})
ALLOWED_EXPECTEDNESS_FIELDS = frozenset({"category", "reference_type", "rationale"})
ALLOWED_LITERATURE_FIELDS = frozenset({"number", "title", "journal", "year", "source", "text"})
# 초록 배치 요청: 단일 "literature" 대신 허용 필드만 가진 항목들의 "literatures" 목록
ALLOWED_BATCH_TOP_FIELDS = (ALLOWED_TOP_FIELDS - {"literature"}) | {"literatures"}

_DATE = _PATTERNS["날짜"]
_BLOCK_PATTERNS = {k: v for k, v in _PATTERNS.items() if k != "날짜"}

SYSTEM_PROMPT = f"""You are a pharmacovigilance literature reviewer. The input consists strictly of (a) Step 4 searched suspect drug name(s) "drug_substances" and adverse event term(s) "adverse_events", (b) the selected public paper in "literature", and (c) the reviewer's Step 5 assessments: "causality" (grade, rationale) and "expectedness" (category, reference_type, rationale). Analyse ONLY the single paper given in "literature" strictly focusing on the relationship between the target suspect drug(s) and the target adverse event(s), and relate it to the reviewer's causality (and, when given, expectedness) assessment. Write the survey strictly from these inputs.

STRICT RULES
1. Use only what is written in literature.text. Never invent or estimate incidence, frequency, risk ratios, sample sizes or mechanisms. Copy numbers exactly as written.
2. incidence.text: quote/summarise the figures stated in the paper (%, incidence rate, risk ratio, etc.) relevant to the target drug(s) in "drug_substances" and adverse event(s) in "adverse_events". incidence.location is "초록" if the figure is in the abstract part ([ABSTRACT]) or "본문" if in the body part. If the paper gives no figure, set incidence.text to "{NO_INCIDENCE}" and location to "미기재".
3. mechanism: summarise the pathophysiology/mechanism described in the paper for the target drug(s) and adverse event(s); if none, write "{NO_MECHANISM}".
4. Do not change or re-judge the reviewer's causality grade or expectedness judgment. In causality_link explain how this paper supports / is insufficient for / conflicts with the reviewer's medical rationale (and expectedness rationale if given), and state "stance" as one of support, insufficient, conflict.
5. Base and anchor all fields (relatedness, incidence, mechanism, causality_link) explicitly on the suspect drug name(s) in "drug_substances" and adverse event term(s) in "adverse_events" provided in the input JSON. Answer in Korean (keep the provided drug names, adverse event terms, MedDRA terms and numbers as written). Be concise: 1-3 sentences per field.
6. Return ONLY a JSON object:
{{"relatedness": str, "incidence": {{"text": str, "location": "초록"|"본문"|"미기재"}}, "mechanism": str, "causality_link": str, "stance": "support"|"insufficient"|"conflict"}}"""


BATCH_SYSTEM_PROMPT = f"""You are a pharmacovigilance literature reviewer. The input consists strictly of (a) Step 4 searched suspect drug name(s) "drug_substances" and adverse event term(s) "adverse_events", (b) several selected public papers in the list "literatures" (each with its "number"), and (c) the reviewer's Step 5 assessments: "causality" (grade, rationale) and "expectedness" (category, reference_type, rationale). Analyse EACH paper in "literatures" independently, strictly focusing on the relationship between the target suspect drug(s) and the target adverse event(s), and relate it to the reviewer's causality (and, when given, expectedness) assessment. Analyse ALL papers in ONE response.

STRICT RULES
1. For each paper use only what is written in that paper's text. Never invent or estimate incidence, frequency, risk ratios, sample sizes or mechanisms. Copy numbers exactly as written. Never mix facts between papers.
2. incidence.text: quote/summarise the figures stated in the paper (%, incidence rate, risk ratio, etc.) relevant to the target drug(s) in "drug_substances" and adverse event(s) in "adverse_events". incidence.location is "초록" if the figure is in the abstract part ([ABSTRACT]) or "본문" if in the body part. If the paper gives no figure, set incidence.text to "{NO_INCIDENCE}" and location to "미기재".
3. mechanism: summarise the pathophysiology/mechanism described in the paper for the target drug(s) and adverse event(s); if none, write "{NO_MECHANISM}".
4. Do not change or re-judge the reviewer's causality grade or expectedness judgment. In causality_link explain how the paper supports / is insufficient for / conflicts with the reviewer's medical rationale (and expectedness rationale if given), and state "stance" as one of support, insufficient, conflict.
5. Base and anchor all fields explicitly on the suspect drug name(s) in "drug_substances" and adverse event term(s) in "adverse_events". Answer in Korean (keep the provided drug names, adverse event terms, MedDRA terms and numbers as written). Be concise: 1-3 sentences per field.
6. Return ONLY a JSON object with exactly one item per paper, using the paper's "number":
{{"items": [{{"number": int, "relatedness": str, "incidence": {{"text": str, "location": "초록"|"본문"|"미기재"}}, "mechanism": str, "causality_link": str, "stance": "support"|"insufficient"|"conflict"}}]}}"""


class PayloadPolicyError(ValueError):
    """Zero-PII 화이트리스트 위반(전송 차단). 메시지는 사용자에게 그대로 표시."""


# ---------------------------------------------------------------------------
# 입력 필드 추출
# ---------------------------------------------------------------------------
def suspect_substances(case: CaseRecord) -> list[str]:
    names: list[str] = []
    for d in case.e2b.drugs:
        if d.g_k_1_characterization not in ("1", "3"):
            continue
        subs = [s.substance_name for s in d.g_k_2_3_r_substances if s.substance_name]
        for n in (subs or [d.g_k_2_2_medicinal_product_name]):
            if n and n.strip() not in names:
                names.append(n.strip())
    return names


def event_terms(case: CaseRecord) -> list[str]:
    out: list[str] = []
    for r in case.e2b.reactions:
        t = r.e_i_1_1a_verbatim_term or r.term_en or r.term_ko
        if t and t.strip() not in out:
            out.append(t.strip())
    return out


def _normalize_terms(raw: Optional[str | Iterable[str]]) -> list[str]:
    """쉼표 구분 문자열 또는 문자열 목록을 중복 없는 비어있지 않은 용어 목록으로 정규화한다."""
    if raw is None:
        return []
    items = [raw] if isinstance(raw, str) else list(raw)
    out: list[str] = []
    for item in items:
        if item is None:
            continue
        for part in str(item).split(","):
            t = re.sub(r"\s+", " ", part).strip()
            if t and t not in out:
                out.append(t)
    return out


def resolve_drug_terms(case: CaseRecord, search_drug_terms: Optional[str | Iterable[str]] = None) -> list[str]:
    """외부 AI에 전송할 의심약물명 결정: 1) 요청의 4단계 검색어 → 2) 저장된 4단계 검색어 → 3) 추출 의심약물 성분명 fallback."""
    explicit = _normalize_terms(search_drug_terms)
    if explicit:
        return explicit
    stored = _normalize_terms(case.medical_assessment.pubmed.drug_terms)
    if stored:
        return stored
    return suspect_substances(case)


def resolve_ae_terms(case: CaseRecord, search_ae_terms: Optional[str | Iterable[str]] = None) -> list[str]:
    """외부 AI에 전송할 이상사례명 결정: 1) 요청의 4단계 검색어 → 2) 저장된 4단계 검색어 → 3) 추출 이상사례명 fallback."""
    explicit = _normalize_terms(search_ae_terms)
    if explicit:
        return explicit
    stored = _normalize_terms(case.medical_assessment.pubmed.ae_terms)
    if stored:
        return stored
    return event_terms(case)


def selected_articles(case: CaseRecord) -> list[PubMedArticle]:
    arts = [a for a in case.medical_assessment.pubmed.articles if a.selected_for_mrr]
    return sorted(arts, key=lambda a: (a.number is None, a.number or 0))


def readiness(
    case: CaseRecord,
    *,
    drug_terms: Optional[str | Iterable[str]] = None,
    ae_terms: Optional[str | Iterable[str]] = None,
) -> list[str]:
    ma = case.medical_assessment
    missing: list[str] = []
    if not resolve_drug_terms(case, drug_terms):
        missing.append("의심약물명(4단계 검색어 또는 성분명 G.k.2.3.r)이 없습니다")
    if not resolve_ae_terms(case, ae_terms):
        missing.append("이상사례명(4단계 검색어 또는 E.i.1.1a)이 없습니다")
    if not (ma.relatedness.who_umc_category or ma.relatedness.binary_category):
        missing.append("인과성 등급이 선택되지 않았습니다")
    if not ma.relatedness.rationale.strip():
        missing.append("인과성 평가 근거가 작성되지 않았습니다")
    if not selected_articles(case):
        missing.append("4단계에서 선택된 문헌이 없습니다")
    return missing


# ---------------------------------------------------------------------------
# Zero-PII 화이트리스트 필터
# ---------------------------------------------------------------------------
def sanitize_user_text(text: str, case: CaseRecord, label: str) -> tuple[str, list[str]]:
    """사용자가 쓴 텍스트: 날짜는 마스킹, 식별값/이메일/전화/주민번호/피험자번호 패턴은 전송 차단."""
    t = re.sub(r"\s+", " ", text or "").strip()
    notes: list[str] = []
    if _DATE.search(t):  # 날짜는 (피험자번호 패턴 검사 전에) 먼저 마스킹
        t = _DATE.sub("[날짜 제외]", t)
        notes.append(f"{label}의 날짜는 외부 전송 전에 제외되었습니다.")
    low = t.lower()
    for lab, tok in extract_case_forbidden_tokens(case):
        if tok.lower() in low:
            raise PayloadPolicyError(f"{label}에 사례의 {lab} 정보가 포함되어 외부 AI 전송이 차단되었습니다. 해당 표현을 지운 뒤 다시 실행하세요.")
    for lab, pat in _BLOCK_PATTERNS.items():
        if pat.search(t):
            raise PayloadPolicyError(f"{label}에 {lab}로 보이는 값이 있어 외부 AI 전송이 차단되었습니다. 지운 뒤 다시 실행하세요.")
    return t, notes


def drop_identifying_paragraphs(paras: list[str], case: CaseRecord) -> list[str]:
    """공개 문헌 텍스트에 케이스 식별값이 우연히 들어 있으면 그 문단은 보내지 않는다."""
    toks = [tok.lower() for _, tok in extract_case_forbidden_tokens(case)]
    return [p for p in paras if not any(t in p.lower() for t in toks)]


def assert_payload_whitelisted(payload: dict) -> None:
    allowed_top = ALLOWED_BATCH_TOP_FIELDS if "literatures" in payload else ALLOWED_TOP_FIELDS
    if set(payload) - allowed_top:
        raise PayloadPolicyError(f"허용되지 않은 필드가 외부 AI 요청에 포함되었습니다: {sorted(set(payload) - allowed_top)}")
    lits = payload.get("literatures")
    if lits is not None:
        if not isinstance(lits, list) or any(not isinstance(x, dict) or set(x) - ALLOWED_LITERATURE_FIELDS for x in lits):
            raise PayloadPolicyError("문헌 목록 필드에 허용되지 않은 키가 있습니다.")
    if set(payload.get("causality", {})) - ALLOWED_CAUSALITY_FIELDS:
        raise PayloadPolicyError("인과성 필드에 허용되지 않은 키가 있습니다.")
    if set(payload.get("expectedness", {})) - ALLOWED_EXPECTEDNESS_FIELDS:
        raise PayloadPolicyError("예측성 필드에 허용되지 않은 키가 있습니다.")
    if set(payload.get("literature", {})) - ALLOWED_LITERATURE_FIELDS:
        raise PayloadPolicyError("문헌 필드에 허용되지 않은 키가 있습니다.")


def build_payload(
    case: CaseRecord,
    art: PubMedArticle,
    ref_dir: Path,
    *,
    drug_terms: Optional[str | Iterable[str]] = None,
    ae_terms: Optional[str | Iterable[str]] = None,
) -> tuple[dict, str, list[str]]:
    """(요청 payload, 근거 구분('전문 발췌'|'초록'), 안내 노트). 허용 필드만 조립한다."""
    ma = case.medical_assessment
    notes: list[str] = []
    rationale, n1 = sanitize_user_text(ma.relatedness.rationale, case, "인과성 평가 사유")
    notes += n1
    expectedness: Optional[dict[str, str]] = None
    exp = ma.expectedness
    if exp.category:
        exp_rationale, n_x = sanitize_user_text(exp.rationale, case, "예측성 평가 사유")
        notes += [n for n in n_x if n not in notes]
        expectedness = {"category": str(exp.category), "reference_type": str(exp.reference_type), "rationale": exp_rationale}
    substances: list[str] = []
    for x in resolve_drug_terms(case, drug_terms):
        cleaned, n_d = sanitize_user_text(x, case, "의심약물명")
        if len(x) > _MAX_TERM_LEN or len(cleaned) > _MAX_TERM_LEN:
            raise PayloadPolicyError(
                f"의심약물명 항목이 너무 깁니다({max(len(x), len(cleaned))}자 > {_MAX_TERM_LEN}자). "
                "문장이나 원문이 아닌 의심약물명 키워드만 입력해 주세요."
            )
        substances.append(cleaned)
        for note in n_d:
            if note not in notes:
                notes.append(note)
    events: list[str] = []
    for x in resolve_ae_terms(case, ae_terms):
        cleaned, n_e = sanitize_user_text(x, case, "이상사례명")
        if len(x) > _MAX_TERM_LEN or len(cleaned) > _MAX_TERM_LEN:
            raise PayloadPolicyError(
                f"이상사례명 항목이 너무 깁니다({max(len(x), len(cleaned))}자 > {_MAX_TERM_LEN}자). "
                "문장이나 원문이 아닌 이상사례명 키워드만 입력해 주세요."
            )
        events.append(cleaned)
        for note in n_e:
            if note not in notes:
                notes.append(note)

    abstract = re.sub(r"\s+", " ", art.abstract or "").strip()
    paras, boost = ([], set())
    if art.fulltext_status in ("pdf", "xml"):
        paras, boost = reference_store.load_paragraphs_boost(art, ref_dir)
    if paras:
        keep = drop_identifying_paragraphs(paras, case)
        if len(keep) != len(paras):  # 인덱스가 바뀌므로 boost 재계산
            boost = {i for i, p in enumerate(keep) if p in {paras[b] for b in boost}}
        text = reference_store.select_excerpt(abstract[:ABSTRACT_MAX_CHARS].replace("[초록]", ""), keep, substances, events,
                                              max_chars=FULLTEXT_MAX_CHARS, para_cap=3000, boost=boost, abstract_cap=ABSTRACT_MAX_CHARS)
        text = text.replace("[초록]", "[ABSTRACT]", 1)
        basis = "전문 발췌"
    else:
        text = f"[ABSTRACT] {abstract[:ABSTRACT_MAX_CHARS]}" if abstract else "[ABSTRACT] (초록 없음)"
        basis = "초록"
    payload = {
        "drug_substances": substances,
        "adverse_events": events,
        "causality": {"grade": str(ma.relatedness.who_umc_category or ma.relatedness.binary_category), "rationale": rationale},
        "literature": {"number": art.number, "title": art.title, "journal": art.journal, "year": art.pub_year,
                       "source": basis, "text": text},
    }
    if expectedness is not None:
        payload["expectedness"] = expectedness
    assert_payload_whitelisted(payload)
    return payload, basis, notes


# ---------------------------------------------------------------------------
# 분석 · 검증 · 초안 구성
# ---------------------------------------------------------------------------
_NUM = re.compile(r"\d+(?:[.,]\d+)?")


def verify_extraction(source_text: str, ext: dict[str, str]) -> list[str]:
    src_nums = set(_NUM.findall(source_text))
    warns: list[str] = []
    for key in ("발생률/빈도", "병태생리/기전"):
        new = sorted({n for n in _NUM.findall(re.sub(r"\(초록\)|\(본문\)", "", ext.get(key, ""))) if n not in src_nums})
        if new:
            warns.append(f"[{key}] 문헌 텍스트에 없는 숫자가 있습니다(확인 필요): {', '.join(new[:8])}")
    return warns


def normalize_result(raw: dict) -> dict[str, str]:
    inc = raw.get("incidence") if isinstance(raw.get("incidence"), dict) else {"text": raw.get("incidence", ""), "location": ""}
    inc_text = str(inc.get("text") or "").strip()
    loc = str(inc.get("location") or "").strip()
    if not inc_text or loc == "미기재" or "미기재" in inc_text:
        inc_txt_final = NO_INCIDENCE
    else:
        inc_txt_final = f"{inc_text} ({loc})" if loc in ("초록", "본문") else inc_text
    mech = str(raw.get("mechanism") or "").strip() or NO_MECHANISM
    stance = {"support": "지지", "insufficient": "불충분", "conflict": "상충"}.get(str(raw.get("stance") or "").lower(), "")
    link = str(raw.get("causality_link") or "").strip()
    return {
        LABELS[0]: str(raw.get("relatedness") or "").strip(),
        LABELS[1]: inc_txt_final,
        LABELS[2]: mech,
        LABELS[3]: (f"[{stance}] " if stance else "") + link,
    }


def compose_survey(articles: list[PubMedArticle]) -> str:
    """문헌별 구조화 추출 → [문헌조사] 본문(편집 가능한 초안). 참고문헌 목록은 렌더러가 별도로 붙인다."""
    lines: list[str] = []
    for a in articles:
        if not a.extraction:
            continue
        lines.append(f"[{a.number}] {a.journal}, {a.pub_year}" + (f" ({a.extraction_basis})" if a.extraction_basis else ""))
        for k in LABELS:
            if a.extraction.get(k):
                lines.append(f"- {k}: {a.extraction[k]}")
    return "\n".join(lines)




# ---------------------------------------------------------------------------
# LLM 호출: 호출당 타임아웃 · 최대 1회 재시도 · 전체 데드라인
# ---------------------------------------------------------------------------
class TotalDeadlineError(TimeoutError):
    """문헌조사 전체 제한 시간 초과(재시도 없음)."""


def _deadline_message() -> str:
    return (f"전체 문헌조사 제한 시간({int(TOTAL_SUMMARY_TIMEOUT_SEC)}초)을 초과했습니다. 완료된 문헌까지만 초안에 반영했습니다. "
            "원문 다운로드 옵션을 끄거나 선택 문헌 수를 줄인 뒤 다시 실행하세요.")


_RETRY_MSG = re.compile(r"\b(?:500|502|503|504)\b|UNAVAILABLE|DEADLINE_EXCEEDED|timed? ?out|timeout", re.I)


def is_retryable_error(exc: BaseException) -> bool:
    """일시적 타임아웃/5xx/네트워크 오류만 재시도. 정책 위반·400/401/403/404/429·인증 오류는 재시도하지 않는다."""
    if isinstance(exc, (PayloadPolicyError, PermissionError, TotalDeadlineError)):
        return False
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError, httpx.TransportError, ConnectionError)):
        return True
    flag = getattr(exc, "retryable", None)
    if isinstance(flag, bool):
        return flag
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if isinstance(status, int):
        return status >= 500
    return bool(_RETRY_MSG.search(str(exc)))


async def _call_llm_with_timeout_retry(
    llm: BaseLLMProvider,
    system: str,
    body: str,
    *,
    deadline: Optional[float] = None,
    stats: Optional[dict] = None,
) -> dict:
    """호출당 min(LLM_CALL_TIMEOUT_SEC, 남은 전체 시간) 타임아웃. 일시 오류 시 최대 LLM_MAX_RETRIES회 재시도.
    deadline: time.monotonic() 기준 절대 마감 시각."""
    attempt = 0
    while True:
        remaining = (deadline - time.monotonic()) if deadline is not None else LLM_CALL_TIMEOUT_SEC
        if remaining <= 0:
            raise TotalDeadlineError(_deadline_message())
        timeout = min(LLM_CALL_TIMEOUT_SEC, remaining)
        capped = timeout < LLM_CALL_TIMEOUT_SEC
        if stats is not None:
            stats["llm_calls"] = stats.get("llm_calls", 0) + 1
        try:
            return await asyncio.wait_for(llm.generate_json(system, body, task_name=TASK), timeout=timeout)
        except asyncio.TimeoutError as exc:
            if capped:
                raise TotalDeadlineError(_deadline_message()) from exc
            err: BaseException = TimeoutError(f"외부 AI 응답 시간 초과({int(LLM_CALL_TIMEOUT_SEC)}초)")
            err.__cause__ = exc
        except Exception as exc:
            if not is_retryable_error(exc):
                raise
            err = exc
        if attempt >= LLM_MAX_RETRIES:
            raise err
        attempt += 1
        _log.info("llm transient error, retry %d/%d (%s)", attempt, LLM_MAX_RETRIES, type(err).__name__)


def _log_llm_egress(llm: BaseLLMProvider, items: int, body: str) -> None:
    log_egress(f"{llm.provider_name}/{llm.model_name}", TASK, items=items, chars=len(body),
               note="화이트리스트 필드만(4단계 검색 약물명·AE명·공개 문헌 + 5단계 인과성·예측성)")


# ---------------------------------------------------------------------------
# 분석(단건 / 초록 배치)
# ---------------------------------------------------------------------------
async def _analyze_prebuilt(
    art: PubMedArticle,
    payload: dict,
    basis: str,
    notes: list[str],
    llm: BaseLLMProvider,
    *,
    deadline: Optional[float] = None,
    stats: Optional[dict] = None,
) -> list[str]:
    body = json.dumps(payload, ensure_ascii=False)
    _log_llm_egress(llm, 1, body)
    raw = await _call_llm_with_timeout_retry(llm, SYSTEM_PROMPT, body, deadline=deadline, stats=stats)
    if not isinstance(raw, dict) or not raw:
        raise RuntimeError("외부 AI가 빈 응답을 반환했습니다.")
    ext = normalize_result(raw)
    warns = notes + verify_extraction(payload["literature"]["text"], ext)
    art.extraction, art.extraction_basis, art.extraction_warnings = ext, basis, warns
    return warns


async def analyze_article(
    case: CaseRecord,
    art: PubMedArticle,
    ref_dir: Path,
    llm: BaseLLMProvider,
    *,
    drug_terms: Optional[str | Iterable[str]] = None,
    ae_terms: Optional[str | Iterable[str]] = None,
    deadline: Optional[float] = None,
    stats: Optional[dict] = None,
) -> list[str]:
    payload, basis, notes = build_payload(case, art, ref_dir, drug_terms=drug_terms, ae_terms=ae_terms)
    return await _analyze_prebuilt(art, payload, basis, notes, llm, deadline=deadline, stats=stats)


def build_batch_payload(prepared: list[tuple[PubMedArticle, dict, str, list[str]]]) -> dict:
    """초록 문헌 여러 건 → 하나의 화이트리스트 배치 payload (용어·인과성·예측성은 건마다 동일하므로 1회만 포함)."""
    first = prepared[0][1]
    payload: dict = {k: first[k] for k in ("drug_substances", "adverse_events", "causality")}
    if "expectedness" in first:
        payload["expectedness"] = first["expectedness"]
    payload["literatures"] = [p["literature"] for _, p, _, _ in prepared]
    assert_payload_whitelisted(payload)
    return payload


def _match_batch_items(raw: dict, arts: list[PubMedArticle]) -> dict[int, dict]:
    """응답 items를 문헌 번호로 매칭(번호가 없으면 개수가 같을 때 순서로 매칭). 반환: arts 인덱스 → item."""
    items = raw.get("items") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        return {}
    items = [x for x in items if isinstance(x, dict)]
    by_num: dict[int, dict] = {}
    for it in items:
        try:
            by_num.setdefault(int(it.get("number")), it)
        except (TypeError, ValueError):
            continue
    out: dict[int, dict] = {}
    for idx, art in enumerate(arts):
        if art.number is not None and art.number in by_num:
            out[idx] = by_num[art.number]
    if len(out) < len(arts) and len(items) == len(arts):
        for idx, it in enumerate(items):
            if it.get("number") is None:
                out.setdefault(idx, it)
    return out


async def _analyze_abstract_batch(
    prepared: list[tuple[PubMedArticle, dict, str, list[str]]],
    llm: BaseLLMProvider,
    *,
    deadline: float,
    stats: dict,
    t_start: float,
) -> list[dict]:
    """초록 문헌 N건을 1회 LLM 호출로 분석. 이벤트 목록 반환(문헌별 analyze 이벤트)."""
    arts = [a for a, _, _, _ in prepared]
    payload = build_batch_payload(prepared)
    body = json.dumps(payload, ensure_ascii=False)
    _log_llm_egress(llm, len(prepared), body)
    t0 = time.monotonic()
    raw = await _call_llm_with_timeout_retry(llm, BATCH_SYSTEM_PROMPT, body, deadline=deadline, stats=stats)
    matched = _match_batch_items(raw, arts)
    events: list[dict] = []
    for idx, (art, pl, basis, notes) in enumerate(prepared):
        item = matched.get(idx)
        if item is None:
            events.append({"stage": "analyze", "number": art.number, "error": "외부 AI 응답에 해당 문헌의 결과가 없습니다."})
            continue
        ext = normalize_result(item)
        warns = notes + verify_extraction(pl["literature"]["text"], ext)
        art.extraction, art.extraction_basis, art.extraction_warnings = ext, basis, warns
        events.append({"stage": "analyze", "number": art.number, "basis": basis, "warnings": warns,
                       "elapsed_sec": round(time.monotonic() - t_start, 1), "call_sec": round(time.monotonic() - t0, 1)})
    return events


def _has_local_fulltext(art: PubMedArticle, ref_dir: Path) -> bool:
    return art.fulltext_status in ("pdf", "xml") and any(
        reference_store.resolve_file(art, ref_dir, k) for k in ("xml", "pdf"))


async def stream_summary(
    case: CaseRecord,
    ref_dir: Path,
    llm: BaseLLMProvider,
    *,
    drug_terms: Optional[str | Iterable[str]] = None,
    ae_terms: Optional[str | Iterable[str]] = None,
    fetch_missing_fulltext: bool = False,
) -> AsyncIterator[dict]:
    """[저장 및 요약]: ① (선택) 미저장 원문 병렬 다운로드 ② 초록은 1회 배치·전문은 제한 병렬 외부 AI 분석 ③ [문헌조사] 초안 구성.

    기본(fetch_missing_fulltext=False)은 다운로드를 하지 않고 저장된 원문이 있으면 사용, 없으면 즉시 초록으로 분석한다."""
    t_start = time.monotonic()
    deadline = t_start + TOTAL_SUMMARY_TIMEOUT_SEC
    stats: dict = {"llm_calls": 0}
    mode = "fetch" if fetch_missing_fulltext else "fast"

    def el() -> float:
        return round(time.monotonic() - t_start, 1)

    arts = selected_articles(case)
    yield {"stage": "phase", "phase": "prepare", "message": "문헌 준비 중", "elapsed_sec": el()}

    # ① 원문 확보 (기본: 다운로드 없음)
    t_fetch = time.monotonic()
    to_fetch = [a for a in arts if a.fulltext_status is None] if fetch_missing_fulltext else []
    fetch_ids = {id(a) for a in to_fetch}
    for art in arts:
        if id(art) not in fetch_ids:
            yield {"stage": "fetch", "number": art.number, "status": art.fulltext_status or "abstract_only", "skipped": True}
    if to_fetch:
        yield {"stage": "phase", "phase": "fetch", "message": f"원문 다운로드 중({len(to_fetch)}건)", "elapsed_sec": el()}
        queue: asyncio.Queue = asyncio.Queue()

        async def _run_fetch() -> None:
            try:
                await reference_store.fetch_fulltexts_parallel(to_fetch, ref_dir, max_concurrency=FETCH_CONCURRENCY,
                                                               on_done=queue.put_nowait)
            finally:
                queue.put_nowait(None)

        fetch_task = asyncio.create_task(_run_fetch())
        fetch_deadline = t_fetch + min(FETCH_PHASE_TIMEOUT_SEC, TOTAL_SUMMARY_TIMEOUT_SEC)
        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=max(0.0, fetch_deadline - time.monotonic()))
                except asyncio.TimeoutError:
                    fetch_task.cancel()
                    break
                if item is None:
                    break
                yield {"stage": "fetch", "number": item.number, "status": item.fulltext_status}
        finally:
            if not fetch_task.done():
                fetch_task.cancel()
        for art in to_fetch:
            if art.fulltext_status is None:  # 제한 시간 내 완료되지 않음 → 초록 사용
                yield {"stage": "fetch", "number": art.number, "status": "abstract_only", "timeout": True}
    fetch_sec = round(time.monotonic() - t_fetch, 2)

    # ② 분석 대상 분류 + Zero-PII payload를 모든 LLM 호출 전에 먼저 구성(정책 위반 시 어떤 호출도 하지 않음)
    t_an = time.monotonic()
    fulltext_arts = [a for a in arts if _has_local_fulltext(a, ref_dir)]
    ft_ids = {id(a) for a in fulltext_arts}
    abstract_arts = [a for a in arts if id(a) not in ft_ids]

    async def _build(a: PubMedArticle):
        return a, *await asyncio.to_thread(build_payload, case, a, ref_dir, drug_terms=drug_terms, ae_terms=ae_terms)

    built = await asyncio.gather(*(_build(a) for a in arts))  # PayloadPolicyError는 그대로 전파
    prepared = {id(a): (a, pl, basis, notes) for a, pl, basis, notes in built}
    yield {"stage": "phase", "phase": "analyze", "message": f"AI 문헌조사 생성 중(초록 {len(abstract_arts)}건·전문 {len(fulltext_arts)}건)",
           "elapsed_sec": el()}

    errors: list[str] = []
    deadline_hit = False
    sem = asyncio.Semaphore(FULLTEXT_CONCURRENCY)

    async def _one_fulltext(a: PubMedArticle) -> list[dict]:
        async with sem:
            _, pl, basis, notes = prepared[id(a)]
            warns = await _analyze_prebuilt(a, pl, basis, notes, llm, deadline=deadline, stats=stats)
            return [{"stage": "analyze", "number": a.number, "basis": a.extraction_basis, "warnings": warns, "elapsed_sec": el()}]

    async def _abstract_group(group: list[PubMedArticle]) -> list[dict]:
        if len(group) == 1:  # 1건은 기존 단건 경로(호환)
            a = group[0]
            _, pl, basis, notes = prepared[id(a)]
            warns = await _analyze_prebuilt(a, pl, basis, notes, llm, deadline=deadline, stats=stats)
            return [{"stage": "analyze", "number": a.number, "basis": a.extraction_basis, "warnings": warns, "elapsed_sec": el()}]
        return await _analyze_abstract_batch([prepared[id(a)] for a in group], llm, deadline=deadline, stats=stats, t_start=t_start)

    jobs: list[tuple[list[PubMedArticle], "asyncio.Future"]] = []
    for a in fulltext_arts:
        jobs.append(([a], asyncio.ensure_future(_one_fulltext(a))))
    for i in range(0, len(abstract_arts), ABSTRACT_BATCH_MAX):
        grp = abstract_arts[i:i + ABSTRACT_BATCH_MAX]
        jobs.append((grp, asyncio.ensure_future(_abstract_group(grp))))
    owner = {id(fut): grp for grp, fut in jobs}
    # 완료되는 대로(as-completed) 이벤트를 흘려 UI가 실시간 갱신되도록 한다
    pending = {fut for _, fut in jobs}
    try:
        while pending:
            done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            for fut in sorted(done, key=lambda f: min((x.number or 0) for x in owner[id(f)])):
                grp = owner[id(fut)]
                try:
                    for ev in fut.result():
                        if ev.get("error"):
                            errors.append(f"#{ev['number']}: {ev['error']}")
                        yield ev
                except PayloadPolicyError:
                    raise
                except TotalDeadlineError as exc:
                    deadline_hit = True
                    for a in grp:
                        errors.append(f"#{a.number}: {exc}")
                        yield {"stage": "analyze", "number": a.number, "error": str(exc)}
                except Exception as exc:
                    for a in grp:
                        errors.append(f"#{a.number}: {exc}")
                        yield {"stage": "analyze", "number": a.number, "error": str(exc)}
    finally:
        for _, fut in jobs:
            if not fut.done():
                fut.cancel()
    analyze_sec = round(time.monotonic() - t_an, 2)

    yield {"stage": "phase", "phase": "compose", "message": "문헌조사 초안 구성 중", "elapsed_sec": el()}
    text = compose_survey(arts)
    ma = case.medical_assessment
    ma.literature_survey_text = text
    ma.literature_survey_model = f"{llm.provider_name}/{llm.model_name}"
    ma.literature_survey_warnings = [f"문헌 #{a.number}: {w}" for a in arts for w in a.extraction_warnings] + (
        [] if not deadline_hit else [_deadline_message()]) + [e for e in errors if not (deadline_hit and "제한 시간" in e)]
    total_sec = round(time.monotonic() - t_start, 2)
    timing = {"fetch_sec": fetch_sec, "analyze_sec": analyze_sec, "total_sec": total_sec, "mode": mode}
    _log.info("literature summary mode=%s selected_count=%d fulltext_count=%d abstract_count=%d fetch_sec=%.2f analyze_sec=%.2f "
              "total_sec=%.2f llm_calls=%d", mode, len(arts), len(fulltext_arts), len(abstract_arts), fetch_sec, analyze_sec,
              total_sec, stats["llm_calls"])
    yield {"finished": True, "text": text, "model": ma.literature_survey_model, "warnings": ma.literature_survey_warnings,
           "timing": timing}
