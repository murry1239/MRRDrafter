#!/usr/bin/env python3
"""SAE -> PV08B-V03 MRR (.docx) 95% Automated Similarity Evaluator.

Compares auto-extracted & rendered MRR (.docx) output from raw SAE files (.pdf/.xlsx)
against human-written ground-truth MRR (.docx) files across the 4 SAE-derived sections:
  1. header (15%): Header 3x4 metadata table (Source, Product, Institution, Protocol, PI)
  2. section_a_meta (25%): Section A IDs, dates, AE term, 6 SAE checkboxes, 9 Investigator causality checkboxes, 4 Timeline checkboxes + 15d target
  3. subject_and_ae_info (30%): Subject info + medical history (15%) & AE info + suspect/active concomitant drugs (15%)
  4. clinical_course_and_labs (30%): Nested Lab Table rows (15%) & Clinical course timeline/outcome/causality/opinion (15%)

Explicitly EXCLUDED (human / literature-dependent sections):
  - Expectedness & Reference (T0[9])
  - AE 평가: [문헌조사], [References], [인과관계 평가], [예측성 평가] (T0[16])
  - Prepared by & Section B. Medical Review (Body Tables 1-4)
"""

from __future__ import annotations

import argparse
import asyncio
import difflib
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from docx import Document

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.exporters.mrr.pv08b_renderer import find_pv08b_base_template, render_pv08b_mrr_docx
from app.schemas.case import CaseRecord
from app.services.excel_parser import extract_cases_from_excel
from app.services.extractor import UnsupportedLayoutError, extract_case_from_pdf


W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

SECTION_WEIGHTS = {
    "header": 0.15,
    "section_a_meta": 0.25,
    "subject_and_ae_info": 0.30,
    "clinical_course_and_labs": 0.30,
}

DEFAULT_DEMO_SAE = PROJECT_ROOT / "templates" / "sae_samples" / "(SAER) ID-ATO-OS02_000-000_00_0(Initial).pdf"
DEFAULT_DEMO_MRR = PROJECT_ROOT / "templates" / "mrr" / "(MRR)_ID-ATO-OS02_000-000_00_Chest_pain_draft.docx"


@dataclass
class FieldCheck:
    section: str
    field_name: str
    score: float
    expected: Any
    actual: Any
    hint: str = ""
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "section": self.section,
            "field": self.field_name,
            "score": round(self.score, 4),
            "expected": self.expected,
            "actual": self.actual,
            "hint": self.hint,
            "note": self.note,
        }


# ---------------------------------------------------------------------------
# Text & WordML Extraction Helpers
# ---------------------------------------------------------------------------
def _norm_masking_oo(text: str) -> str:
    """Normalize Korean de-identification masking variants 'oo' <-> '00' without altering English words."""
    return re.sub(r"(?<![A-Za-z])[oO]{2}(?![A-Za-z])", "00", text)


def _strip_bullet(text: str) -> str:
    return re.sub(r"^[\s•●■□\-·*]+", "", text or "").strip()


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("\xa0", " ")).strip()


def _norm_text(text: str, *, normalize_dates: bool = True, casefold: bool = True) -> str:
    s = _strip_bullet(_norm_ws(text))
    s = _norm_masking_oo(s)
    if normalize_dates:
        s = re.sub(r"(\d{4})[./](\d{2}|[Uu][Kk])[./](\d{2}|[Uu][Kk])", r"\1-\2-\3", s)
        s = re.sub(r"\bUK\b", "uk", s)
        s = re.sub(r"-UK\b", "-uk", s, flags=re.IGNORECASE)
    if casefold:
        s = s.lower()
    return s


def _seq_sim(a: str, b: str, *, normalize_dates: bool = True) -> float:
    na = _norm_text(a, normalize_dates=normalize_dates)
    nb = _norm_text(b, normalize_dates=normalize_dates)
    if not na and not nb:
        return 1.0
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return difflib.SequenceMatcher(None, na, nb).ratio()


def _score_text_field(
    expected: str,
    actual: str,
    *,
    allow_angle_placeholder: bool = False,
    allow_initial_literal: bool = False,
) -> tuple[float, str]:
    """Compare two single-value text fields, strictly catching '미기재' failures."""
    exp_raw = _norm_ws(expected)
    act_raw = _norm_ws(actual)
    exp_n = _norm_text(exp_raw)
    act_n = _norm_text(act_raw)

    if not exp_n and not act_n:
        return 1.0, ""
    if ("미기재" in act_n or not act_n) and exp_n and "미기재" not in exp_n:
        return 0.0, "actual_missing_or_unextracted"

    if allow_initial_literal and exp_n == "initial":
        if act_n and "미기재" not in act_n:
            return 1.0, "expected_placeholder_Initial"
        return 0.0, "missing_pi"

    if allow_angle_placeholder and "<" in exp_raw and ">" in exp_raw:
        # Verify static non-placeholder prefix/tokens match before accepting placeholder body
        static_prefix = exp_raw.split("<", 1)[0].strip()
        if static_prefix:
            if _norm_text(act_raw).startswith(_norm_text(static_prefix)):
                return 1.0, "expected_placeholder_prefix_match"
            return _seq_sim(exp_raw, act_raw), "placeholder_prefix_mismatch"
        if act_n and "미기재" not in act_n:
            return 1.0, "expected_placeholder_filled"
        return 0.0, "missing_value_for_placeholder"

    if exp_n == act_n:
        return 1.0, ""
    return _seq_sim(exp_raw, act_raw), ""


def _extract_checkboxes(element: Any) -> list[bool]:
    vals: list[bool] = []
    for cb in element.findall(f".//{{{W_NS}}}checkBox"):
        chk = cb.find(f"{{{W_NS}}}checked")
        dft = cb.find(f"{{{W_NS}}}default")
        el = chk if chk is not None else dft
        raw = el.get(f"{{{W_NS}}}val", "0") if el is not None else "0"
        vals.append(str(raw).strip().lower() in ("1", "true", "on", "yes"))
    if not vals:
        text = "".join(t.text or "" for t in element.findall(f".//{{{W_NS}}}t"))
        for ch in text:
            if ch in ("☒", "☑", "■", "◼"):
                vals.append(True)
            elif ch in ("☐", "□", "◻"):
                vals.append(False)
    return vals


def _compare_checkbox_vec(exp: list[bool], act: list[bool]) -> float:
    if not exp and not act:
        return 1.0
    if not exp or not act:
        return 0.0
    n = max(len(exp), len(act))
    matches = sum(1 for i in range(min(len(exp), len(act))) if exp[i] == act[i])
    return matches / n


def _cell_direct_lines(cell: Any) -> list[str]:
    lines: list[str] = []
    for p in cell.paragraphs:
        txt = _norm_ws(p.text)
        if txt:
            lines.append(txt)
    return lines


def _find_t0_row(t0: Any, default_idx: int, label_keywords: tuple[str, ...]) -> Any:
    if 0 <= default_idx < len(t0.rows):
        c0 = _norm_ws(t0.rows[default_idx].cells[0].text).lower()
        if any(k.lower() in c0 for k in label_keywords):
            return t0.rows[default_idx]
    for row in t0.rows:
        c0 = _norm_ws(row.cells[0].text).lower()
        if any(k.lower() in c0 for k in label_keywords):
            return row
    if 0 <= default_idx < len(t0.rows):
        return t0.rows[default_idx]
    return None


def _unique_row_cells_text(row: Any) -> list[str]:
    out: list[str] = []
    for cell in row.cells:
        txt = _norm_ws(cell.text)
        if not out or out[-1] != txt:
            out.append(txt)
    return out


def _row_value_after_label(row: Any, label_kw: str) -> str:
    uniq_cells = []
    for cell in row.cells:
        if not uniq_cells or cell._tc is not uniq_cells[-1]._tc:
            uniq_cells.append(cell)
    for idx, cell in enumerate(uniq_cells):
        if label_kw.lower() in _norm_ws(cell.text).lower() and idx + 1 < len(uniq_cells):
            return _norm_ws(uniq_cells[idx + 1].text)
    return _norm_ws(uniq_cells[-1].text) if uniq_cells else ""


def _greedy_line_f1(exp_lines: list[str], act_lines: list[str], *, threshold: float = 0.0) -> tuple[float, list[tuple[str, str, float]]]:
    """Bipartite greedy matching F1 over two lists of lines. Penalizes both missing and extra lines."""
    if not exp_lines and not act_lines:
        return 1.0, []
    if not exp_lines or not act_lines:
        details = [(e, "<MISSING>", 0.0) for e in exp_lines] + [("<EXTRA>", a, 0.0) for a in act_lines]
        return 0.0, details

    pairs: list[tuple[float, int, int]] = []
    for i, e in enumerate(exp_lines):
        for j, a in enumerate(act_lines):
            sim = _seq_sim(e, a)
            pairs.append((sim, i, j))
    pairs.sort(reverse=True, key=lambda x: x[0])

    used_e: set[int] = set()
    used_a: set[int] = set()
    matched_sum = 0.0
    mismatches: list[tuple[str, str, float]] = []

    for sim, i, j in pairs:
        if i in used_e or j in used_a or sim < threshold:
            continue
        used_e.add(i)
        used_a.add(j)
        matched_sum += sim
        if sim < 0.999:
            mismatches.append((exp_lines[i], act_lines[j], sim))

    for i, e in enumerate(exp_lines):
        if i not in used_e:
            mismatches.append((e, "<MISSING>", 0.0))
    for j, a in enumerate(act_lines):
        if j not in used_a:
            mismatches.append(("<EXTRA>", a, 0.0))

    f1 = (2.0 * matched_sum) / (len(exp_lines) + len(act_lines))
    return f1, mismatches


# ---------------------------------------------------------------------------
# Section Evaluators
# ---------------------------------------------------------------------------
def _eval_header(exp_doc: Any, act_doc: Any) -> tuple[float, list[FieldCheck]]:
    checks: list[FieldCheck] = []
    exp_hts = exp_doc.sections[0].header.tables if exp_doc.sections else []
    act_hts = act_doc.sections[0].header.tables if act_doc.sections else []
    if not exp_hts or not act_hts:
        checks.append(FieldCheck("header", "header_table", 0.0, bool(exp_hts), bool(act_hts), "pv08b_renderer.py"))
        return 0.0, checks

    eh, ah = exp_hts[0], act_hts[0]

    def _source_mode(txt: str) -> str:
        t = _norm_ws(txt)
        if re.search(r"[■◼▪☒☑]\s*Solicited", t, re.IGNORECASE):
            return "solicited"
        if re.search(r"[■◼▪☒☑]\s*Unsolicited", t, re.IGNORECASE):
            return "unsolicited"
        return t

    e_src = _source_mode(eh.rows[0].cells[1].text)
    a_src = _source_mode(ah.rows[0].cells[1].text)
    checks.append(FieldCheck("header", "Source", 1.0 if e_src == a_src else 0.0, e_src, a_src, "cdms_parser.py / pv08b_renderer.py"))

    e_prod, a_prod = _norm_ws(eh.rows[1].cells[1].text), _norm_ws(ah.rows[1].cells[1].text)
    sc, note = _score_text_field(e_prod, a_prod)
    checks.append(FieldCheck("header", "Product", sc, e_prod, a_prod, "cdms_parser.py / layout_profiles / label_form_parser.py", note))

    e_inst, a_inst = _norm_ws(eh.rows[1].cells[3].text), _norm_ws(ah.rows[1].cells[3].text)
    sc, note = _score_text_field(e_inst, a_inst)
    checks.append(FieldCheck("header", "Institution Name/No.", sc, e_inst, a_inst, "cdms_parser.py / label_form_parser.py", note))

    e_prot, a_prot = _norm_ws(eh.rows[2].cells[1].text), _norm_ws(ah.rows[2].cells[1].text)
    sc, note = _score_text_field(e_prot, a_prot)
    checks.append(FieldCheck("header", "Protocol No.", sc, e_prot, a_prot, "cdms_parser.py / label_form_parser.py", note))

    e_pi, a_pi = _norm_ws(eh.rows[2].cells[3].text), _norm_ws(ah.rows[2].cells[3].text)
    sc, note = _score_text_field(e_pi, a_pi, allow_initial_literal=True)
    checks.append(FieldCheck("header", "Principal Investigator", sc, e_pi, a_pi, "cdms_parser.py / pv08b_renderer.py", note))

    avg = sum(c.score for c in checks) / len(checks)
    return avg, checks


def _eval_section_a_meta(exp_doc: Any, act_doc: Any) -> tuple[float, list[FieldCheck]]:
    checks: list[FieldCheck] = []
    if not exp_doc.tables or not act_doc.tables:
        checks.append(FieldCheck("section_a_meta", "body_table_0", 0.0, bool(exp_doc.tables), bool(act_doc.tables), "pv08b_renderer.py"))
        return 0.0, checks

    et0, at0 = exp_doc.tables[0], act_doc.tables[0]

    # 1. Initial / Follow up checkboxes (T0[0])
    e_r0_cbs = _extract_checkboxes(et0.rows[0].cells[0]._tc)
    a_r0_cbs = _extract_checkboxes(at0.rows[0].cells[0]._tc)
    checks.append(FieldCheck("section_a_meta", "Report Category (Initial/FU cbs)", _compare_checkbox_vec(e_r0_cbs, a_r0_cbs), e_r0_cbs, a_r0_cbs, "cdms_parser.py / pv08b_renderer.py"))

    # 2. Awareness Date & Management No. (T0[1])
    e_r1 = _find_t0_row(et0, 1, ("Awareness",))
    a_r1 = _find_t0_row(at0, 1, ("Awareness",))
    e_aw, a_aw = _norm_ws(e_r1.cells[2].text), _norm_ws(a_r1.cells[2].text)
    sc, note = _score_text_field(e_aw, a_aw)
    checks.append(FieldCheck("section_a_meta", "Awareness Date", sc, e_aw, a_aw, "cdms_parser.py / pv08b_renderer.py", note))

    e_mgmt, a_mgmt = _row_value_after_label(e_r1, "Management No"), _row_value_after_label(a_r1, "Management No")
    sc, note = _score_text_field(e_mgmt, a_mgmt, allow_angle_placeholder=True)
    checks.append(FieldCheck("section_a_meta", "Management No.", sc, e_mgmt, a_mgmt, "cdms_parser.py / pv08b_renderer.py", note))

    # 3. Subject No. / Initials (T0[2])
    e_r2 = _find_t0_row(et0, 2, ("Subject No",))
    a_r2 = _find_t0_row(at0, 2, ("Subject No",))
    e_subj, a_subj = _norm_ws(e_r2.cells[2].text), _norm_ws(a_r2.cells[2].text)
    if "<스크리닝번호>" in e_subj or "이니셜" in e_subj:
        sc = 1.0 if (a_subj and "미기재 / 미기재" not in a_subj and "/" in a_subj and a_subj.split("/")[0].strip() != "미기재") else 0.0
        note = "expected_placeholder_subject"
    else:
        sc, note = _score_text_field(e_subj, a_subj)
    checks.append(FieldCheck("section_a_meta", "Subject No./ Initials", sc, e_subj, a_subj, "cdms_parser.py / pv08b_renderer.py", note))

    # 4. AE Term (T0[3]) & Onset Date (T0[4])
    e_r3 = _find_t0_row(et0, 3, ("AE Term",))
    a_r3 = _find_t0_row(at0, 3, ("AE Term",))
    e_ae, a_ae = _norm_ws(e_r3.cells[2].text), _norm_ws(a_r3.cells[2].text)
    sc, note = _score_text_field(e_ae, a_ae)
    checks.append(FieldCheck("section_a_meta", "AE Term", sc, e_ae, a_ae, "cdms_parser.py / pv08b_renderer.py", note))

    e_r4 = _find_t0_row(et0, 4, ("Onset Date",))
    a_r4 = _find_t0_row(at0, 4, ("Onset Date",))
    e_on, a_on = _norm_ws(e_r4.cells[2].text), _norm_ws(a_r4.cells[2].text)
    sc, note = _score_text_field(e_on, a_on)
    checks.append(FieldCheck("section_a_meta", "Onset Date", sc, e_on, a_on, "cdms_parser.py / pv08b_renderer.py", note))

    # 5. SAE Criteria 6 checkboxes (T0[5])
    e_r5 = _find_t0_row(et0, 5, ("SAE Criteria",))
    a_r5 = _find_t0_row(at0, 5, ("SAE Criteria",))
    e_ser = _extract_checkboxes(e_r5.cells[2]._tc)
    a_ser = _extract_checkboxes(a_r5.cells[2]._tc)
    checks.append(FieldCheck("section_a_meta", "SAE Criteria (6 cbs)", _compare_checkbox_vec(e_ser, a_ser), e_ser, a_ser, "cdms_parser.py / label_form_parser.py"))

    # 6. Investigator Relatedness 9 checkboxes (T0[6..8])
    e_rel = _extract_checkboxes(et0.rows[6]._tr) + _extract_checkboxes(et0.rows[7]._tr) + _extract_checkboxes(et0.rows[8]._tr)
    a_rel = _extract_checkboxes(at0.rows[6]._tr) + _extract_checkboxes(at0.rows[7]._tr) + _extract_checkboxes(at0.rows[8]._tr)
    checks.append(FieldCheck("section_a_meta", "Investigator Causality (9 cbs)", _compare_checkbox_vec(e_rel, a_rel), e_rel, a_rel, "cdms_parser.py / pv08b_renderer.py"))

    # 7. Reporting Timeline checkboxes (T0[10..11]) & Target Date
    e_tl_cbs = _extract_checkboxes(et0.rows[10].cells[2]._tc) + _extract_checkboxes(et0.rows[11].cells[2]._tc)
    a_tl_cbs = _extract_checkboxes(at0.rows[10].cells[2]._tc) + _extract_checkboxes(at0.rows[11].cells[2]._tc)
    checks.append(FieldCheck("section_a_meta", "Reporting Timeline (4 cbs)", _compare_checkbox_vec(e_tl_cbs, a_tl_cbs), e_tl_cbs, a_tl_cbs, "pv08b_renderer.py"))

    e_r11_txt = _norm_ws(et0.rows[11].cells[2].paragraphs[0].text) if et0.rows[11].cells[2].paragraphs else _norm_ws(et0.rows[11].cells[2].text)
    a_r11_txt = _norm_ws(at0.rows[11].cells[2].paragraphs[0].text) if at0.rows[11].cells[2].paragraphs else _norm_ws(at0.rows[11].cells[2].text)
    if "수집일 15일 이후 날짜" in e_r11_txt:
        sc = 1.0 if re.search(r"\d{4}[/-]\d{2}[/-]\d{2}", a_r11_txt) else 0.0
        note = "expected_placeholder_target_date"
    else:
        sc, note = _score_text_field(e_r11_txt, a_r11_txt)
    checks.append(FieldCheck("section_a_meta", "Reporting Target Date", sc, e_r11_txt, a_r11_txt, "cdms_parser.py / pv08b_renderer.py", note))

    # NOTE: T0[9] Expectedness & Reference is intentionally EXCLUDED per user specification.
    avg = sum(c.score for c in checks) / len(checks)
    return avg, checks


def _parse_subject_cell(lines: list[str]) -> tuple[str, list[str]]:
    if not lines:
        return "", []
    demo = lines[0]
    mh_lines: list[str] = []
    for ln in lines[1:]:
        n = _norm_text(ln)
        if n in ("병력 정보", "병력정보"):
            continue
        if n in ("특이 병력 미기재", "없음"):
            continue
        mh_lines.append(ln)
    return demo, mh_lines


def _eval_subject_info(exp_doc: Any, act_doc: Any) -> tuple[float, list[FieldCheck]]:
    checks: list[FieldCheck] = []
    et0, at0 = exp_doc.tables[0], act_doc.tables[0]
    e_row = _find_t0_row(et0, 13, ("Subject 정보", "Subject정보"))
    a_row = _find_t0_row(at0, 13, ("Subject 정보", "Subject정보"))

    e_lines = _cell_direct_lines(e_row.cells[1])
    a_lines = _cell_direct_lines(a_row.cells[1])

    e_demo, e_mh = _parse_subject_cell(e_lines)
    a_demo, a_mh = _parse_subject_cell(a_lines)

    # Demographics summary: Age / DOB / Sex
    e_parts = [p.strip() for p in e_demo.split("/")]
    a_parts = [p.strip() for p in a_demo.split("/")]
    demo_sub_scores: list[float] = []
    if len(e_parts) >= 3 and len(a_parts) >= 3:
        # Age
        if _norm_text(e_parts[0]) == "만00세":
            age_sc = 1.0 if re.search(r"만\s*\d+\s*세", a_parts[0]) else 0.0
        else:
            age_sc, _ = _score_text_field(e_parts[0], a_parts[0])
        dob_sc, _ = _score_text_field(e_parts[1], a_parts[1])
        sex_sc, _ = _score_text_field(e_parts[2], a_parts[2])
        demo_sub_scores = [age_sc, dob_sc, sex_sc]
        demo_score = sum(demo_sub_scores) / 3.0
    else:
        demo_score = _seq_sim(e_demo, a_demo)
    checks.append(FieldCheck("subject_and_ae_info", "Subject Demographics (Age/DOB/Sex)", demo_score, e_demo, a_demo, "cdms_parser.py / pv08b_renderer.py"))

    mh_score, mh_mm = _greedy_line_f1(e_mh, a_mh)
    mh_note = "; ".join(f"{e} != {a} ({s:.2f})" for e, a, s in mh_mm[:5])
    checks.append(FieldCheck("subject_and_ae_info", f"Medical History ({len(e_mh)} vs {len(a_mh)})", mh_score, e_mh, a_mh, "cdms_parser.py / label_form_parser.py", mh_note))

    score = 0.4 * demo_score + 0.6 * mh_score
    return score, checks


def _parse_ae_info_cell(lines: list[str]) -> tuple[dict[str, str], list[str], list[str]]:
    kv: dict[str, str] = {}
    suspect: list[str] = []
    concom: list[str] = []
    in_concom = False
    for ln in lines:
        low = _norm_text(ln)
        if low in ("병용약물", "병용약물 정보"):
            in_concom = True
            continue
        if in_concom:
            if low in ("병용약물 없음", "없음"):
                continue
            concom.append(ln)
            continue
        if ln.startswith("Initial 인지일") or "인지일(" in ln:
            kv["awareness"] = ln
        elif ln.startswith("이상사례명"):
            kv["ae_term"] = ln
        elif ln.startswith("증상발현일"):
            kv["onset"] = ln
        elif ln.startswith("의심약물"):
            suspect.append(ln)
    return kv, suspect, concom


def _eval_ae_info(exp_doc: Any, act_doc: Any) -> tuple[float, list[FieldCheck]]:
    checks: list[FieldCheck] = []
    et0, at0 = exp_doc.tables[0], act_doc.tables[0]
    e_row = _find_t0_row(et0, 14, ("AE 정보", "AE정보"))
    a_row = _find_t0_row(at0, 14, ("AE 정보", "AE정보"))

    e_kv, e_susp, e_conc = _parse_ae_info_cell(_cell_direct_lines(e_row.cells[1]))
    a_kv, a_susp, a_conc = _parse_ae_info_cell(_cell_direct_lines(a_row.cells[1]))

    for key, label in [("awareness", "AE Info: Awareness"), ("ae_term", "AE Info: Term"), ("onset", "AE Info: Onset")]:
        ev = e_kv.get(key, "")
        av = a_kv.get(key, "")
        sc, note = _score_text_field(ev, av)
        checks.append(FieldCheck("subject_and_ae_info", label, sc, ev, av, "cdms_parser.py / pv08b_renderer.py", note))

    susp_sc, susp_mm = _greedy_line_f1(e_susp, a_susp)
    susp_note = "; ".join(f"{e} != {a} ({s:.2f})" for e, a, s in susp_mm[:3])
    checks.append(FieldCheck("subject_and_ae_info", f"Suspect Drugs ({len(e_susp)} vs {len(a_susp)})", susp_sc, e_susp, a_susp, "cdms_parser.py / label_form_parser.py", susp_note))

    conc_sc, conc_mm = _greedy_line_f1(e_conc, a_conc)
    conc_note = "; ".join(f"{e} != {a} ({s:.2f})" for e, a, s in conc_mm[:5])
    checks.append(FieldCheck("subject_and_ae_info", f"Concomitant Drugs ({len(e_conc)} vs {len(a_conc)})", conc_sc, e_conc, a_conc, "cdms_parser.py (strikethrough filter) / label_form_parser.py", conc_note))

    meta_avg = sum(c.score for c in checks[:3]) / 3.0
    score = 0.25 * meta_avg + 0.25 * susp_sc + 0.50 * conc_sc
    return score, checks


def _extract_nested_lab_rows(cell: Any) -> list[tuple[str, str, str, str]]:
    if not cell.tables:
        return []
    nt = cell.tables[0]
    rows: list[tuple[str, str, str, str]] = []
    for idx, r in enumerate(nt.rows):
        cells = [_norm_ws(c.text) for c in r.cells]
        if idx == 0 and any(h in "".join(cells) for h in ("검사항목", "검사일", "No.")):
            continue
        # Pad or pick cols 1..4 (검사일, 검사항목, 검사결과, 상세내용)
        if len(cells) >= 5:
            t_date, t_name, t_res, t_det = cells[1], cells[2], cells[3], cells[4]
        elif len(cells) == 4:
            t_date, t_name, t_res, t_det = cells[0], cells[1], cells[2], cells[3]
        else:
            continue
        if not any((t_date, t_name, t_res, t_det)):
            continue
        rows.append((t_date, t_name, t_res, t_det))
    return rows


def _lab_row_sim(e: tuple[str, str, str, str], a: tuple[str, str, str, str]) -> float:
    w = (0.25, 0.35, 0.25, 0.15)
    return sum(w[k] * _seq_sim(e[k], a[k]) for k in range(4))


def _eval_labs(exp_doc: Any, act_doc: Any) -> tuple[float, list[FieldCheck]]:
    checks: list[FieldCheck] = []
    et0, at0 = exp_doc.tables[0], act_doc.tables[0]
    e_row = _find_t0_row(et0, 15, ("발현 경위", "경위 및 경과"))
    a_row = _find_t0_row(at0, 15, ("발현 경위", "경위 및 경과"))

    e_labs = _extract_nested_lab_rows(e_row.cells[1])
    a_labs = _extract_nested_lab_rows(a_row.cells[1])

    if not e_labs and not a_labs:
        checks.append(FieldCheck("clinical_course_and_labs", "Nested Lab Table (0 rows)", 1.0, [], [], ""))
        return 1.0, checks
    if not e_labs or not a_labs:
        checks.append(FieldCheck("clinical_course_and_labs", f"Nested Lab Table ({len(e_labs)} vs {len(a_labs)})", 0.0, e_labs[:5], a_labs[:5], "cdms_parser.py / pv08b_renderer.py"))
        return 0.0, checks

    pairs: list[tuple[float, int, int]] = []
    for i, er in enumerate(e_labs):
        for j, ar in enumerate(a_labs):
            pairs.append((_lab_row_sim(er, ar), i, j))
    pairs.sort(reverse=True, key=lambda x: x[0])

    used_e, used_a = set(), set()
    matched_sum = 0.0
    mismatches: list[str] = []
    for sim, i, j in pairs:
        if i in used_e or j in used_a:
            continue
        used_e.add(i)
        used_a.add(j)
        matched_sum += sim
        if sim < 0.999:
            mismatches.append(f"exp={e_labs[i]} vs act={a_labs[j]} ({sim:.2f})")

    for i, er in enumerate(e_labs):
        if i not in used_e:
            mismatches.append(f"MISSING={er}")
    for j, ar in enumerate(a_labs):
        if j not in used_a:
            mismatches.append(f"EXTRA={ar}")

    f1 = (2.0 * matched_sum) / (len(e_labs) + len(a_labs))

    # Light chronological order check (sorted by date non-decreasing)
    def _is_date_sorted(rows: list[tuple[str, str, str, str]]) -> bool:
        dates = [_norm_text(r[0]) for r in rows if re.match(r"^\d{4}-\d{2}-\d{2}$", _norm_text(r[0]))]
        return dates == sorted(dates)

    order_score = 1.0 if _is_date_sorted(a_labs) else 0.5
    final_lab_score = 0.9 * f1 + 0.1 * order_score

    checks.append(
        FieldCheck(
            "clinical_course_and_labs",
            f"Nested Lab Table ({len(e_labs)} vs {len(a_labs)} rows)",
            final_lab_score,
            [" | ".join(r) for r in e_labs[:8]],
            [" | ".join(r) for r in a_labs[:8]],
            "cdms_parser.py / pv08b_renderer.py",
            "; ".join(mismatches[:5]),
        )
    )
    return final_lab_score, checks


def _parse_clinical_course_cell(lines: list[str]) -> dict[str, Any]:
    course_lines: list[str] = []
    outcome = ""
    causality = ""
    opinion = ""
    for ln in lines:
        low = _norm_text(ln)
        if low in ("검사항목 및 검사결과", "검사항목및검사결과"):
            continue
        if ln.startswith("이상사례 결과"):
            outcome = ln.split(":", 1)[1].strip() if ":" in ln else ln
        elif ln.startswith("인과관계 평가"):
            causality = ln.split(":", 1)[1].strip() if ":" in ln else ln
        elif "연구자 의견" in ln:
            opinion = re.sub(r"^\(?\s*연구자\s*의견\s*:\s*", "", ln).rstrip(")").strip()
        else:
            course_lines.append(_strip_bullet(ln))
    course_text = "\n".join(course_lines).strip()
    date_tokens = sorted(set(re.findall(r"\d{4}-\d{2}-\d{2}", _norm_text(course_text))))
    return {
        "course_text": course_text,
        "date_tokens": date_tokens,
        "outcome": outcome,
        "causality": causality,
        "opinion": opinion,
    }


def _token_f1(a: str, b: str) -> float:
    toks_a = [t for t in re.split(r"[\s,.;:()\[\]\"']+", _norm_text(a)) if t]
    toks_b = [t for t in re.split(r"[\s,.;:()\[\]\"']+", _norm_text(b)) if t]
    if not toks_a and not toks_b:
        return 1.0
    if not toks_a or not toks_b:
        return 0.0
    set_a, set_b = set(toks_a), set(toks_b)
    inter = len(set_a & set_b)
    return (2.0 * inter) / (len(set_a) + len(set_b))


def _eval_clinical_course(exp_doc: Any, act_doc: Any) -> tuple[float, list[FieldCheck]]:
    checks: list[FieldCheck] = []
    et0, at0 = exp_doc.tables[0], act_doc.tables[0]
    e_row = _find_t0_row(et0, 15, ("발현 경위", "경위 및 경과"))
    a_row = _find_t0_row(at0, 15, ("발현 경위", "경위 및 경과"))

    e_cc = _parse_clinical_course_cell(_cell_direct_lines(e_row.cells[1]))
    a_cc = _parse_clinical_course_cell(_cell_direct_lines(a_row.cells[1]))

    # 1. Date token F1 (30%)
    e_dates = set(e_cc["date_tokens"])
    a_dates = set(a_cc["date_tokens"])
    if not e_dates and not a_dates:
        date_f1 = 1.0
    elif not e_dates or not a_dates:
        date_f1 = 0.0
    else:
        date_f1 = (2.0 * len(e_dates & a_dates)) / (len(e_dates) + len(a_dates))
    checks.append(FieldCheck("clinical_course_and_labs", "Course Date Tokens", date_f1, sorted(e_dates), sorted(a_dates), "cdms_parser.py / pv08b_renderer.py"))

    # 2. Clinical course body text similarity (40%)
    body_sim = 0.5 * _seq_sim(e_cc["course_text"], a_cc["course_text"]) + 0.5 * _token_f1(e_cc["course_text"], a_cc["course_text"])
    checks.append(FieldCheck("clinical_course_and_labs", "Clinical Course Text", body_sim, e_cc["course_text"][:220], a_cc["course_text"][:220], "cdms_parser.py / excel_parser.py / pv08b_renderer.py"))

    # 3. Bottom outcome, causality, investigator opinion (10% each)
    out_sc, _ = _score_text_field(e_cc["outcome"], a_cc["outcome"])
    checks.append(FieldCheck("clinical_course_and_labs", "Course Bottom Outcome", out_sc, e_cc["outcome"], a_cc["outcome"], "cdms_parser.py / pv08b_renderer.py"))

    caus_sc, _ = _score_text_field(e_cc["causality"], a_cc["causality"])
    checks.append(FieldCheck("clinical_course_and_labs", "Course Bottom Causality", caus_sc, e_cc["causality"], a_cc["causality"], "cdms_parser.py / pv08b_renderer.py"))

    op_sc, _ = _score_text_field(e_cc["opinion"], a_cc["opinion"])
    checks.append(FieldCheck("clinical_course_and_labs", "Course Investigator Opinion", op_sc, e_cc["opinion"][:160], a_cc["opinion"][:160], "cdms_parser.py / pv08b_renderer.py"))

    score = 0.30 * date_f1 + 0.40 * body_sim + 0.10 * out_sc + 0.10 * caus_sc + 0.10 * op_sc
    return score, checks


# ---------------------------------------------------------------------------
# Case Loader & Pair Evaluation
# ---------------------------------------------------------------------------
def _pick_case_from_excel(cases: list[CaseRecord], expected_doc: Any, expected_path: Path, meta: dict[str, Any]) -> CaseRecord:
    if not cases:
        raise ValueError("Excel에서 추출된 케이스가 없습니다.")
    if len(cases) == 1:
        return cases[0]

    target_subj = str(meta.get("subject_id") or "").strip()
    target_case = str(meta.get("case_id") or "").strip()
    if not target_subj and expected_doc.tables:
        t0 = expected_doc.tables[0]
        r2 = _find_t0_row(t0, 2, ("Subject No",))
        raw_subj = _norm_ws(r2.cells[2].text) if r2 is not None else ""
        cand = raw_subj.split("/")[0].strip()
        if cand and "<" not in cand:
            target_subj = cand

    for c in cases:
        if target_case and c.case_id == target_case:
            return c
        sid = (c.e2b.study.subject_id or c.e2b.patient.d_1_patient_id or "").strip()
        if target_subj and sid and sid.lower() == target_subj.lower():
            return c
        if sid and sid.lower() in expected_path.stem.lower():
            return c

    raise ValueError(
        f"Excel에 {len(cases)}개 케이스가 있으나 정답 MRR({expected_path.name})과 자동 매칭되지 않았습니다. "
        "해당 폴더에 meta.json ({\"subject_id\": \"대상자번호\"})을 추가해 주세요."
    )


def parse_sae_to_case(sae_path: Path, expected_path: Path, meta: dict[str, Any]) -> CaseRecord:
    raw = sae_path.read_bytes()
    ext = sae_path.suffix.lower()
    if ext == ".pdf":
        return asyncio.run(extract_case_from_pdf(raw, sae_path.name, is_sample_mode=False))
    if ext in (".xlsx", ".xlsm"):
        cases = extract_cases_from_excel(raw, sae_path.name)
        exp_doc = Document(str(expected_path))
        return _pick_case_from_excel(cases, exp_doc, expected_path, meta)
    raise ValueError(f"지원하지 않는 SAE 파일 형식입니다: {sae_path.name}")


def evaluate_pair(
    case_id: str,
    sae_path: Path,
    expected_mrr_path: Path,
    output_dir: Optional[Path] = None,
    meta: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Run local Zero-AI SAE extraction -> PV08B-V03 MRR generation -> score against expected .docx."""
    meta = meta or {}
    try:
        case = parse_sae_to_case(sae_path, expected_mrr_path, meta)
        gen_bytes = render_pv08b_mrr_docx(case, template_path=find_pv08b_base_template())
    except UnsupportedLayoutError as exc:
        return {
            "case_id": case_id,
            "sae_file": str(sae_path),
            "expected_file": str(expected_mrr_path),
            "status": "ERROR",
            "error": f"지원하지 않는 SAE 양식: {exc}",
            "overall_score": 0.0,
            "section_scores": {},
            "mismatches": [],
            "field_checks": [],
        }
    except Exception as exc:
        return {
            "case_id": case_id,
            "sae_file": str(sae_path),
            "expected_file": str(expected_mrr_path),
            "status": "ERROR",
            "error": f"{type(exc).__name__}: {exc}",
            "overall_score": 0.0,
            "section_scores": {},
            "mismatches": [],
            "field_checks": [],
        }

    generated_path: Optional[Path] = None
    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        generated_path = output_dir / f"{case_id}_generated.docx"
        generated_path.write_bytes(gen_bytes)

    from io import BytesIO

    exp_doc = Document(str(expected_mrr_path))
    act_doc = Document(BytesIO(gen_bytes))

    hdr_score, hdr_checks = _eval_header(exp_doc, act_doc)
    meta_score, meta_checks = _eval_section_a_meta(exp_doc, act_doc)
    subj_score, subj_checks = _eval_subject_info(exp_doc, act_doc)
    ae_score, ae_checks = _eval_ae_info(exp_doc, act_doc)
    lab_score, lab_checks = _eval_labs(exp_doc, act_doc)
    cc_score, cc_checks = _eval_clinical_course(exp_doc, act_doc)

    subj_ae_score = 0.5 * subj_score + 0.5 * ae_score
    cc_labs_score = 0.5 * lab_score + 0.5 * cc_score

    section_scores = {
        "header": round(hdr_score * 100.0, 2),
        "section_a_meta": round(meta_score * 100.0, 2),
        "subject_and_ae_info": round(subj_ae_score * 100.0, 2),
        "clinical_course_and_labs": round(cc_labs_score * 100.0, 2),
    }
    overall_pct = round(
        (
            SECTION_WEIGHTS["header"] * hdr_score
            + SECTION_WEIGHTS["section_a_meta"] * meta_score
            + SECTION_WEIGHTS["subject_and_ae_info"] * subj_ae_score
            + SECTION_WEIGHTS["clinical_course_and_labs"] * cc_labs_score
        )
        * 100.0,
        2,
    )

    all_checks = hdr_checks + meta_checks + subj_checks + ae_checks + lab_checks + cc_checks
    mismatches = sorted(
        [c.to_dict() for c in all_checks if c.score < 0.99],
        key=lambda item: item["score"],
    )

    return {
        "case_id": case_id,
        "profile_id": case.parse_report.profile_id if case.parse_report else "",
        "profile_name": case.parse_report.profile_name if case.parse_report else "",
        "sae_file": str(sae_path),
        "expected_file": str(expected_mrr_path),
        "generated_file": str(generated_path) if generated_path else None,
        "status": "PASS" if overall_pct >= 95.0 else "NEEDS_WORK",
        "overall_score": overall_pct,
        "section_scores": section_scores,
        "sub_scores": {
            "subject_info": round(subj_score * 100.0, 2),
            "ae_info": round(ae_score * 100.0, 2),
            "nested_labs": round(lab_score * 100.0, 2),
            "clinical_course": round(cc_score * 100.0, 2),
        },
        "mismatches": mismatches,
        "field_checks": [c.to_dict() for c in all_checks],
    }


def discover_case_pairs(cases_dir: Path) -> list[tuple[str, Path, Path, dict[str, Any]]]:
    pairs: list[tuple[str, Path, Path, dict[str, Any]]] = []
    if not cases_dir.exists():
        return pairs

    for sub in sorted(cases_dir.iterdir()):
        if not sub.is_dir() or sub.name in ("output", "__pycache__") or sub.name.startswith("."):
            continue
        sae_candidates = [
            p
            for p in sorted(sub.iterdir())
            if p.is_file() and not p.name.startswith("~$") and p.suffix.lower() in (".pdf", ".xlsx", ".xlsm")
        ]
        mrr_candidates = [
            p
            for p in sorted(sub.iterdir())
            if p.is_file()
            and not p.name.startswith("~$")
            and not p.name.endswith("_generated.docx")
            and p.suffix.lower() == ".docx"
        ]
        if not sae_candidates or not mrr_candidates:
            continue
        meta_path = sub / "meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        pairs.append((sub.name, sae_candidates[0], mrr_candidates[0], meta))
    return pairs


def render_markdown_report(summary: dict[str, Any]) -> str:
    lines: list[str] = [
        "# MRR 95% 자동 채점 리포트 (`eval_mrr_diff.py`)",
        "",
        f"- **목표 기준**: `{summary['target_pct']:.1f}%` (제외: Expectedness, `[문헌조사]`/`[References]`/`[인과관계·예측성 평가]`, `Section B`)",
        f"- **총 케이스 수**: `{summary['case_count']}`건",
        f"- **평균 일치율**: **`{summary['average_score']:.2f}%`** · **판정**: `{summary['overall_status']}`",
        "",
        "## 케이스별 요약",
        "",
        "| Case | Profile | Overall | Header (15%) | Sec A (25%) | Subject+AE (30%) | Course+Labs (30%) | Status |",
        "|---|---|---:|---:|---:|---:|---:|---|",
    ]

    for r in summary["results"]:
        ss = r.get("section_scores") or {}
        lines.append(
            f"| `{r['case_id']}` | `{r.get('profile_id') or '-'}` | "
            f"**{r['overall_score']:.2f}%** | {ss.get('header', 0):.1f}% | {ss.get('section_a_meta', 0):.1f}% | "
            f"{ss.get('subject_and_ae_info', 0):.1f}% | {ss.get('clinical_course_and_labs', 0):.1f}% | `{r['status']}` |"
        )

    lines.append("")
    lines.append("## 불일치 / 개선 필요 항목 상세 (낮은 점수 순)")
    lines.append("")

    for r in summary["results"]:
        lines.append(f"### `{r['case_id']}` ({r['overall_score']:.2f}% · `{r['status']}`)")
        if r.get("error"):
            lines.append(f"- **오류**: `{r['error']}`")
            lines.append("")
            continue
        mm = r.get("mismatches") or []
        if not mm:
            lines.append("- 모든 채점 항목이 기준에 일치합니다 (불일치 없음).")
            lines.append("")
            continue
        for item in mm:
            exp_s = json.dumps(item["expected"], ensure_ascii=False)
            act_s = json.dumps(item["actual"], ensure_ascii=False)
            if len(exp_s) > 220:
                exp_s = exp_s[:217] + "..."
            if len(act_s) > 220:
                act_s = act_s[:217] + "..."
            note_s = f" *(note: {item['note']})*" if item.get("note") else ""
            hint_s = f" → 점검 대상: `{item['hint']}`" if item.get("hint") else ""
            lines.append(
                f"- **[{item['section']}] {item['field']}** (`{item['score']*100:.1f}%`){note_s}{hint_s}\n"
                f"  - Expected: {exp_s}\n"
                f"  - Actual  : {act_s}"
            )
        lines.append("")
    return "\n".join(lines)


def run_evaluation(
    *,
    cases_dir: Path,
    output_dir: Path,
    demo: bool = False,
    target_pct: float = 95.0,
) -> dict[str, Any]:
    if demo:
        pairs = [("demo_ID-ATO-OS02", DEFAULT_DEMO_SAE, DEFAULT_DEMO_MRR, {})]
    else:
        pairs = discover_case_pairs(cases_dir)

    results = [
        evaluate_pair(cid, sae_p, mrr_p, output_dir=output_dir, meta=meta)
        for cid, sae_p, mrr_p, meta in pairs
    ]

    avg = round(sum(r["overall_score"] for r in results) / len(results), 2) if results else 0.0
    all_pass = bool(results) and all(r["overall_score"] >= target_pct and r["status"] != "ERROR" for r in results)
    summary = {
        "target_pct": target_pct,
        "case_count": len(results),
        "average_score": avg,
        "overall_status": "PASS" if (all_pass and avg >= target_pct) else ("NO_CASES" if not results else "NEEDS_WORK"),
        "results": results,
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "eval_report.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (output_dir / "eval_report.md").write_text(
        render_markdown_report(summary),
        encoding="utf-8",
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate SAE -> MRR (.docx) accuracy against ground-truth MRR files.")
    parser.add_argument("--cases-dir", default=str(PROJECT_ROOT / "eval_samples"), help="Folder containing case_01..case_03 subfolders.")
    parser.add_argument("--output-dir", default="", help="Output directory (defaults to <cases-dir>/output).")
    parser.add_argument("--demo", action="store_true", help="Evaluate built-in ID-ATO-OS02 sample pair in templates/.")
    parser.add_argument("--target", type=float, default=95.0, help="Target pass percentage (default: 95.0).")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if any case or average is below target.")
    args = parser.parse_args(argv)

    cases_dir = Path(args.cases_dir)
    output_dir = Path(args.output_dir) if args.output_dir else (cases_dir / "output")

    summary = run_evaluation(
        cases_dir=cases_dir,
        output_dir=output_dir,
        demo=args.demo,
        target_pct=args.target,
    )

    if summary["case_count"] == 0:
        print(f"[INFO] 평가할 샘플 쌍을 찾지 못했습니다: {cases_dir}")
        print("       eval_samples/case_01..03 폴더에 SAE(.pdf/.xlsx)와 정답 MRR(.docx)을 넣거나 --demo 로 실행하세요.")
        return 1 if args.strict else 0

    print(f"=== MRR Evaluation Summary (Target >= {summary['target_pct']:.1f}%) ===")
    for r in summary["results"]:
        ss = r.get("section_scores") or {}
        print(
            f"  - {r['case_id']}: {r['overall_score']:.2f}% [{r['status']}] "
            f"(Header={ss.get('header', 0):.1f}%, SecA={ss.get('section_a_meta', 0):.1f}%, "
            f"Subj+AE={ss.get('subject_and_ae_info', 0):.1f}%, Course+Lab={ss.get('clinical_course_and_labs', 0):.1f}%)"
        )
    print(f"Average: {summary['average_score']:.2f}% -> {summary['overall_status']}")
    print(f"Reports: {output_dir / 'eval_report.md'}")

    if args.strict and summary["overall_status"] != "PASS":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
