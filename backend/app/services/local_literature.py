"""[문헌조사] 초안 생성 — 로컬 Ollama(127.0.0.1) 전용.

입력은 (1) 의심약물 성분명(G.k.2.3.r), (2) 이상사례명(E.i.1.1a/MedDRA), (3) 사용자가 작성한 인과성 등급·근거,
(4) 사용자가 번호로 선택한 문헌의 서지·초록 뿐이다. 환자 식별/경과/검사/병력 등은 프롬프트에 넣지 않는다.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import AsyncIterator
from urllib.parse import urlparse

from app.config import Settings, get_settings
from app.schemas.case import CaseRecord
from app.services import reference_store
from app.services.local_narrative import (
    _REASONING_START, LocalAIError, check_settings, stream_chat,
)

MAX_INPUT_CHARS = 3000
ABSTRACT_CHARS = 900  # 문헌 1건당 초록 상한(문헌 수가 많으면 균등 축소)

SYSTEM_PROMPT = """당신은 제약회사 약물감시(PV) 의학 검토 보조자입니다. 아래 [입력 자료]만 근거로 MRR의 '[문헌조사]' 본문 초안을 한국어로 작성하세요.
목적: 의심약물과 이상사례 사이의 인과관계(relatedness)를 선택 문헌으로 뒷받침하는 것입니다.

[반드시 지킬 규칙]
1. 선택 문헌에 적힌 내용만 근거로 쓰세요. 문헌에 없는 발생률·빈도·수치·기전·병태생리·연구대상 수를 절대 만들지 마세요.
2. 발생률/빈도(%, 건수, 비교위험도 등)가 문헌에 있으면 숫자를 그대로 인용하고, 없으면 '해당 문헌에 발생률 수치 미기재'라고 쓰세요.
3. 병태생리·작용기전이 문헌에 있으면 요약하고, 없으면 '해당 문헌에 기전 미기재'라고 쓰세요.
4. [사용자 인과성 평가]의 등급과 근거를 바꾸거나 새로 판단하지 마세요. 그 의학적 이유가 문헌 근거와 어떻게 연결되는지(지지/불충분/상충)를 문헌 번호 [1], [2]로 표시하며 서술하세요.
5. 문헌 번호는 [선택 문헌]의 번호만 사용하세요. 목록에 없는 문헌·저자·PMID를 만들지 마세요. 참고문헌 목록은 출력하지 마세요(시스템이 별도로 붙입니다).
6. 구성: ① 약물-이상사례 연관성(문헌별) ② 발생률/빈도 ③ 병태생리/기전 ④ 인과성 평가와 문헌 근거의 연결. 간결한 문어체.
7. 본문만 출력하세요. 머리말·설명·마크다운 표·'[References]'는 쓰지 마세요."""


def suspect_substances(case: CaseRecord) -> list[str]:
    """의심약물(G.k.1=1/3)의 성분명(G.k.2.3.r). 없으면 제품명으로 대체."""
    names: list[str] = []
    for d in case.e2b.drugs:
        if d.g_k_1_characterization not in ("1", "3"):
            continue
        subs = [s.substance_name for s in d.g_k_2_3_r_substances if s.substance_name]
        for n in (subs or [d.g_k_2_2_medicinal_product_name]):
            if n and n not in names:
                names.append(n.strip())
    return names


def event_terms(case: CaseRecord) -> list[str]:
    out: list[str] = []
    for r in case.e2b.reactions:
        t = r.term_en or r.e_i_1_1a_verbatim_term or r.term_ko
        if t and t not in out:
            out.append(t.strip())
    return out


def selected_articles(case: CaseRecord):
    arts = [a for a in case.medical_assessment.pubmed.articles if a.selected_for_mrr]
    return sorted(arts, key=lambda a: (a.number is None, a.number or 0))


def readiness(case: CaseRecord) -> list[str]:
    ma = case.medical_assessment
    missing: list[str] = []
    if not suspect_substances(case):
        missing.append("의심약물 성분명(G.k.2.3.r)이 없습니다")
    if not event_terms(case):
        missing.append("이상사례명(E.i.1.1a)이 없습니다")
    if not (ma.relatedness.who_umc_category or ma.relatedness.binary_category):
        missing.append("인과성 등급이 선택되지 않았습니다")
    if not ma.relatedness.rationale.strip():
        missing.append("인과성 평가 근거가 작성되지 않았습니다")
    if not selected_articles(case):
        missing.append("4단계에서 선택된 문헌이 없습니다")
    return missing


def build_input(case: CaseRecord) -> tuple[str, dict[int, str]]:
    """프롬프트 입력(PII 없음)과 {문헌번호: 라벨}. 환자·경과·검사·병력은 포함하지 않는다."""
    ma = case.medical_assessment
    grade = ma.relatedness.who_umc_category or ma.relatedness.binary_category
    arts = selected_articles(case)
    per = max(250, min(ABSTRACT_CHARS, (MAX_INPUT_CHARS - 900) // max(len(arts), 1)))
    head = [
        "[의심약물 성분명] " + ", ".join(suspect_substances(case)),
        "[이상사례명] " + ", ".join(event_terms(case)),
        f"[사용자 인과성 평가] 등급: {grade}",
        "근거: " + re.sub(r"\s+", " ", ma.relatedness.rationale.strip())[:700],
    ]
    lit, labels = [], {}
    for i, a in enumerate(arts, start=1):
        labels[i] = a.title
        head_line = f"[{i}] {a.title} ({a.journal}, {a.pub_year}" + (f", {a.study_type}" if a.study_type else "") + ")"
        if a.extraction:  # 문헌별 구조화 추출 결과(전문 발췌/초록 기반)가 있으면 이를 우선 사용
            body = " / ".join(f"{k}: {v}" for k, v in a.extraction.items() if v)[:per]
            lit.append(f"{head_line}\n추출({a.extraction_basis or '초록'}): {body}")
        else:
            abstract = re.sub(r"\s+", " ", (a.abstract_ko or a.abstract or "").strip())[:per]
            lit.append(f"{head_line}\n초록: {abstract or '(초록 없음)'}")
    return "\n".join(head) + "\n\n[선택 문헌]\n" + "\n".join(lit), labels


_NUM = re.compile(r"\d+(?:[.,]\d+)?")


def verify_draft(source: str, draft: str, n_articles: int) -> list[str]:
    warns: list[str] = []
    src_nums = set(_NUM.findall(source))
    new = sorted({n for n in _NUM.findall(re.sub(r"\[\d+\]", "", draft)) if n not in src_nums})
    if new:
        warns.append("입력에 없는 숫자가 포함되었습니다(발생률·수치 확인 필요): " + ", ".join(new[:10]))
    bad = sorted({int(n) for n in re.findall(r"\[(\d+)\]", draft) if not 1 <= int(n) <= n_articles})
    if bad:
        warns.append("선택 문헌 범위를 벗어난 문헌 번호가 인용되었습니다: " + ", ".join(map(str, bad)))
    if re.search(r"[\u4e00-\u9fff]", draft):
        warns.append("한자가 포함되어 있습니다. 검토하세요.")
    return warns


async def stream_literature(case: CaseRecord, cfg: Settings | None = None) -> AsyncIterator[dict]:
    """NDJSON 이벤트: {delta} … {done, warnings} … {finished, model} | (예외 LocalAIError)."""
    cfg = cfg or get_settings()
    base, model = check_settings(cfg)
    src, _ = build_input(case)
    n = len(selected_articles(case))
    buf: list[str] = []
    checked = False
    async for piece in stream_chat(SYSTEM_PROMPT, f"[입력 자료]\n{src}", cfg=cfg, lang="lit"):
        buf.append(piece)
        if not checked and len("".join(buf)) >= 25:
            checked = True
            if _REASONING_START.match("".join(buf)):
                raise LocalAIError(
                    f"모델 '{model}'이 본문 대신 추론 과정을 출력했습니다. 비사고 모델을 사용하세요: "
                    "`ollama pull qwen3:4b-instruct` 후 .env의 OLLAMA_MODEL=qwen3:4b-instruct")
        yield {"delta": piece}
    text = "".join(buf).strip()
    if not text:
        raise LocalAIError("로컬 AI가 빈 응답을 반환했습니다. 다시 시도하세요.")
    m = re.search(r"(?im)^\s*\[?References\]?\s*:?\s*$", text)  # 참고문헌은 시스템이 부착
    if m:
        text = text[: m.start()].strip()
    warns = verify_draft(src, text, n)
    case.medical_assessment.literature_survey_text = text
    case.medical_assessment.literature_survey_warnings = warns
    case.medical_assessment.literature_survey_model = f"ollama · {model}"
    yield {"done": True, "warnings": warns, "text": text}
    yield {"finished": True, "model": f"ollama · {model}"}


# ---------------------------------------------------------------------------
# 문헌별 구조화 추출 (전문 발췌 → 로컬 Ollama)
# ---------------------------------------------------------------------------
EXTRACT_LABELS = ["약물-이상사례 관련성 요약", "발생률/빈도", "병태생리/기전", "인과관계 평가 근거 연결"]
NO_INCIDENCE = "해당 문헌에 발생률 수치 미기재"
NO_MECHANISM = "해당 문헌에 기전 미기재"

EXTRACT_PROMPT = f"""당신은 약물감시(PV) 문헌 검토 보조자입니다. [발췌문]은 선택된 1편의 논문에서 로컬 프로그램이 뽑은 일부이며 [초록]과 본문 문단이 섞여 있습니다. 이 발췌문에 적힌 내용만으로 아래 4개 항목을 한국어로 작성하세요.

[규칙]
1. 발췌문에 없는 발생률·빈도·수치·기전·대상자 수를 절대 추측하거나 만들지 마세요.
2. '발생률/빈도'는 발췌문에 명시된 수치(%, 인년당 발생률, 비교군 대비 위험비 등)를 그대로 옮기고 끝에 근거 위치를 (초록) 또는 (본문)으로 표기하세요. 수치가 없으면 정확히 '{NO_INCIDENCE}'라고만 쓰세요.
3. '병태생리/기전'은 발췌문에 기술된 기전만 요약하세요. 없으면 정확히 '{NO_MECHANISM}'라고만 쓰세요.
4. '인과관계 평가 근거 연결'은 [사용자 인과성 평가]를 바꾸거나 새로 판단하지 말고, 이 논문이 그 평가를 지지하는지/불충분한지/상충하는지를 의학적 사유와 함께 쓰세요.
5. 각 항목은 1~2문장. 아래 형식의 4줄만 출력하세요.

약물-이상사례 관련성 요약: ...
발생률/빈도: ...
병태생리/기전: ...
인과관계 평가 근거 연결: ..."""


def parse_extraction(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for label in EXTRACT_LABELS:
        m = re.search(rf"{re.escape(label)}\s*[:：]\s*(.+?)(?=\n\s*(?:{{}})\s*[:：]|\Z)".format("|".join(map(re.escape, EXTRACT_LABELS))), text, re.S)
        if m:
            out[label] = re.sub(r"\s+", " ", m.group(1)).strip()
    return out


def build_extract_input(case: CaseRecord, art, ref_dir: Path) -> tuple[str, str]:
    """(프롬프트 입력, 근거 구분). 환자정보 없음: 성분명·AE명·인과성 등급/근거·발췌문뿐."""
    ma = case.medical_assessment
    grade = ma.relatedness.who_umc_category or ma.relatedness.binary_category
    paras = reference_store.load_paragraphs(art, ref_dir) if art.fulltext_status in ("pdf", "xml") else []
    excerpt = reference_store.select_excerpt(art.abstract or "", paras, suspect_substances(case), event_terms(case)) if paras \
        else re.sub(r"\s+", " ", (art.abstract or "").strip())[:2500]
    basis = "전문 발췌" if paras else "초록"
    head = (f"[의심약물 성분명] {', '.join(suspect_substances(case))}\n[이상사례명] {', '.join(event_terms(case))}\n"
            f"[사용자 인과성 평가] 등급: {grade} / 근거: {re.sub(chr(10), ' ', ma.relatedness.rationale.strip())[:400]}\n"
            f"[논문] {art.title} ({art.journal}, {art.pub_year})\n")
    return head + f"[발췌문({basis})]\n{excerpt or '(내용 없음)'}", basis


async def stream_extraction(case: CaseRecord, ref_dir: Path, cfg: Settings | None = None) -> AsyncIterator[dict]:
    """선택 문헌을 1편씩 추출. NDJSON: {number, delta} … {number, done, basis, extraction, warnings} … {finished}."""
    cfg = cfg or get_settings()
    _, model = check_settings(cfg)
    for art in selected_articles(case):
        src, basis = build_extract_input(case, art, ref_dir)
        buf: list[str] = []
        checked = False
        async for piece in stream_chat(EXTRACT_PROMPT, src, cfg=cfg, lang="ext"):
            buf.append(piece)
            if not checked and len("".join(buf)) >= 25:
                checked = True
                if _REASONING_START.match("".join(buf)):
                    raise LocalAIError(f"모델 '{model}'이 추론 과정을 출력했습니다. 비사고 모델(qwen3:4b-instruct)을 사용하세요.")
            yield {"number": art.number, "delta": piece}
        text = "".join(buf).strip()
        ext = parse_extraction(text)
        if not ext:
            raise LocalAIError("로컬 AI 응답에서 추출 항목을 읽지 못했습니다. 다시 시도하세요.")
        warns = verify_draft(src, " ".join(ext.values()), 0)
        warns = [w for w in warns if "문헌 번호" not in w]
        art.extraction, art.extraction_basis, art.extraction_warnings = ext, basis, warns
        yield {"number": art.number, "done": True, "basis": basis, "extraction": ext, "warnings": warns}
    yield {"finished": True, "model": f"ollama · {model}"}
