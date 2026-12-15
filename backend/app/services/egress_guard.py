"""외부 전송 가드: 외부로 나가는 데이터를 '공개 문헌 정보 + 약물/이상사례 키워드'로 제한하고 기록한다.

- validate_search_terms: 검색어에 피험자번호·날짜·이메일 등 식별 가능 정보가 섞였는지 검사
- log_egress: 외부 AI/검색 호출 내역(시각·목적지·건수·글자수)을 data/egress_log.jsonl 에 남김 (내용 자체는 기록하지 않음)
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Iterable

from app.config import get_settings

_MAX_TERM_LEN = 80
_PATTERNS = {
    "피험자/환자 번호로 보이는 숫자 조합": re.compile(r"\d{2,}\s*[-_/]\s*\d{2,}"),
    "날짜": re.compile(r"(19|20)\d{2}\s*[-/.]\s*\d{1,2}\s*[-/.]\s*\d{1,2}"),
    "이메일": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    "전화번호": re.compile(r"\b0\d{1,2}[-\s]?\d{3,4}[-\s]?\d{4}\b"),
}


def validate_search_terms(terms: Iterable[str], *, case_id: str = "") -> list[str]:
    """문제가 있는 검색어가 있으면 ValueError. 통과한 검색어 목록을 반환."""
    clean: list[str] = []
    for raw in terms:
        t = (raw or "").strip()
        if not t:
            continue
        if len(t) > _MAX_TERM_LEN:
            raise ValueError(f"검색어가 너무 깁니다(최대 {_MAX_TERM_LEN}자): '{t[:20]}…' — 약물명/이상사례명만 입력하세요.")
        if case_id and case_id.lower() in t.lower():
            raise ValueError("검색어에 사례 식별번호가 포함되어 있습니다. 약물명/이상사례명만 입력하세요.")
        for label, pat in _PATTERNS.items():
            if pat.search(t):
                raise ValueError(f"검색어에 {label}가 포함된 것으로 보입니다: '{t}'. 약물명/이상사례명만 입력하세요.")
        clean.append(t)
    return clean


def log_egress(destination: str, task: str, *, items: int = 0, chars: int = 0, note: str = "") -> None:
    """외부 전송 감사 로그. 전송 내용은 남기지 않는다."""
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
