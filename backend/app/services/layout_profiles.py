"""SAE PDF 양식 프로필(YAML) 로더 · 판별기 · 채움률 계산.

- profiles/*.yaml 을 읽어 PDF가 어떤 양식인지 판별한다. 어떤 프로필과도 맞지 않으면
  UnsupportedLayoutError 를 던져 '빈 사례'가 저장되지 않게 한다.
- 새 과제 양식은 코드 수정 없이 profiles/ 에 YAML 을 추가하면 된다(같은 engine 재사용 시).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app.schemas.case import CoverageItem, ExtractedPage, ParseReport
from app.runtime_paths import get_profiles_dir
from app.schemas.e2b_r3 import E2BR3Data

PROFILES_DIR = get_profiles_dir()


class UnsupportedLayoutError(ValueError):
    """어떤 양식 프로필과도 일치하지 않거나, 양식은 맞지만 필수 항목을 하나도 추출하지 못한 경우."""

    def __init__(self, message: str, *, code: str = "unsupported_layout") -> None:
        super().__init__(message)
        self.code = code


@dataclass
class Profile:
    id: str
    name: str
    engine: str
    priority: int
    detect: dict[str, Any]
    raw: dict[str, Any] = field(default_factory=dict)


def _compact(s: str | None) -> str:
    return re.sub(r"\s+", "", s or "").lower()


@lru_cache(maxsize=1)
def load_profiles() -> list[Profile]:
    out: list[Profile] = []
    for path in sorted(PROFILES_DIR.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not data.get("id") or not data.get("engine"):
            continue
        out.append(Profile(
            id=data["id"], name=data.get("name", data["id"]), engine=data["engine"],
            priority=int(data.get("priority", 100)), detect=data.get("detect") or {}, raw=data,
        ))
    return sorted(out, key=lambda p: p.priority)


def _matches(profile: Profile, pages: list[ExtractedPage]) -> bool:
    d = profile.detect
    joined = _compact("\n".join(p.text for p in pages))
    # 표 안에만 있는 문구도 찾도록 표 셀 텍스트를 합친다
    cells = _compact("\n".join(c for p in pages for t in p.tables for r in t for c in r if c))
    haystack = joined + cells
    tm = d.get("text_markers")
    if tm:
        hits = sum(1 for m in tm.get("markers", []) if _compact(m) in haystack)
        if hits >= int(tm.get("min_hits", 1)):
            return True
    for needed in d.get("table_headers_any") or []:
        toks = [_compact(t) for t in needed]
        for p in pages:
            for t in p.tables:
                if t and all(any(tok in _compact(c) for c in t[0]) for tok in toks):
                    return True
    return False


def detect_profile(pages: list[ExtractedPage]) -> Profile:
    profiles = load_profiles()
    for prof in profiles:
        if _matches(prof, pages):
            return prof
    tried = ", ".join(p.id for p in profiles) or "(없음)"
    raise UnsupportedLayoutError(
        "지원하지 않는 SAE 보고서 양식입니다. 등록된 양식 프로필과 일치하지 않아 사례를 만들지 않았습니다. "
        f"(검사한 프로필: {tried}) "
        "새 양식은 `py backend/tools/extract_layout.py out.json 샘플1.pdf 샘플2.pdf` 로 라벨 구조를 뽑아 "
        "backend/app/profiles/ 에 YAML 프로필을 추가해 주세요."
    )


# ---------------------------------------------------------------------------
# 채움률 리포트
# ---------------------------------------------------------------------------
def compute_coverage(e2b: E2BR3Data, profile: Profile) -> ParseReport:
    suspects = [d for d in e2b.drugs if d.g_k_1_characterization in ("1", "3") and d.g_k_2_2_medicinal_product_name]
    concom = [d for d in e2b.drugs if d.g_k_1_characterization == "2"]
    onsets = [r for r in e2b.reactions if r.e_i_4_start_date]
    ae_named = [r for r in e2b.reactions if (r.term_en or r.term_ko or r.e_i_1_1a_verbatim_term)]
    items = [
        CoverageItem(key="subject", label="피험자", filled=bool(e2b.study.subject_id or e2b.patient.d_1_patient_id),
                     count=1 if (e2b.study.subject_id or e2b.patient.d_1_patient_id) else 0, required=True),
        CoverageItem(key="adverse_event", label="이상사례", filled=bool(ae_named), count=len(ae_named), required=True),
        CoverageItem(key="suspect_drug", label="의심약물", filled=bool(suspects), count=len(suspects), required=True),
        CoverageItem(key="onset_date", label="발현일", filled=bool(onsets), count=len(onsets), required=True),
        CoverageItem(key="medical_history", label="병력", filled=bool(e2b.patient.d_7_1_r_medical_history),
                     count=len(e2b.patient.d_7_1_r_medical_history), required=False),
        CoverageItem(key="concomitant", label="병용약물", filled=bool(concom), count=len(concom), required=False),
        CoverageItem(key="labs", label="검사치", filled=bool(e2b.tests_and_procedures),
                     count=len(e2b.tests_and_procedures), required=False),
    ]
    missing = [i.label for i in items if not i.filled]
    warnings = []
    for i in items:
        if not i.filled and not i.required:
            warnings.append(f"{i.label} 0건: 원본에 해당 내용이 없는 경우일 수 있습니다. 원본 PDF와 대조해 확인하세요.")
    return ParseReport(profile_id=profile.id, profile_name=profile.name, coverage=items, missing=missing, warnings=warnings)


def recompute_report(case) -> None:
    """사용자가 화면에서 수정한 뒤 채움 현황을 다시 계산한다."""
    if case.parse_report is None:
        return
    profs = {p.id: p for p in load_profiles()}
    prof = profs.get(case.parse_report.profile_id)
    if prof is None:
        return
    keep = [w for w in case.parse_report.warnings if not w.endswith("원본 PDF와 대조해 확인하세요.")]
    rep = compute_coverage(case.e2b, prof)
    rep.warnings = keep + rep.warnings
    case.parse_report = rep
