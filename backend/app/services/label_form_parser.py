"""'label_form' 엔진: YAML 프로필(profiles/*.yaml)의 라벨·열 별칭·키워드로 SAE 양식을 읽는다.

대상: ID-LAS-P401처럼 A~J 섹션 표 + AE 표(① Seriousness ~ ⑤ Outcome)가 페이지를 넘어 이어지는 양식.
- 키-값 표 / 머리글 기반 목록 표(약물·검사·병력)는 표 구조로 읽는다(열 번호 하드코딩 없음).
- AE 표는 셀이 쪽 경계에서 갈라지고 워터마크가 겹쳐 표 구조가 깨지므로, 열의 x좌표 범위로 단어를 모아 읽는다.
- 환자 값은 로그/콘솔에 출력하지 않는다.
"""

from __future__ import annotations

import re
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


def _sig(tbl: list[list[str]], rows: int = 3) -> str:
    return _c(" ".join(c for r in tbl[:rows] for c in r if c))


def _find_tables(pages: list[ExtractedPage], tokens: list[str]) -> list[list[list[str]]]:
    toks = [_c(t) for t in tokens]
    return [t for p in pages for t in p.tables if t and all(tok in _sig(t) for tok in toks)]


# ---------------------------------------------------------------------------
# 키-값
# ---------------------------------------------------------------------------
def _read_kv(pages: list[ExtractedPage], kv_cfg: dict[str, list[str]]) -> dict[str, str]:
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
                            for nxt in row[ci + 1:]:
                                if nxt and _c(nxt) not in all_labels:
                                    out[key] = _clean(nxt)
                                    done = True
                                    break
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
                                rec[k] = (rec[k] + " " + more).strip()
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
# 메인
# ---------------------------------------------------------------------------
def parse_label_form(pages: list[ExtractedPage], filename: str, pdf_bytes: bytes, cfg: dict[str, Any],
                     warnings: Optional[list[str]] = None):
    from app.services.cdms_parser import map_route_to_e2b_code
    from app.services.excel_parser import _map_causality, build_deterministic_narratives
    from app.services.extractor import _postprocess_extracted_e2b

    tcfg, ccfg, vocab = cfg.get("tables", {}), cfg.get("columns", {}), cfg.get("vocab", {})
    warn = warnings if warnings is not None else []

    def al(*keys: str) -> dict[str, list[str]]:
        return {k: [_c(a) for a in ccfg.get(k, [])] for k in keys}

    kv = _read_kv(pages, cfg.get("kv", {}))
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

    # --- 서명(연구책임자) ---
    pi_name = None
    for tbl in _find_tables(pages, tcfg.get("signature", ["INVESTIGATOR"])):
        for r in tbl[1:]:
            txt = next((_clean(c) for c in r if _clean(c) and not re.search(r"tel|fax|e-?mail", c, re.I)), "")
            if txt:
                pi_name = txt
                break
        if pi_name:
            break
    study = StudyInfo(
        c_5_3_sponsor_study_number=_opt(kv.get("protocol_no")), c_5_4_study_type="1",
        institution_name_no=_opt(kv.get("institution")), subject_id=_opt(kv.get("subject_no")),
        subject_initials=_opt(sc.get("initials") or kv.get("initials")), principal_investigator=pi_name,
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

    # --- 약물 ---
    drugs: list[DrugItem] = []
    drug_alias = al("drug_name", "start", "end", "units", "daily_dose", "route", "indication", "ongoing",
                    "suspect_tick", "suspected_to_event")

    def build_drug(r: dict[str, str], char: str) -> Optional[DrugItem]:
        name = _opt(r.get("drug_name"))
        if not name:
            return None
        sn, _ = _norm_date(r.get("start"))
        en, _ = _norm_date(r.get("end"))
        units = re.sub(r"\s+", "", r.get("units", "")) or None
        dose = _opt(r.get("daily_dose"))
        route = re.sub(r"\s+", "", r.get("route", "")) or None
        ind = _opt(r.get("indication"))
        dosage_text = " ".join(x for x in [dose, units, "/day" if dose else ""] if x) or None
        return DrugItem(
            id=f"drug-{len(drugs) + 1}", g_k_1_characterization=char, g_k_2_2_medicinal_product_name=name,
            g_k_4_r_dosage=[DrugDosage(dose_value=dose, dose_unit=units, start_date=sn, end_date=en,
                                       ongoing=True if (_is_checked(r.get("ongoing", "")) and not en) else None,
                                       route=route, route_e2b_code=map_route_to_e2b_code(route), dosage_text=dosage_text)],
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
            if reactions:
                d.g_k_9_i_drug_reaction_matrix.append(DrugReactionAssessment(
                    reaction_id=reactions[0].id, reporter_causality=reactions[0].investigator_causality_who_umc,
                    company_causality_who_umc=reactions[0].investigator_causality_who_umc,
                    company_causality_binary=reactions[0].investigator_causality_binary))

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
    assessment = _postprocess_extracted_e2b(e2b)
    narratives = build_deterministic_narratives(e2b)
    # 1열 서술 표(사건 경과 등)는 보고자 코멘트로 보존
    free = [_clean(t[0][0]) for p in pages for t in p.tables if t and max(len(r) for r in t) == 1 and _clean(t[0][0])]
    texts = [_clean(c) for p in pages for t in p.tables if t and max(len(r) for r in t) == 1 for r in t for c in r if _clean(c)]
    if texts:
        narratives.h_2_reporter_comments = " ".join(dict.fromkeys(texts))
    return e2b, assessment, narratives
