"""외부 전송 가드: 외부로 나가는 데이터를 '공개 문헌 정보 + 비식별 약물/이상사례 키워드'로 엄격히 제한하고 기록한다.

1. assert_llm_task_allowed:
   - 외부 AI 호출을 문헌 초록 번역(`lit_4mrr_translate`)·선택 문헌 분석(`lit_4mrr_analyze`, 공개 문헌+비식별 약물/AE/인과성 사유만)·연결 테스트(`connection_test`)로만 화이트리스트 제한.
   - 그 외 태스크에서 외부 AI 호출 시도 시 즉시 PermissionError 발생.
2. extract_case_forbidden_tokens & validate_search_terms:
   - 피험자번호·날짜·이메일·전화번호 패턴 검증 (복합제 함량 예: 10/10, 50/500mg 오탐 방지).
   - 해당 CaseRecord의 실제 식별값(대상자번호, 과제번호, 관리번호, 연구자/보고자명, 기관명, 생년월일 등) 혼입 차단.
3. log_egress & read_egress_logs:
   - 모든 외부 전송(PubMed/Consensus 검색, AI 번역, 연결 테스트/모델 조회)의 메타정보만 `data/egress_log.jsonl`에 기록 (내용·PII 미기록).
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Iterable

from app.config import get_settings

if TYPE_CHECKING:
    from app.schemas.case import CaseRecord

ALLOWED_LLM_TASKS: frozenset[str] = frozenset({"lit_4mrr_translate", "lit_4mrr_analyze", "connection_test"})

_MAX_TERM_LEN = 80
_PATTERNS: dict[str, re.Pattern[str]] = {
    # 하이픈/언더스코어 숫자 조합 (예: 000-000, S03-006, 016_001) — 복합제 함량(10/10, 50/500mg)은 오탐하지 않음
    "피험자/환자 번호로 보이는 숫자 조합": re.compile(
        r"(?:[A-Za-z]\d{1,4}\s*[-_/]\s*\d{2,}|\b\d{2,}\s*[-_]\s*\d{2,}\b)"
    ),
    "날짜": re.compile(r"(19|20)\d{2}\s*[-/.]\s*\d{1,2}\s*[-/.]\s*\d{1,2}"),
    "이메일": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    "전화번호": re.compile(r"\b0\d{1,2}[-\s]?\d{3,4}[-\s]?\d{4}\b"),
    "주민등록번호 형식": re.compile(r"\b\d{6}\s*-\s*[1-4]\d{6}\b"),
}


def assert_llm_task_allowed(task_name: str, provider_name: str = "external_llm") -> None:
    """외부 LLM 호출 화이트리스트 강제 검사 (문헌 초록 번역 및 연결 테스트만 허용)."""
    if task_name not in ALLOWED_LLM_TASKS:
        raise PermissionError(
            f"외부 AI 전송 정책 위반: '{task_name or '(미지정)'}' 작업은 외부 AI({provider_name})로 전송할 수 없습니다. "
            f"허용된 작업: {', '.join(sorted(ALLOWED_LLM_TASKS))}"
        )


def extract_case_forbidden_tokens(case: CaseRecord | None) -> list[tuple[str, str]]:
    """CaseRecord에서 외부 검색어에 절대 들어가서는 안 되는 식별 정보(라벨, 값) 목록 추출."""
    if case is None:
        return []

    raw_candidates: list[tuple[str, str | None]] = [
        ("사례 ID", case.case_id),
        ("의뢰자 관리번호", case.e2b.safety_report.management_no),
        ("Case ID", case.e2b.safety_report.c_1_1_sender_case_id),
        ("Worldwide Case ID", case.e2b.safety_report.c_1_8_1_worldwide_unique_case_id),
        ("연구계획서/과제번호", case.e2b.study.c_5_3_sponsor_study_number),
        ("대상자번호", case.e2b.study.subject_id),
        ("환자 ID", case.e2b.patient.d_1_patient_id),
        ("생년월일", case.e2b.patient.d_2_1_birth_date),
        ("생년월일", case.e2b.patient.d_2_1_birth_date_raw),
        ("연구책임자명", case.e2b.study.principal_investigator),
        ("실시기관명", case.e2b.study.institution_name_no),
    ]
    for rep in case.e2b.reporters:
        raw_candidates.extend(
            [
                ("보고자명", rep.c_2_r_1_4_family_name),
                ("보고자 소속기관", rep.c_2_r_2_1_organization),
                ("보고자 연락처", rep.phone),
                ("보고자 이메일", rep.email),
            ]
        )

    out: list[tuple[str, str]] = []
    seen: set[str] = set()

    def _add(label: str, val: str | None) -> None:
        s = (val or "").strip()
        # 2글자 이하(예: 이니셜 'KH', 숫자 '12')는 일반 의학 약어 오탐 방지를 위해 제외
        if len(s) < 3:
            return
        low = s.lower()
        if low in ("n/a", "unknown", "none", "null", "미기재", "해당없음", "000-000"):
            return
        if low not in seen:
            seen.add(low)
            out.append((label, s))

    for label, val in raw_candidates:
        _add(label, val)
        # "서울대학교병원/#016" 또는 "S007-015 / K.H."처럼 구분자로 묶인 경우 앞부분도 개별 보호
        if val and "/" in val:
            head = val.split("/", 1)[0].strip()
            _add(label, head)
    return out


def validate_search_terms(
    terms: Iterable[str],
    *,
    case_id: str = "",
    case: CaseRecord | None = None,
) -> list[str]:
    """문제가 있는 검색어가 있으면 ValueError. 통과한 검색어 목록을 반환."""
    forbidden: list[tuple[str, str]] = []
    if case is not None:
        forbidden.extend(extract_case_forbidden_tokens(case))
    if case_id and case_id.strip():
        forbidden.append(("사례 식별번호", case_id.strip()))

    clean: list[str] = []
    for raw in terms:
        t = (raw or "").strip()
        if not t:
            continue
        if len(t) > _MAX_TERM_LEN:
            raise ValueError(
                f"검색어가 너무 깁니다(최대 {_MAX_TERM_LEN}자): '{t[:20]}…' — 약물명/이상사례명만 입력하세요."
            )
        t_low = t.lower()
        for label, token in forbidden:
            if token.lower() in t_low:
                raise ValueError(
                    f"검색어에 사례의 {label} 정보가 포함되어 외부 전송이 차단되었습니다. 약물명/이상사례명만 입력하세요."
                )
        for label, pat in _PATTERNS.items():
            if pat.search(t):
                raise ValueError(
                    f"검색어에 {label}가 포함된 것으로 보입니다: '{t}'. 약물명/이상사례명만 입력하세요."
                )
        clean.append(t)
    return clean


def log_egress(destination: str, task: str, *, items: int = 0, chars: int = 0, note: str = "") -> None:
    """외부 전송 감사 로그. 전송 원문/키워드는 절대 남기지 않고 메타데이터만 기록한다."""
    try:
        path = get_settings().resolved_data_dir / "egress_log.jsonl"
        rec = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "destination": destination,
            "task": task,
            "items": items,
            "chars": chars,
            "note": note,
        }
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def read_egress_logs(limit: int = 50) -> list[dict[str, Any]]:
    """최근 외부 전송 감사 로그를 최신순으로 반환한다."""
    try:
        path = get_settings().resolved_data_dir / "egress_log.jsonl"
        if not path.exists():
            return []
        lines = path.read_text(encoding="utf-8").splitlines()
        records: list[dict[str, Any]] = []
        for ln in reversed(lines[-max(1, min(limit, 500)) :]):
            ln = ln.strip()
            if not ln:
                continue
            try:
                obj = json.loads(ln)
                if isinstance(obj, dict):
                    records.append(obj)
            except Exception:
                continue
        return records
    except Exception:
        return []
