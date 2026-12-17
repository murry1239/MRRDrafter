"""'label_form' 엔진: YAML 프로필(profiles/*.yaml)의 라벨·열 별칭·키워드로 SAE 양식을 읽는다.

대상: ID-LAS-P401처럼 A~J 섹션 표 + AE 표(① Seriousness ~ ⑤ Outcome)가 페이지를 넘어 이어지는 양식.
- 키-값 표 / 머리글 기반 목록 표(약물·검사·병력)는 표 구조로 읽는다(열 번호 하드코딩 없음).
- AE 표는 셀이 쪽 경계에서 갈라지고 워터마크가 겹쳐 표 구조가 깨지므로, 열의 x좌표 범위로 단어를 모아 읽는다.
- 환자 값은 로그/콘솔에 출력하지 않는다.
"""

from __future__ import annotations

import re
from datetime import date
from io import BytesIO
from typing import Any, Optional

import pdfplumber

from app.schemas.case import CaseNarratives, ExtractedPage
from app.schemas.e2b_r3 import (
    DrugDosage, DrugIndication, DrugItem, DrugReactionAssessment, E2BR3Data, MedicalHistoryItem, MedDRACandidate,
    MedDRACoding, PatientInfo, ReactionItem, ReporterInfo, SafetyReportInfo, SeriousnessCriteria, StudyInfo,
    TestResultItem,
)

_CHECKED = "◉●☑☒✔✓■"
_UNCHECKED = "○☐□"
_GLYPHS = _CHECKED + _UNCHECKED


def _c(s: Any) -> str:
    return re.sub(r"[\s\-]+", "", str(s or "")).lower()


def _clean(s: Any) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _opt(s: Any) -> Optional[str]:
    t = _clean(s)
    return t or None


def _selected(text: str) -> list[str]:
    """'◉ Male ○ Female' → ['Male'] (체크된 옵션 텍스트)."""
    out = []
    for m in re.finditer(rf"([{re.escape(_GLYPHS)}])\s*([^{re.escape(_GLYPHS)}]+)", text or ""):
        if m.group(1) in _CHECKED:
            out.append(_clean(m.group(2)))
    return out


def _is_checked(text: str) -> bool:
    return any(g in (text or "") for g in _CHECKED)


def _norm_date(raw: Any) -> tuple[Optional[str], Optional[str]]:
    """'2019/11 /25' → ('20191125', '2019/11/25'), '2017/03/UK' → ('201703', ...)."""
    s = re.sub(r"\s+", "", str(raw or ""))
    if not s:
        return None, None
    m = re.match(r"^(\d{4})[-/.](\d{1,2}|UK)[-/.](\d{1,2}|UK)$", s, re.I)
    if m:
        y, mo, d = m.groups()
        if mo.upper() == "UK":
            return y, s
        if d.upper() == "UK":
            return f"{y}{mo.zfill(2)}", s
        return f"{y}{mo.zfill(2)}{d.zfill(2)}", s
    m = re.match(r"^(\d{4})[-/.](\d{1,2})$", s)
    if m:
        return f"{m.group(1)}{m.group(2).zfill(2)}", s
    m = re.match(r"^(\d{4})$", s)
    return (m.group(1), s) if m else (None, s)


_HANGUL = "가-힣"


def _join_wrapped(text: str) -> str:
    """셀 안의 줄바꿈을 이어 붙인다. 한글-한글 경계의 줄바꿈은 글자 단위 줄바꿈이므로 공백 없이 잇는다."""
    out = ""
    for ln in (x.strip() for x in str(text or "").split("\n")):
        if not ln:
            continue
        if not out:
            out = ln
        elif re.search(rf"[{_HANGUL}]$", out) and re.match(rf"[{_HANGUL}]", ln):
            out += ln
        else:
            out += " " + ln
    return re.sub(r"\s+", " ", out).strip()


def _tidy_name(s: Any) -> str:
    """약물명 등에서 줄바꿈 때문에 생긴 공백(한글 인접, '/' 주변)을 제거한다. 영문 단어 사이 공백은 유지."""
    t = _clean(s)
    t = re.sub(rf"\s+(?=[{_HANGUL}])|(?<=[{_HANGUL}])\s+", "", t)
    t = re.sub(r"\s*/\s*", "/", t)
    return t


def _fmt_ymd(n: Optional[str]) -> Optional[str]:
    """'20200914' → '2020-09-14' (8자리가 아니면 None)."""
    return f"{n[:4]}-{n[4:6]}-{n[6:8]}" if n and len(n) == 8 and n.isdigit() else None


def _age_at(dob_n: Optional[str], ref_n: Optional[str]) -> Optional[int]:
    """생년월일(YYYY[MM[DD]])과 기준일(YYYYMMDD)로 만 나이를 계산한다. 계산 불가면 None."""
    if not dob_n or not ref_n or len(ref_n) != 8 or not dob_n[:4].isdigit() or not ref_n.isdigit():
        return None
    try:
        by, ry = int(dob_n[:4]), int(ref_n[:4])
        if len(dob_n) >= 6:
            bm, bd = int(dob_n[4:6]), int(dob_n[6:8]) if len(dob_n) >= 8 else 1
            age = ry - by - ((int(ref_n[4:6]), int(ref_n[6:8])) < (bm, bd))
        else:
            age = ry - by
        date(by, 1, 1)
        return age if 0 <= age <= 130 else None
    except ValueError:
        return None


def _sig(tbl: list[list[str]], rows: int = 3) -> str:
    return _c(" ".join(c for r in tbl[:rows] for c in r if c))


def _find_tables(pages: list[ExtractedPage], tokens: list[str]) -> list[list[list[str]]]:
    toks = [_c(t) for t in tokens]
    return [t for p in pages for t in p.tables if t and all(tok in _sig(t) for tok in toks)]


# ---------------------------------------------------------------------------
# 키-값
# ---------------------------------------------------------------------------
def _read_kv(pages: list[ExtractedPage], kv_cfg: dict[str, list[str]],
             code_fields: Optional[list[str]] = None) -> dict[str, str]:
    codes = set(code_fields or [])
    all_labels = {_c(l) for ls in kv_cfg.values() for l in ls}
    out: dict[str, str] = {}
    for key, labels in kv_cfg.items():
        wanted = {_c(l) for l in labels}
        done = False
        for p in pages:
            for tbl in p.tables:
                for ri, row in enumerate(tbl):
                    for ci, cell in enumerate(row):
                        if _c(cell) in wanted:
                            cands = [x for x in row[ci + 1:] if x and _clean(x) and _c(x) not in all_labels]
                            if cands:
                                pick = cands[0]
                                if key in codes and len(cands) > 1:
                                    # 같은 행에 조각 셀이 여러 개면 나머지를 모두 포함하는 가장 완전한 셀을 고른다
                                    full = [x for x in cands if all(_c(o) in _c(x) for o in cands)]
                                    pick = max(full, key=lambda x: len(_c(x))) if full else pick
                                out[key] = re.sub(r"\s+", "", pick) if key in codes else _clean(pick)
                                done = True
                            if not done and ri + 1 < len(tbl) and ci < len(tbl[ri + 1]) and tbl[ri + 1][ci]:
                                out[key] = _clean(tbl[ri + 1][ci])
                                done = True
                        if done:
                            break
                    if done:
                        break
                if done:
                    break
            if done:
                break
    return out


def _read_subject_columns(pages: list[ExtractedPage], cols: dict[str, list[str]]) -> dict[str, str]:
    out: dict[str, str] = {}
    for p in pages:
        for tbl in p.tables:
            for ri, row in enumerate(tbl[:-1]):
                idx = {}
                for key, labels in cols.items():
                    for ci, cell in enumerate(row):
                        if _c(cell) in {_c(l) for l in labels}:
                            idx[key] = ci
                if len(idx) >= 4:
                    vals = tbl[ri + 1]
                    for key, ci in idx.items():
                        if ci < len(vals):
                            out[key] = _clean(vals[ci])
                    return out
    return out


_SIG_LABEL = re.compile(r"investigator.{0,3}s\s*(?:name|signature)(?:\s*&\s*date)?\s*(?:\([^)]*\))?", re.I)
_SIG_NAME_LABEL = re.compile(r"investigator.{0,3}s\s*name", re.I)


def _signature_name(tbl: list[list[str]]) -> Optional[str]:
    """서명 표에서 연구자 이름을 읽는다. 라벨('Investigator's Name …')·서명일자·NA 표시를 제거하고,
    이름과 서명이 같은 글자로 반복되면 한 번만 취한다. 이름이 비어 있으면 None."""
    for r in tbl:
        for cell in r:
            if not cell or not _SIG_NAME_LABEL.search(cell):  # 제목 셀('… SIGNATURE')은 제외
                continue
            txt = _SIG_LABEL.sub(" ", cell)
            txt = re.sub(r"\d{4}\s*[/.\-]\s*\d{1,2}\s*[/.\-]\s*\d{1,2}", " ", txt)
            toks = txt.split()
            if toks and len(toks) % 2 == 0 and toks[: len(toks) // 2] == toks[len(toks) // 2:]:
                toks = toks[: len(toks) // 2]
            name = " ".join(toks).strip()
            if name and name.upper() != "NA":
                return name
    return None


# ---------------------------------------------------------------------------
# 머리글 기반 목록 표
# ---------------------------------------------------------------------------
def _read_listing(tbl: list[list[str]], aliases: dict[str, list[str]]) -> list[dict[str, str]]:
    """머리글 행(별칭이 2개 이상 일치하는 연속 행)으로 열 이름을 정하고 데이터 행을 dict 로 반환."""
    def hits(row: list[str]) -> int:
        return sum(1 for c in row if c and any(a in _c(c) for al in aliases.values() for a in al))

    header_idx = [i for i, r in enumerate(tbl[:5]) if hits(r) >= 2]
    if not header_idx:
        return []
    last = header_idx[-1]
    ncols = max(len(r) for r in tbl)
    names: dict[int, str] = {}
    for j in range(ncols):
        for i in reversed(header_idx):
            cell = tbl[i][j] if j < len(tbl[i]) else ""
            if not cell:
                continue
            for key, al in aliases.items():
                if any(a in _c(cell) for a in al):
                    names[j] = key
                    break
            if j in names:
                break
    rows = []
    for r in tbl[last + 1:]:
        d = {names[j]: (r[j] if j < len(r) else "") for j in names}
        if any(_clean(v) for v in d.values()):
            rows.append(d)
    return rows


# ---------------------------------------------------------------------------
# AE (좌표 기반)
# ---------------------------------------------------------------------------
_WATERMARK = _c("Serious Adverse Event Report Form Please fax or e-mail this Form to idsafety")


def _text_in(words: list[dict], x0: float, x1: float, y0: float, y1: float, *, page_top_filter: bool) -> str:
    sel = []
    for w in words:
        xc = (w["x0"] + w["x1"]) / 2
        if not (x0 - 1 <= xc <= x1 + 1 and y0 - 1 <= w["top"] and w["bottom"] <= y1 + 1):
            continue
        if page_top_filter and w["top"] < 70 and _c(w["text"]) in _WATERMARK and len(_c(w["text"])) <= 12:
            continue
        sel.append(w)
    sel.sort(key=lambda w: (round(w["top"]), w["x0"]))
    out = ""
    for w in sel:
        t = w["text"]
        out += t if (not out or out.endswith("-")) else " " + t
    # 페이지 상단 워터마크(팩스번호·이메일)가 열 안에 섞이면 제거
    out = re.sub(r"\S+@\S+", " ", out)
    out = re.sub(r"\b0\d{1,2}-\d{3,4}-\d{4}\b", " ", out)
    return re.sub(r"\s+", " ", out).strip()


def _ae_rows_positional(pdf_bytes: bytes, tcfg: dict[str, list[str]]) -> list[dict[str, str]]:
    ae_sig = [_c(t) for t in tcfg.get("ae", ["Adverse Event (provide clinical diagnosis"])]
    legend = [_c(t) for t in tcfg.get("ae_legend", ["Seriousness (SAE Criteria)"])]
    results: list[dict[str, str]] = []
    with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
        for pi, page in enumerate(pdf.pages):
            for tb in page.find_tables():
                data = tb.extract()
                if not data or not all(tok in _sig(data, 4) for tok in ae_sig):
                    continue
                rows = tb.rows
                # 하위 머리글 행 = 'onset' 포함 행
                sub = next((i for i, r in enumerate(data) if any("onset" in _c(c) for c in r if c)), None)
                if sub is None:
                    continue
                cols: dict[str, tuple[float, float]] = {}
                keys = {"onset": "onset", "stop": "stop", "serious": "seriousn", "intensity": "intensity",
                        "relationship": "relations", "counter": "counter", "outcome": "outcome"}
                for ci, c in enumerate(data[sub]):
                    cell = rows[sub].cells[ci] if ci < len(rows[sub].cells) else None
                    if not (c and cell):
                        continue
                    for k, tok in keys.items():
                        if tok in _c(c):
                            cols[k] = (cell[0], cell[2])
                # 상위 머리글에서 AE 이름 열 + 'Date' 하위 범위
                hdr = next((i for i, r in enumerate(data) if any("adverseevent" in _c(c) for c in r if c)), 0)
                term_x = next(((rows[hdr].cells[ci][0], rows[hdr].cells[ci][2]) for ci, c in enumerate(data[hdr])
                               if c and "adverseevent" in _c(c) and ci < len(rows[hdr].cells) and rows[hdr].cells[ci]), None)
                if not term_x or "onset" not in cols:
                    continue
                cols["term"] = term_x
                sub_bottom = rows[sub].bbox[3]
                data_rows = [r for r in rows[sub + 1:] if r is not None]
                words1 = page.extract_words(keep_blank_chars=False, x_tolerance=2, y_tolerance=3)
                # 다음 쪽 이어지는 영역
                words2, y_end2 = [], 0.0
                if pi + 1 < len(pdf.pages):
                    nxt = pdf.pages[pi + 1]
                    words2 = nxt.extract_words(keep_blank_chars=False, x_tolerance=2, y_tolerance=3)
                    lg = [w for w in words2 if "①" in w["text"]]
                    y_end2 = (min(w["top"] for w in lg) - 1) if lg else 0.0
                for ri, r in enumerate(data_rows):
                    y0, y1 = r.bbox[1], r.bbox[3]
                    rec = {k: _text_in(words1, x0, x1, y0, y1, page_top_filter=False) for k, (x0, x1) in cols.items()}
                    if ri == len(data_rows) - 1 and words2 and y_end2 > 0:
                        for k, (x0, x1) in cols.items():
                            more = _text_in(words2, x0, x1, 0, y_end2, page_top_filter=True)
                            if more:
                                # 쪽 경계에서 하이픈으로 끝난 단어는 공백 없이 잇는다
                                rec[k] = (rec[k] + more if rec[k].endswith("-") else rec[k] + " " + more).strip()
                    if any(rec.values()) and rec.get("term"):
                        results.append(rec)
                return results
    return results


def _first_kw(compact_text: str, pairs: list[list[str]]) -> Optional[str]:
    for kw, val in pairs:
        if kw in compact_text:
            return val
    return None


# ---------------------------------------------------------------------------
# 인지일 / 서술(Section K)
# ---------------------------------------------------------------------------
_DATE_RX = r"(\d{4})\s*[/.\-]\s*(\d{1,2})\s*[/.\-]\s*(\d{1,2})"
_DEFAULT_AWARE_RX = r"Awareness\s*Date\s*of\s*Investigator[^0-9]{0,40}" + _DATE_RX


def _find_awareness(pages: list[ExtractedPage], pattern: str) -> Optional[str]:
    """'Awareness Date of Investigator(YYYY/MM/DD) 2020/09/14' 류 문구에서 YYYYMMDD 를 찾는다(표 셀 → 쪽 본문 순)."""
    rx = re.compile(pattern, re.I)
    texts = [c for p in pages for t in p.tables for r in t for c in r if c] + [p.text or "" for p in pages]
    for txt in texts:
        m = rx.search(txt)
        if m:
            n, _ = _norm_date("/".join(m.groups()[-3:]))
            if n and len(n) == 8:
                return n
    return None


_NARR_DATE = re.compile(r"(\d{4})\s*(?:년|[.\-/])\s*(\d{1,2})\s*(?:월|[.\-/])\s*(\d{1,2})(?:\s*일(?!자))?")


def _iso_dates(text: str) -> str:
    def sub(m: re.Match) -> str:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return f"{y:04d}-{mo:02d}-{d:02d}" if 1 <= mo <= 12 and 1 <= d <= 31 else m.group(0)
    return _NARR_DATE.sub(sub, text)


_FREQ_TOKEN = re.compile(r"\b(QD|BID|TID|QID|QW|Q\d+[DWMH]|PRN|QOD|HS|QHS)\b", re.IGNORECASE)


def _freq_from_row(r: dict[str, str], dose: Optional[str]) -> Optional[str]:
    """행에 명시적 빈도 토큰이 있으면 그것을, 없고 '1일 용량(Daily dose)'만 있으면 QD 로 본다."""
    for v in r.values():
        m = _FREQ_TOKEN.search(v or "")
        if m:
            return m.group(1).upper()
    return "QD" if dose else None


def _timeline_from_text(text: str) -> list[str]:
    """서술문을 문장 단위로 나눠 'YYYY-MM-DD: 문장' 형태의 시간순 항목으로 만든다(문장 속 날짜도 ISO 로 통일)."""
    out: list[str] = []
    clauses: list[str] = []
    for sent in re.split(r"(?<=[.!?])\s+", _iso_dates(text)):
        # 쉼표로 이어진 '날짜로 시작하는 절'은 별도 항목으로 분리
        clauses.extend(re.split(r",\s*(?=\d{4}-\d{2}-\d{2}\s)", sent))
    for sent in clauses:
        sent = sent.strip()
        if not sent:
            continue
        m = re.search(r"\d{4}-\d{2}-\d{2}", sent)
        if m:
            dt = m.group(0)
            # 앵커 날짜(첫 날짜)의 중복 표기는 제거(뒤따르는 조사/'일자' 포함). 다른 날짜는 유지.
            tail = re.sub(r"^(?:일자로|일자에|일자|에(?![가-힣]))?\s*", "", sent[m.end():])
            body = re.sub(r"\s{2,}", " ", (sent[:m.start()] + tail).strip())
            out.append(f"{dt}: {body}" if body else f"{dt}:")
        else:
            out.append(sent)
    return out


def _raw_page_tables(pdf_bytes: bytes) -> list[list[list[list[str]]]]:
    """줄바꿈이 보존된 원본 표(쪽별). 글자 단위 줄바꿈 복원에 사용."""
    try:
        with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
            return [[[[c or "" for c in row] for row in t] for t in page.extract_tables()] for page in pdf.pages]
    except Exception:  # noqa: BLE001 - 원본 표를 못 읽으면 정제된 표로 대체
        return []


def _read_narrative(page_tables: list[list[list[list[str]]]], ncfg: dict[str, list[str]]) -> dict[str, str]:
    """Section K(1열 표가 쪽을 넘어 이어짐)를 'description' / 'comments' 본문으로 분리한다. 머리글·안내문은 제외."""
    start = [_c(x) for x in ncfg.get("start", ["K NARRATIVE"])]
    desc_t = [_c(x) for x in ncfg.get("description", ["Description of Event"])]
    com_t = [_c(x) for x in ncfg.get("comments", ["Comments"])]
    buckets: dict[str, list[str]] = {"description": [], "comments": []}
    started, mode = False, None
    for ptables in page_tables:
        for tbl in ptables:
            if not tbl or not tbl[0]:
                continue
            single = max(len(r) for r in tbl) == 1
            if not started:
                if not (single and any(_c(tbl[0][0]).startswith(t) for t in start)):
                    continue
                started, rows = True, tbl[1:]
            elif not single:
                return {k: _join_wrapped("\n".join(v)) for k, v in buckets.items()}
            else:
                rows = tbl
            for r in rows:
                cell = r[0] or ""
                cc = _c(cell)
                if any(cc.startswith(t) for t in desc_t):
                    mode = "description"
                elif any(cc.startswith(t) for t in com_t):
                    mode = "comments"
                elif mode and cell.strip():
                    buckets[mode].append(cell)
    return {k: _join_wrapped("\n".join(v)) for k, v in buckets.items()}


# ---------------------------------------------------------------------------
# 메인
# ---------------------------------------------------------------------------
def parse_label_form(pages: list[ExtractedPage], filename: str, pdf_bytes: bytes, cfg: dict[str, Any],
                     warnings: Optional[list[str]] = None):
    from app.services.causality_assessment import build_suspect_assessment, detect_assessment_method
    from app.services.cdms_parser import map_route_to_e2b_code
    from app.services.excel_parser import _map_causality, build_deterministic_narratives
    from app.services.extractor import _postprocess_extracted_e2b

    tcfg, ccfg, vocab = cfg.get("tables", {}), cfg.get("columns", {}), cfg.get("vocab", {})
    warn = warnings if warnings is not None else []
    all_text = "\n".join(p.text for p in pages)

    def al(*keys: str) -> dict[str, list[str]]:
        return {k: [_c(a) for a in ccfg.get(k, [])] for k in keys}

    kv = _read_kv(pages, cfg.get("kv", {}), cfg.get("code_fields", []))
    sc = _read_subject_columns(pages, cfg.get("subject_columns", {}))

    # --- 보고 정보 ---
    rt = kv.get("report_type", "")
    followup = any("follow" in _c(x) for x in _selected(rt))
    fu_m = re.search(r"F\s*/?\s*U\s*#\s*:?\s*(\d+)", rt, re.I)
    safety = SafetyReportInfo(
        c_1_1_sender_case_id=_opt(kv.get("report_code")), c_1_3_report_type="2", report_source="solicited",
        report_category="followup" if followup else "initial", followup_number=fu_m.group(1) if fu_m else None,
        management_no=_opt(kv.get("report_code")),
    )
    aware_n = _find_awareness(pages, cfg.get("patterns", {}).get("awareness_date", _DEFAULT_AWARE_RX))
    if aware_n:
        safety.investigator_awareness_date = _fmt_ymd(aware_n)
        safety.sponsor_awareness_date = _fmt_ymd(aware_n)  # 양식에 의뢰자 인지일이 따로 없으면 연구자 인지일과 동일
        safety.c_1_4_first_received_date = aware_n

    # --- 서명(연구책임자) ---
    pi_name = None
    for tbl in _find_tables(pages, tcfg.get("signature", ["INVESTIGATOR", "SIGNATURE"])):
        pi_name = _signature_name(tbl)
        if pi_name:
            break
    study = StudyInfo(
        c_5_3_sponsor_study_number=_opt(kv.get("protocol_no")), c_5_4_study_type="1",
        institution_name_no=_opt(kv.get("institution")), subject_id=_opt(kv.get("subject_no")),
        subject_initials=_opt(sc.get("initials") or kv.get("initials")), principal_investigator=pi_name,
        investigational_product=_opt(kv.get("product")),
    )
    reporters = [ReporterInfo(id="rep-1", c_2_r_1_4_family_name=pi_name,
                              c_2_r_2_1_organization=_opt(kv.get("institution")), c_2_r_4_qualification="1")]

    # --- 환자 ---
    sex_sel = " ".join(_selected(sc.get("sex", ""))).lower()
    sex = "1" if sex_sel.startswith("m") else ("2" if sex_sel.startswith("f") else None)
    dob_n, dob_raw = _norm_date(sc.get("birth"))
    age = re.search(r"(\d+(?:\.\d+)?)", sc.get("age", ""))
    ht = re.search(r"(\d+(?:\.\d+)?)\s*cm", sc.get("height", ""), re.I)
    wt = re.search(r"(\d+(?:\.\d+)?)\s*kg", sc.get("weight", ""), re.I)

    mh_items: list[MedicalHistoryItem] = []
    for tbl in _find_tables(pages, tcfg.get("medical_hist", ["Medical conditions"])):
        for i, r in enumerate(_read_listing(tbl, al("mh_name", "mh_start", "mh_ongoing", "mh_end", "mh_comment")), 1):
            name = _opt(r.get("mh_name"))
            if not name:
                continue
            sn, sraw = _norm_date(r.get("mh_start"))
            en, eraw = _norm_date(r.get("mh_end"))
            ong = " ".join(_selected(r.get("mh_ongoing", ""))).lower()
            mh_items.append(MedicalHistoryItem(
                id=f"mh-{i}", condition_verbatim=name, condition_en=name, start_date=sn, start_date_raw=sraw,
                end_date=en, end_date_raw=eraw,
                continuing=True if ong.startswith("y") else (False if ong.startswith("n") else None),
                comment=_opt(r.get("mh_comment"))))

    patient = PatientInfo(
        d_1_patient_id=_opt(kv.get("subject_no")), d_2_1_birth_date=dob_n, d_2_1_birth_date_raw=dob_raw,
        d_2_2a_age_value=float(age.group(1)) if age else None, d_2_2b_age_unit="a",
        d_3_body_weight_kg=float(wt.group(1)) if wt else None, d_4_height_cm=float(ht.group(1)) if ht else None,
        d_5_sex=sex, d_7_1_r_medical_history=mh_items)

    # --- AE ---
    sv = vocab.get("seriousness", {})
    reactions: list[ReactionItem] = []
    ae_recs = _ae_rows_positional(pdf_bytes, tcfg)
    action_code = None
    for i, rec in enumerate(ae_recs, 1):
        term = _opt(rec.get("term"))
        if not term:
            continue
        on_n, _ = _norm_date(re.sub(r"\s+", "", (re.search(r"\d{4}\s*/\s*\d{1,2}\s*/\s*\d{1,2}", rec.get("onset", "")) or [""])[0]))
        st_m = re.search(r"\d{4}\s*/\s*\d{1,2}\s*/\s*\d{1,2}", rec.get("stop", ""))
        st_n, _ = _norm_date(st_m.group(0)) if st_m else (None, None)
        ser_c = _c(rec.get("serious", ""))
        ser = SeriousnessCriteria(**{k: any(w in ser_c for w in words) for k, words in sv.items()})
        rel_raw = _first_kw(_c(rec.get("relationship", "")), vocab.get("relationship", []))
        who, binary = _map_causality(rel_raw or "")
        outcome = _first_kw(_c(rec.get("outcome", "")), vocab.get("outcome", []))
        intensity = _first_kw(_c(rec.get("intensity", "")), [[k, v] for k, v in vocab.get("intensity", {}).items()])
        action_code = action_code or _first_kw(_c(rec.get("counter", "")), vocab.get("action", []))
        reactions.append(ReactionItem(
            id=f"ae-{i}", e_i_1_1a_verbatim_term=term, term_en=term, e_i_1_1b_language="en",
            meddra=MedDRACoding(coding_source="reviewer_manual", verified_by_reviewer=False, candidates=[
                MedDRACandidate(llt_name=term, pt_name=term, confidence="low",
                                rationale="PDF 원문 이상사례명 (MedDRA 코딩은 검토자 확인 필요)")]),
            e_i_3_2_seriousness=ser, e_i_4_start_date=on_n, e_i_5_end_date=st_n, e_i_7_outcome=outcome,
            e_i_8_medical_confirmation=True, severity_grade=intensity,
            investigator_causality_who_umc=who, investigator_causality_binary=binary))

    if patient.d_2_2a_age_value is None:
        ref_n = (reactions[0].e_i_4_start_date if reactions else None) or aware_n
        calc_age = _age_at(dob_n, ref_n)
        if calc_age is not None:
            patient.d_2_2a_age_value = float(calc_age)

    # --- 약물 ---
    drugs: list[DrugItem] = []
    drug_alias = al("drug_name", "start", "end", "units", "daily_dose", "route", "indication", "ongoing",
                    "suspect_tick", "suspected_to_event")

    def build_drug(r: dict[str, str], char: str) -> Optional[DrugItem]:
        name = _opt(_tidy_name(r.get("drug_name")))
        if not name:
            return None
        # 표 하단 각주/범례 행('1. … : 1= …')은 약물이 아니다
        if re.match(r"^\d+\s*[.)]\s+.*[=:]", name) and not any(
                _opt(r.get(k)) for k in ("start", "end", "units", "daily_dose", "route", "indication")):
            return None
        sn, _ = _norm_date(r.get("start"))
        en, _ = _norm_date(r.get("end"))
        units = re.sub(r"\s+", "", r.get("units", "")) or None
        dose = _opt(r.get("daily_dose"))
        route = re.sub(r"\s+", "", r.get("route", "")) or None
        ind = _opt(_tidy_name(r.get("indication")))
        dosage_text = " ".join(x for x in [dose, units, "/day" if dose else ""] if x) or None
        return DrugItem(
            id=f"drug-{len(drugs) + 1}", g_k_1_characterization=char, g_k_2_2_medicinal_product_name=name,
            g_k_4_r_dosage=[DrugDosage(dose_value=dose, dose_unit=units, start_date=sn, end_date=en,
                                       ongoing=True if (_is_checked(r.get("ongoing", "")) and not en) else None,
                                       route=route, route_e2b_code=map_route_to_e2b_code(route), dosage_text=dosage_text,
                                       frequency_text=_freq_from_row(r, dose))],
            g_k_7_r_indications=[DrugIndication(verbatim=ind, indication_en=ind)] if ind else [],
            g_k_8_action_taken=None, g_k_9_i_drug_reaction_matrix=[])

    study_rows: list[DrugItem] = []
    for tbl in _find_tables(pages, tcfg.get("study_drug", ["Investigational Product", "Daily dose"])):
        for r in _read_listing(tbl, drug_alias):
            sus = " ".join(_selected(r.get("suspected_to_event", ""))).lower()
            d = build_drug(r, "1" if sus.startswith(("y", "uk")) else "2")
            if d:
                drugs.append(d)
                study_rows.append(d)
    for tbl in _find_tables(pages, tcfg.get("concomitant", ["Drug Name", "Tick if suspect"])):
        if any(_c(tok) in _sig(tbl, 1) for tok in tcfg.get("rescue_title", ["RESCUE MEDICATION"])):
            continue
        for r in _read_listing(tbl, drug_alias):
            d = build_drug(r, "1" if _is_checked(r.get("suspect_tick", "")) else "2")
            if d:
                drugs.append(d)
    if study_rows and not any(d.g_k_1_characterization == "1" for d in drugs):
        study_rows[0].g_k_1_characterization = "1"
        warn.append("의심약물: 원본 'Suspected to Event' 칸에 선택 표시가 없어 시험약(E. 항목 첫 행)을 의심약물로 임시 지정했습니다. 확인 필요.")
    for d in drugs:
        if d.g_k_1_characterization == "1":
            if action_code:
                d.g_k_8_action_taken = action_code  # type: ignore[assignment]
            rx0 = reactions[0] if reactions else None
            d.g_k_9_i_drug_reaction_matrix.append(build_suspect_assessment(
                rx0.id if rx0 else None,
                result=rx0.investigator_causality_who_umc if rx0 else None,
                who_umc=rx0.investigator_causality_who_umc if rx0 else None,
                binary=rx0.investigator_causality_binary if rx0 else None,
                method=detect_assessment_method(all_text)))

    # --- 검사 ---
    labs: list[TestResultItem] = []
    for tbl in _find_tables(pages, tcfg.get("lab", ["Test Name", "Normal value range"])):
        if any("no" in _c(" ".join(_selected(c))) and "yes" not in _c(" ".join(_selected(c))) for r in tbl[:2] for c in r if c and "yes" in _c(c)):
            warn.append("검사치: 원본에 검사 결과 '없음(No)'으로 표시되어 있습니다.")
        for r in _read_listing(tbl, al("lab_date", "lab_name", "lab_unit", "lab_low", "lab_high", "lab_result", "lab_comment")):
            nm = _opt(r.get("lab_name"))
            if not nm:
                continue
            res = _opt(r.get("lab_result"))
            is_num = bool(res and re.fullmatch(r"[<>≤≥]?\s*-?\d+(?:\.\d+)?", res))
            dn, _ = _norm_date(r.get("lab_date"))
            labs.append(TestResultItem(
                id=f"lab-{len(labs) + 1}", f_r_1_test_date=dn, f_r_2_1_test_name=nm,
                f_r_3_2_result_value=res if is_num else None, f_r_3_3_result_unit=_opt(r.get("lab_unit")),
                f_r_3_4_unstructured_result=None if is_num else res, f_r_4_normal_low=_opt(r.get("lab_low")),
                f_r_5_normal_high=_opt(r.get("lab_high")), f_r_6_comments=_opt(r.get("lab_comment"))))

    e2b = E2BR3Data(safety_report=safety, study=study, reporters=reporters, patient=patient,
                    reactions=reactions, tests_and_procedures=labs, drugs=drugs)
    assessment = _postprocess_extracted_e2b(e2b, add_institution_hash=False)
    narratives = build_deterministic_narratives(e2b)
    # Section K: 사건 경과(Description of Event) → 시간순 타임라인, Comments → 연구자 의견
    narr = _read_narrative(_raw_page_tables(pdf_bytes) or [p.tables for p in pages], cfg.get("narrative", {}))
    if narr.get("description") and e2b.reactions:
        e2b.reactions[0].clinical_course_timeline = _timeline_from_text(narr["description"])
        narratives.case_narrative_ko = _iso_dates(narr["description"])
    if narr.get("comments"):
        if e2b.reactions:
            e2b.reactions[0].investigator_opinion = narr["comments"]
        narratives.h_2_reporter_comments = narr["comments"]
    return e2b, assessment, narratives
