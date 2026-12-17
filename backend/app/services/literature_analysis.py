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

import json
import re
from pathlib import Path
from typing import AsyncIterator, Iterable, Optional

from app.schemas.assessment import PubMedArticle
from app.schemas.case import CaseRecord
from app.services import reference_store
from app.services.egress_guard import _MAX_TERM_LEN, _PATTERNS, extract_case_forbidden_tokens, log_egress
from app.services.llm.base import BaseLLMProvider

TASK = "lit_4mrr_analyze"
FULLTEXT_MAX_CHARS = 25000  # 문헌당 전달 상한(15,000~30,000자 범위)
ABSTRACT_MAX_CHARS = 6000
NO_INCIDENCE = "해당 문헌에 발생률 수치 미기재"
NO_MECHANISM = "해당 문헌에 기전 미기재"
LABELS = ["약물-이상사례 관련성 요약", "발생률/빈도", "병태생리/기전", "인과관계 평가 근거 연결"]

# 외부 AI 요청 본문에 허용되는 필드(이 외의 키가 있으면 전송 차단)
ALLOWED_TOP_FIELDS = frozenset({"drug_substances", "adverse_events", "causality", "expectedness", "literature"})
ALLOWED_CAUSALITY_FIELDS = frozenset({"grade", "rationale"})
ALLOWED_EXPECTEDNESS_FIELDS = frozenset({"category", "reference_type", "rationale"})
ALLOWED_LITERATURE_FIELDS = frozenset({"number", "title", "journal", "year", "source", "text"})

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
    if set(payload) - ALLOWED_TOP_FIELDS:
        raise PayloadPolicyError(f"허용되지 않은 필드가 외부 AI 요청에 포함되었습니다: {sorted(set(payload) - ALLOWED_TOP_FIELDS)}")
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


async def analyze_article(
    case: CaseRecord,
    art: PubMedArticle,
    ref_dir: Path,
    llm: BaseLLMProvider,
    *,
    drug_terms: Optional[str | Iterable[str]] = None,
    ae_terms: Optional[str | Iterable[str]] = None,
) -> list[str]:
    payload, basis, notes = build_payload(case, art, ref_dir, drug_terms=drug_terms, ae_terms=ae_terms)
    body = json.dumps(payload, ensure_ascii=False)
    log_egress(f"{llm.provider_name}/{llm.model_name}", TASK, items=1, chars=len(body), note="화이트리스트 필드만(4단계 검색 약물명·AE명·공개 문헌 + 5단계 인과성·예측성)")
    raw = await llm.generate_json(SYSTEM_PROMPT, body, task_name=TASK)
    if not isinstance(raw, dict) or not raw:
        raise RuntimeError("외부 AI가 빈 응답을 반환했습니다.")
    ext = normalize_result(raw)
    warns = notes + verify_extraction(payload["literature"]["text"], ext)
    art.extraction, art.extraction_basis, art.extraction_warnings = ext, basis, warns
    return warns


async def stream_summary(
    case: CaseRecord,
    ref_dir: Path,
    llm: BaseLLMProvider,
    *,
    drug_terms: Optional[str | Iterable[str]] = None,
    ae_terms: Optional[str | Iterable[str]] = None,
) -> AsyncIterator[dict]:
    """[저장 및 요약]: ① 원문 저장(PMC·Unpaywall, 실패 시 초록 폴백) ② 문헌별 외부 AI 분석 ③ [문헌조사] 초안 구성."""
    arts = selected_articles(case)
    for art in arts:
        if art.fulltext_status is None:
            await reference_store.fetch_fulltext(art, ref_dir)
        yield {"stage": "fetch", "number": art.number, "status": art.fulltext_status}
    errors: list[str] = []
    for art in arts:
        try:
            warns = await analyze_article(case, art, ref_dir, llm, drug_terms=drug_terms, ae_terms=ae_terms)
            yield {"stage": "analyze", "number": art.number, "basis": art.extraction_basis, "warnings": warns}
        except PayloadPolicyError:
            raise
        except Exception as exc:
            errors.append(f"#{art.number}: {exc}")
            yield {"stage": "analyze", "number": art.number, "error": str(exc)}
    text = compose_survey(arts)
    ma = case.medical_assessment
    ma.literature_survey_text = text
    ma.literature_survey_model = f"{llm.provider_name}/{llm.model_name}"
    ma.literature_survey_warnings = [f"문헌 #{a.number}: {w}" for a in arts for w in a.extraction_warnings] + errors
    yield {"finished": True, "text": text, "model": ma.literature_survey_model, "warnings": ma.literature_survey_warnings}
