"""로컬 AI(Ollama, 기본 qwen3:4b)로 국문·영문 Case Narrative 초안을 스트리밍 작성한다.

원칙
- 파이프라인의 마지막 단계(1단계 파싱 확정 → 중대성·인과성·예상성 평가 → 문헌검색·선택)가 끝난 뒤에만 호출한다.
- 주소는 127.0.0.1/localhost 만 허용한다(외부 전송 금지). ':cloud' 태그 모델은 차단한다.
- 입력에 없는 날짜·수치·약물·병력을 만들지 못하게 프롬프트로 제한하고, 결과를 코드로 한 번 더 검사해 경고한다.
- 사용자가 확정한 중대성·인과성·예상성 결론은 입력으로만 전달하고 AI가 바꾸지 못한다(초안은 별도 필드에 저장).
"""

from __future__ import annotations

import json
import re
from typing import AsyncIterator
from urllib.parse import urlparse

import httpx

from app.config import Settings, get_settings
from app.schemas.case import CaseRecord
from app.services.egress_guard import log_egress

_LOOPBACK = {"127.0.0.1", "localhost", "::1"}
MAX_INPUT_CHARS = 3200   # num_ctx 4096 토큰 중 입력 몫(한글은 글자당 토큰이 큼) — 초과 시 우선순위 낮은 섹션부터 줄임
NUM_CTX = 4096
NUM_PREDICT = {"ko": 700, "en": 500, "lit": 650, "ext": 450}  # CPU(약 3토큰/초)에서 응답 시간이 무한정 길어지지 않게 상한
_REASONING_START = re.compile(r"^\s*(okay|ok[,.]|let'?s|let me|first[,.]|hmm|alright|the user|i need to|so[,.]|<think>)", re.I)

SYSTEM_PROMPT_KO = """당신은 제약회사 약물감시(PV) 의학 검토 보조자입니다. 아래 [입력 자료]만 근거로 Medical Review Report에 들어갈 '국문 Case Narrative' 초안을 작성하세요.

[반드시 지킬 규칙]
1. 입력 자료에 없는 날짜, 수치, 용량, 약물명, 병력, 검사값, 병원명을 절대 만들지 마세요. 모르면 '확인되지 않음'이라고 쓰세요.
2. 날짜와 숫자는 입력에 적힌 그대로 옮기세요. 계산하거나 바꾸지 마세요.
3. [사용자 확정 평가]의 중대성·인과성·예상성 결론을 그대로 서술하세요. 결론을 바꾸거나 새로 판단하지 마세요.
4. 문헌은 [선택 문헌]에 있는 것만, 제목·저널·연도를 그대로 언급하고, 입력에 적힌 요약 범위 안에서만 근거로 쓰세요.
5. 구성: ① 시간순 경과 ② 검사·처치 ③ 회복 경과 ④ 사용자 평가 및 선택 문헌 근거. 간결한 문어체 4~6문단.
6. 서술문 본문만 출력하세요. 머리말·설명·마크다운 표는 쓰지 마세요."""

SYSTEM_PROMPT_EN = """You are a pharmacovigilance medical writing assistant. Using ONLY the [INPUT] below, draft the English Case Narrative for a Medical Review Report.

RULES (must follow):
1. Never invent any date, number, dose, drug, medical history, lab value or site name that is not in the input. If unknown write "not available".
2. Copy dates and numbers exactly as given. Do not calculate or change them.
3. State the seriousness, causality and expectedness conclusions in [USER-CONFIRMED ASSESSMENT] exactly as given. Do not change or re-judge them.
4. Mention only the literature listed in [SELECTED LITERATURE] (title, journal, year as given) and only within the summary provided.
5. Structure: (1) chronological course (2) tests and treatment (3) recovery course (4) user assessment and literature basis. 4-6 concise paragraphs.
6. Output the narrative text only. No headings, preface, or markdown tables."""


class LocalAIError(RuntimeError):
    """사용자에게 그대로 보여줄 안내 메시지를 담는 오류."""


# ---------------------------------------------------------------------------
# 설정 검증
# ---------------------------------------------------------------------------
def check_settings(cfg: Settings) -> tuple[str, str]:
    base = cfg.ollama_base_url.strip().rstrip("/")
    host = (urlparse(base).hostname or "").lower()
    if host not in _LOOPBACK:
        raise LocalAIError("로컬 AI 주소는 127.0.0.1(localhost)만 사용할 수 있습니다. .env의 OLLAMA_BASE_URL을 확인하세요.")
    model = cfg.ollama_model.strip()
    if not model or ":cloud" in model.lower() or model.lower().endswith("-cloud"):
        raise LocalAIError("클라우드 실행 모델(':cloud' 태그)은 외부로 데이터가 전송되므로 사용할 수 없습니다. .env의 OLLAMA_MODEL을 로컬 모델(예: qwen3:4b)로 지정하세요.")
    return base, model


# ---------------------------------------------------------------------------
# 사전 조건
# ---------------------------------------------------------------------------
def readiness(case: CaseRecord) -> list[str]:
    """마지막 단계 진입 조건. 비어 있으면 준비 완료."""
    ma = case.medical_assessment
    missing: list[str] = []
    if not case.e2b.reactions or not case.e2b.drugs:
        missing.append("1단계 파싱 결과(이상사례·약물)가 없습니다")
    if ma.seriousness.is_serious is None:
        missing.append("중대성 평가가 완료되지 않았습니다")
    if not (ma.relatedness.who_umc_category or ma.relatedness.binary_category):
        missing.append("인과성 평가가 완료되지 않았습니다")
    if not ma.expectedness.category:
        missing.append("예상성 평가가 완료되지 않았습니다")
    if not (ma.pubmed.searched_at or ma.pubmed.articles):
        missing.append("문헌 검색이 실행되지 않았습니다")
    return missing


# ---------------------------------------------------------------------------
# 입력 구성 (확정 JSON → 압축 텍스트)
# ---------------------------------------------------------------------------
def _d(v: str | None) -> str:
    if not v:
        return "미상"
    return f"{v[:4]}-{v[4:6]}-{v[6:8]}" if len(v) == 8 and v.isdigit() else v


def build_input(case: CaseRecord, lang: str = "ko") -> str:
    """우선순위 높은 섹션부터 담고, 길이 제한을 넘으면 낮은 순위(문헌→병용약→검사)부터 줄인다."""
    e = case.e2b
    ma = case.medical_assessment
    pt = e.patient
    sex = {"1": "남성", "2": "여성"}.get(pt.d_5_sex or "", "성별 미상")
    age = f"{int(pt.d_2_2a_age_value)}세" if pt.d_2_2a_age_value is not None else "연령 미상"

    basic = [f"[대상자] {sex}, {age}" + (f", 체중 {pt.d_3_body_weight_kg}kg" if pt.d_3_body_weight_kg else "")]
    if e.study.c_5_3_sponsor_study_number:
        basic.append(f"과제: {e.study.c_5_3_sponsor_study_number}")
    mh = [m.condition_en or m.condition_verbatim or m.condition_ko or "" for m in pt.d_7_1_r_medical_history]
    basic.append("병력: " + (", ".join(m for m in mh if m) or "없음/미기재"))

    ae_lines = []
    for r in e.reactions:
        ser = ", ".join(r.e_i_3_2_seriousness.active_labels()) or "기준 미기재"
        ae_lines.append(
            f"- {r.term_en or r.term_ko or r.e_i_1_1a_verbatim_term}: 발현 {_d(r.e_i_4_start_date)}, 종료 {_d(r.e_i_5_end_date)}, "
            f"결과코드 {r.e_i_7_outcome or '미상'}, 정도 {r.severity_grade or '미기재'}, 중대성기준 {ser}")
    drug_lines = []
    for d in [x for x in e.drugs if x.g_k_1_characterization in ("1", "3")]:
        dos = d.g_k_4_r_dosage[0] if d.g_k_4_r_dosage else None
        drug_lines.append(
            f"- 의심약물 {d.g_k_2_2_medicinal_product_name}" + (
                f": {dos.dosage_text or ''} {dos.route or ''}, 투여 {_d(dos.start_date)}~{_d(dos.end_date)}" if dos else "")
            + f", 조치 코드 {d.g_k_8_action_taken or '미상'}")
    concom = [x.g_k_2_2_medicinal_product_name for x in e.drugs if x.g_k_1_characterization == "2" and x.g_k_2_2_medicinal_product_name]
    labs = [f"- {_d(t.f_r_1_test_date)} {t.f_r_2_1_test_name}: {t.f_r_3_2_result_value or t.f_r_3_4_unstructured_result or ''} {t.f_r_3_3_result_unit or ''}".rstrip()
            for t in e.tests_and_procedures]

    rel = ma.relatedness.who_umc_category or ma.relatedness.binary_category
    assess = [
        f"- 중대성: {'중대' if ma.seriousness.is_serious else '비중대'}" + (f" ({', '.join(ma.seriousness.criteria)})" if ma.seriousness.criteria else ""),
        f"- 인과성: {rel}", f"- 예상성: {ma.expectedness.category}",
    ]
    for label, txt in (("중대성 근거", ma.seriousness.rationale), ("인과성 근거", ma.relatedness.rationale), ("예상성 근거", ma.expectedness.rationale)):
        if txt and txt.strip():
            assess.append(f"- {label}: {txt.strip()[:300]}")
    lit = []
    for a in [x for x in ma.pubmed.articles if x.selected_for_mrr]:
        summ = (a.abstract_ko or a.abstract or "").strip().replace("\n", " ")[:260]
        lit.append(f"- #{a.number} {a.title_ko or a.title} ({a.journal}, {a.pub_year}): {summ}")

    def assemble(n_lit: int, n_con: int, n_lab: int) -> str:
        parts = ["\n".join(basic), "[이상사례]\n" + "\n".join(ae_lines), "[의심약물]\n" + "\n".join(drug_lines),
                 "[사용자 확정 평가]\n" + "\n".join(assess)]
        if labs[:n_lab]:
            parts.append("[검사]\n" + "\n".join(labs[:n_lab]))
        if concom[:n_con]:
            parts.append("[병용약물] " + ", ".join(concom[:n_con]))
        if lit[:n_lit]:
            parts.append("[선택 문헌]\n" + "\n".join(lit[:n_lit]))
        return "\n\n".join(parts)

    n_lit, n_con, n_lab = len(lit), min(len(concom), 15), min(len(labs), 20)
    text = assemble(n_lit, n_con, n_lab)
    while len(text) > MAX_INPUT_CHARS and (n_lit or n_con or n_lab):
        if n_lit > 1:
            n_lit -= 1
        elif n_con > 0:
            n_con = max(0, n_con - 5)
        elif n_lab > 5:
            n_lab -= 3
        elif n_lit > 0:
            n_lit -= 1
        else:
            n_lab = 0
        text = assemble(n_lit, n_con, n_lab)
    if lang == "en":
        text = (text.replace("[대상자]", "[SUBJECT]").replace("[이상사례]", "[ADVERSE EVENTS]").replace("[의심약물]", "[SUSPECT DRUGS]")
                .replace("[사용자 확정 평가]", "[USER-CONFIRMED ASSESSMENT]").replace("[검사]", "[TESTS]")
                .replace("[병용약물]", "[CONCOMITANT]").replace("[선택 문헌]", "[SELECTED LITERATURE]"))
    return text


# ---------------------------------------------------------------------------
# 결과 검사
# ---------------------------------------------------------------------------
def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)?", text or ""))


def verify_draft(source: str, draft: str) -> list[str]:
    warnings = []
    extra = sorted(_numbers(draft) - _numbers(source))
    if extra:
        warnings.append(f"입력에 없는 숫자/날짜가 포함되었습니다: {', '.join(extra[:10])}")
    if re.search(r"[\u4e00-\u9fff\u3040-\u30ff]", draft):
        warnings.append("한자/일본어 문자가 섞여 있습니다. 확인 후 수정하세요.")
    return warnings


# ---------------------------------------------------------------------------
# 스트리밍
# ---------------------------------------------------------------------------
async def stream_chat(system: str, user: str, *, cfg: Settings, lang: str = "ko") -> AsyncIterator[str]:
    base, model = check_settings(cfg)
    log_egress(f"local-ollama@{urlparse(base).netloc}", "narrative_stream", items=1, chars=len(user), note="로컬 처리(외부 전송 아님)")
    body = {
        "model": model, "stream": True, "think": False, "keep_alive": "10m",
        "options": {"num_ctx": NUM_CTX, "temperature": 0.2, "num_predict": NUM_PREDICT.get(lang, 600)},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user + "\n\n/no_think"}],
    }
    timeout = httpx.Timeout(connect=5.0, read=180.0, write=30.0, pool=5.0)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream("POST", f"{base}/api/chat", json=body) as resp:
                if resp.status_code == 404:
                    raise LocalAIError(f"모델 '{model}'이 설치되어 있지 않습니다. 터미널에서 `ollama pull {model}` 을 실행하세요.")
                if resp.status_code >= 400:
                    raise LocalAIError(f"로컬 Ollama가 오류를 반환했습니다(HTTP {resp.status_code}). 로컬 Ollama 실행 상태를 확인해 주세요.")
                in_think = False
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if obj.get("error"):
                        raise LocalAIError(f"로컬 Ollama 오류: {obj['error']}")
                    piece = (obj.get("message") or {}).get("content", "")
                    # 일부 모델이 <think> 블록을 내보내면 화면에 노출하지 않음
                    if "<think>" in piece:
                        in_think = True
                    if in_think:
                        if "</think>" in piece:
                            in_think = False
                            piece = piece.split("</think>", 1)[1]
                        else:
                            continue
                    if piece:
                        yield piece
                    if obj.get("done"):
                        break
    except (httpx.ConnectError, httpx.ConnectTimeout):
        raise LocalAIError("로컬 Ollama에 연결할 수 없습니다. 로컬 Ollama 실행 상태를 확인해 주세요. (Ollama 앱 실행 후 다시 시도)") from None
    except httpx.ReadTimeout:
        raise LocalAIError("로컬 Ollama 응답 시간이 초과되었습니다. 모델 로딩/CPU 지연일 수 있습니다. 로컬 Ollama 실행 상태를 확인하고 다시 시도하세요.") from None
    except httpx.HTTPError as exc:
        raise LocalAIError(f"로컬 Ollama 통신 오류({type(exc).__name__}). 로컬 Ollama 실행 상태를 확인해 주세요.") from None


async def stream_narratives(case: CaseRecord, cfg: Settings | None = None, langs: tuple[str, ...] = ("ko", "en")) -> AsyncIterator[dict]:
    """NDJSON 이벤트: {lang, delta} … {lang, done, warnings} … {finished} | {error}."""
    cfg = cfg or get_settings()
    base, model = check_settings(cfg)
    for lang, system in (("ko", SYSTEM_PROMPT_KO), ("en", SYSTEM_PROMPT_EN)):
        if lang not in langs:
            continue
        src = build_input(case, lang)
        user = (f"[입력 자료]\n{src}" if lang == "ko" else f"[INPUT]\n{src}")
        buf = []
        checked = False
        async for piece in stream_chat(system, user, cfg=cfg, lang=lang):
            buf.append(piece)
            if not checked and len("".join(buf)) >= 25:
                checked = True
                if _REASONING_START.match("".join(buf)):
                    raise LocalAIError(
                        f"모델 '{model}'이 서술문 대신 추론 과정을 출력했습니다(사고(thinking) 전용 모델로 보입니다). "
                        "비사고 모델을 사용하세요: `ollama pull qwen3:4b-instruct` 후 .env의 OLLAMA_MODEL=qwen3:4b-instruct")
            yield {"lang": lang, "delta": piece}
        text = "".join(buf).strip()
        if not text:
            raise LocalAIError("로컬 AI가 빈 응답을 반환했습니다. 다시 시도하세요.")
        warns = verify_draft(src, text)
        if lang == "ko":
            case.narratives.case_narrative_ko_ai = text
            case.narratives.ai_narrative_warnings = warns
        else:
            case.narratives.case_narrative_en_ai = text
            case.narratives.ai_narrative_warnings += [f"(영문) {w}" for w in warns]
        yield {"lang": lang, "done": True, "warnings": warns}
    case.narratives.ai_narrative_model = f"ollama · {model}"
    yield {"finished": True, "model": f"ollama · {model}"}
