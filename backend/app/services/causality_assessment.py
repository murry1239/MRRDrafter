"""G.k.9.i.2.r.1~3 (평가자·평가방법·평가결과) 로컬 구성 헬퍼 — 규칙 기반, 외부 호출 없음."""

from __future__ import annotations

import re
from typing import Optional

from app.schemas.e2b_r3 import DrugReactionAssessment

DEFAULT_SOURCE_OF_ASSESSMENT = "연구자(Investigator)"

# 보고서에 명시된 경우에만 인식(없으면 None — 만들어 내지 않음)
_METHOD_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("WHO-UMC", re.compile(r"WHO\s*[-–/ ]?\s*UMC", re.I)),
    ("Naranjo", re.compile(r"Naranjo", re.I)),
    ("Karch-Lasagna", re.compile(r"Karch\s*[-–/ ]?\s*Lasagna", re.I)),
    ("RUCAM", re.compile(r"RUCAM", re.I)),
    ("Kramer", re.compile(r"Kramer", re.I)),
    ("CIOMS", re.compile(r"CIOMS", re.I)),
]
_CAUSALITY_ANCHOR = re.compile(r"인과\s*관계|인과성|causality|relationship\s+to|relatedness", re.I)


def detect_assessment_method(text: Optional[str], window: int = 160) -> Optional[str]:
    """인과관계 관련 문구 주변에 명시된 평가 방법(WHO-UMC, Naranjo 등)만 반환한다."""
    if not text:
        return None
    for m in _CAUSALITY_ANCHOR.finditer(text):
        seg = text[max(0, m.start() - window): m.end() + window]
        for name, pat in _METHOD_PATTERNS:
            if pat.search(seg):
                return name
    return None


def build_suspect_assessment(
    reaction_id: Optional[str],
    *,
    result: Optional[str],
    who_umc: Optional[str] = None,
    binary: Optional[str] = None,
    method: Optional[str] = None,
    dechallenge_result: Optional[str] = None,
    rechallenge_result: Optional[str] = None,
) -> DrugReactionAssessment:
    """의심약물(G.k.1=1) 1건의 G.k.9.i 행. result 가 비어 있으면 WHO-UMC 매핑값으로 대체."""
    res = (result or "").strip() or (who_umc or "").strip() or None
    return DrugReactionAssessment(
        reaction_id=reaction_id or "ae-1",
        source_of_assessment=DEFAULT_SOURCE_OF_ASSESSMENT,
        method_of_assessment=(method or "").strip() or None,
        result_of_assessment=res,
        reporter_causality=res,
        company_causality_who_umc=who_umc,
        company_causality_binary=binary if binary in ("Related", "Not Related") else None,  # type: ignore[arg-type]
        dechallenge_result=dechallenge_result,
        rechallenge_result=rechallenge_result,
    )
