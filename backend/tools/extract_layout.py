"""SAE PDF 양식 구조(섹션 제목·항목 라벨·표 머리글)만 추출한다. 환자 값은 출력하지 않는다.

사용법:  py tools/extract_layout.py out.json a.pdf [b.pdf ...]
 - 같은 양식의 PDF를 2개 이상 주면, '모든 문서에 공통으로 나타나는 문자열'만 라벨로 간주한다(값은 문서마다 다름).
 - PDF 1개만 주면 숫자·날짜가 없는 짧은 문자열만 남기는 보수적 필터를 쓴다. 결과는 반드시 눈으로 확인할 것.
 - 콘솔에는 건수와 저장 경로만 출력한다.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.pdf_parser import parse_sae_pdf_detailed  # noqa: E402

_HAS_DIGIT = re.compile(r"\d")
_MAX_LEN = 60


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip()


_HANGUL = re.compile(r"[\uac00-\ud7a3]")
_DATE_PLACEHOLDER = re.compile(r"YYYY/MM/DD", re.I)


def _label_like(s: str, allow_korean: bool = False) -> bool:
    """라벨로 볼 수 있는가: 짧고, 숫자 없고(날짜 자리표시자 제외), 한글 없음(옵션으로 허용)."""
    t = _DATE_PLACEHOLDER.sub("", s or "")
    if not t.strip() or len(s) > _MAX_LEN or _HAS_DIGIT.search(t):
        return False
    return allow_korean or not _HANGUL.search(s)


def _norm_glyphs(s: str) -> str:
    """체크 상태(선택 여부)는 환자 정보이므로 ◉/☑ 등을 ○/☐ 로 통일해 옵션 구조만 남긴다."""
    return re.sub(r"[\u25c9\u25cf\u2611\u2612\u2713\u2714\u25a0]", lambda m: "☐" if m.group() in "\u2611\u2612\u2713\u2714\u25a0" else "○", s)


def mask_cell(c: str, labels: set[str]) -> str:
    c = _clean(c)
    if not c:
        return ""
    if c in labels:
        return _norm_glyphs(c)
    return "D" if re.fullmatch(r"\d{4}\s*/\s*\d{1,2}(\s*/\s*(\d{1,2}|UK))?", c) else "N" if re.fullmatch(r"[\d.,\s]+", c) else "T"


def doc_structure(pdf_path: Path) -> dict:
    pages, _, _ = parse_sae_pdf_detailed(pdf_path.read_bytes())
    tables = []
    for p in pages:
        for t_idx, tbl in enumerate(p.tables):
            if not tbl:
                continue
            tables.append({
                "page": p.page_number, "index": t_idx,
                "ncols": max(len(r) for r in tbl), "nrows": len(tbl),
                "header": [_clean(c) for c in tbl[0]],
                "first_col": [_clean(r[0]) for r in tbl if r and r[0]],
                "all_cells": [_clean(c) for r in tbl for c in r if c],
                "grid": [[_clean(c) for c in r] for r in tbl],
            })
    lines = []
    for p in pages:
        lines += [_clean(l) for l in p.text.splitlines() if _clean(l)]
    return {"pages": len(pages), "tables": tables, "lines": lines}


ALLOW_KO = False


def main(out: str, pdfs: list[str]) -> None:
    docs = [doc_structure(Path(p)) for p in pdfs]
    multi = len(docs) > 1

    def common_filter(strings_per_doc: list[list[str]]) -> set[str]:
        sets = [set(s) for s in strings_per_doc]
        base = set.intersection(*sets) if multi else sets[0]
        return {s for s in base if _label_like(s, ALLOW_KO)}

    labels = common_filter([d["lines"] + [c for t in d["tables"] for c in t["all_cells"]] for d in docs])
    ref = docs[0]
    tables = []
    for t in ref["tables"]:
        tables.append({
            "page": t["page"], "ncols": t["ncols"], "nrows": t["nrows"],
            "header": [h if h in labels else "" for h in t["header"]],
            "label_cells": [c for c in t["all_cells"] if c in labels],
            "grid": [[mask_cell(c, labels) for c in row] for row in t["grid"]],
        })
    result = {
        "documents": len(docs), "mode": "common-across-docs" if multi else "single-doc-heuristic",
        "pages": ref["pages"],
        "section_lines": sorted(l for l in labels if re.match(r"^[A-Z]\.\s|^\[|^\d+\.\s", l)),
        "tables": tables,
    }
    Path(out).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"문서 {len(docs)}개 · 표 {len(tables)}개 · 공통 라벨 {len(labels)}개 → {out}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--allow-korean"]
    ALLOW_KO = "--allow-korean" in sys.argv
    if len(args) < 2:
        sys.exit(__doc__)
    main(args[0], args[1:])
