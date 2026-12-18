"""Official PV08B-V03 Medical Review Report (.docx) Renderer.

Loads the provided PV08B-V03 Word file directly as a base template so that
headers (title, 3x4 metadata table), footers (logo, Confidential and Proprietary,
PV08B-V03, Effective Date: 2021/05/31, page numbers), table borders, and layout
are preserved 100% intact.

Typography policy (3rd spec):
- Korean characters and digits (0-9): 맑은 고딕 (Malgun Gothic)
- English alphabetic letters (A-Z, a-z): Arial
"""

from __future__ import annotations

import copy
import re
from io import BytesIO
from pathlib import Path
from typing import Optional

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt
from lxml import etree

from app.config import get_settings
from app.runtime_paths import (
    get_external_root,
    get_templates_dir,
    get_uploaded_mrr_template_dir,
    is_frozen,
)
from app.exporters.mrr.docxtpl_renderer import DocxTplMRRRenderer
from app.exporters.mrr.view_model import build_mrr_view_model
from app.schemas.case import CaseRecord
from app.services.cdms_parser import compute_target_date_plus_days
from app.services.excel_parser import _map_causality


W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
FONT_KO_NUM = "맑은 고딕"
FONT_EN = "Arial"

_MIXED_TOKEN_RE = re.compile(r"[A-Za-z]+|[^A-Za-z]+")

OUTCOME_KO_LABELS = {
    "1": "회복됨",
    "2": "회복중",
    "3": "회복되지 않음",
    "4": "후유증을 동반한 회복",
    "5": "사망",
    "0": "알 수 없음",
}

CAUSALITY_KO_LABELS = {
    "Certain": "확실함(Certain)",
    "Probable / Likely": "상당히 확실함(Probable / Likely)",
    "Possible": "가능함(Possible)",
    "Unlikely": "가능성 적음(Unlikely)",
    "Conditional / Unclassified": "평가 곤란(Conditional / Unclassified)",
    "Unassessable / Unclassifiable": "평가 불가(Unassessable / Unclassifiable)",
}


def _first_docx(folder: Path, pattern: str = "*.docx") -> Optional[Path]:
    try:
        if folder.is_dir():
            for cand in sorted(folder.glob(pattern)):
                if cand.is_file() and not cand.name.startswith("~$"):
                    return cand
    except OSError:
        pass
    return None


def resolve_pv08b_template_info() -> tuple[Optional[Path], str]:
    """Return ``(path, source)`` using a deterministic priority.

    1. ``custom_env``       - CUSTOM_MRR_TEMPLATE_PATH
    2. ``uploaded``         - <data_dir>/mrr_template/*.docx (uploaded via the UI)
    3. ``external_folder``  - <external_root>/templates/mrr/*.docx
    4. ``exe_sibling``      - <external_root>/PV08B*.docx (frozen mode only)
    5. ``dev_repo``         - <repo>/templates/mrr/*.docx (non-frozen dev mode only)
    Otherwise ``(None, "default_fallback")`` -> generic default template.
    """
    cfg = get_settings()
    custom = cfg.resolved_custom_mrr_template_path
    if custom is not None and custom.exists():
        return custom, "custom_env"

    uploaded = _first_docx(get_uploaded_mrr_template_dir(cfg.resolved_data_dir))
    if uploaded is not None:
        return uploaded, "uploaded"

    ext_root = get_external_root()
    external = _first_docx(ext_root / "templates" / "mrr")
    if external is not None:
        return external, "external_folder"

    if is_frozen():
        sibling = _first_docx(ext_root, "PV08B*.docx")
        if sibling is not None:
            return sibling, "exe_sibling"
    else:
        dev = _first_docx(get_templates_dir() / "mrr")
        if dev is not None:
            return dev, "dev_repo"

    return None, "default_fallback"


def find_pv08b_base_template() -> Optional[Path]:
    """Locate the PV08B-V03 base template .docx (None -> generic default template is used)."""
    return resolve_pv08b_template_info()[0]


def get_mrr_template_status() -> dict:
    path, source = resolve_pv08b_template_info()
    return {
        "configured": path is not None,
        "filename": path.name if path else None,
        "source": source,
        "path": str(path) if path else None,
    }


def _apply_run_rfonts(run, ascii_font: str, east_asia_font: str) -> None:
    run.font.name = ascii_font
    rpr = run._r.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), ascii_font)
    rfonts.set(qn("w:hAnsi"), ascii_font)
    rfonts.set(qn("w:eastAsia"), east_asia_font)
    rfonts.set(qn("w:cs"), ascii_font)


def _add_mixed_font_runs(
    paragraph,
    text: str,
    *,
    font_size: Optional[Pt] = Pt(9),
    bold: Optional[bool] = None,
) -> None:
    """Split text into runs so English letters use Arial and Korean + digits use 맑은 고딕."""
    if not text:
        return
    for seg in _MIXED_TOKEN_RE.findall(text):
        run = paragraph.add_run(seg)
        if re.fullmatch(r"[A-Za-z]+", seg):
            _apply_run_rfonts(run, FONT_EN, FONT_KO_NUM)
        else:
            _apply_run_rfonts(run, FONT_KO_NUM, FONT_KO_NUM)
        if font_size is not None:
            run.font.size = font_size
        if bold is not None:
            run.bold = bold


def _fmt_slash_date(val: str | None) -> str:
    if not val:
        return "미기재"
    s = val.strip()
    digits = re.sub(r"\D", "", s)
    if len(digits) == 8 and "uk" not in s.lower():
        return f"{digits[:4]}/{digits[4:6]}/{digits[6:8]}"
    if len(digits) == 6 and digits == s and 1 <= int(digits[4:6]) <= 12:
        return f"{digits[:4]}/{digits[4:6]}/UK"
    return s.replace("-", "/")


def _fmt_dash_date(val: str | None) -> str:
    if not val:
        return "미기재"
    s = val.strip()
    digits = re.sub(r"\D", "", s)
    if len(digits) == 8 and "uk" not in s.lower():
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
    if len(digits) == 6 and digits == s and 1 <= int(digits[4:6]) <= 12:
        return f"{digits[:4]}-{digits[4:6]}-UK"
    return s.replace("/", "-")


def _deidentify_name(name: str | None) -> str:
    if not name:
        return "미기재"
    s = name.strip()
    if len(s) >= 2 and re.fullmatch(r"[가-힣]+", s):
        return f"{s[0]}{'O' * (len(s) - 1)}"
    parts = [p for p in re.split(r"\s+", s) if p]
    return ".".join(p[0].upper() for p in parts) + "." if parts else s


def _set_checkbox_state(cb_elem: etree._Element, checked: bool) -> None:
    """Set both <w:default w:val='0|1'/> and <w:checked w:val='0|1'/> inside <w:checkBox>."""
    val = "1" if checked else "0"
    for tag in ("default", "checked"):
        node = cb_elem.find(f"{{{W_NS}}}{tag}")
        if node is None:
            node = etree.SubElement(cb_elem, f"{{{W_NS}}}{tag}")
        node.set(f"{{{W_NS}}}val", val)


def _set_cell_simple_text(cell, text: str) -> None:
    """Replace text of a cell using mixed fonts (KO/digits=맑은 고딕, EN=Arial) while keeping base size/bold."""
    font_size = Pt(9)
    bold = None
    if cell.paragraphs:
        p0 = cell.paragraphs[0]
        for r in p0.runs:
            if r.font.size:
                font_size = r.font.size
            if r.bold is not None:
                bold = r.bold
            break
        for extra_p in cell.paragraphs[1:]:
            extra_p._element.getparent().remove(extra_p._element)
        p0.text = ""
        lines = text.splitlines() if text else [""]
        _add_mixed_font_runs(p0, lines[0], font_size=font_size, bold=bold)
        for line in lines[1:]:
            p_new = cell.add_paragraph()
            _add_mixed_font_runs(p_new, line, font_size=font_size, bold=bold)
    else:
        p0 = cell.add_paragraph()
        _add_mixed_font_runs(p0, text, font_size=font_size, bold=bold)


def _replace_text_after_last_checkbox(paragraph, new_tail_text: str) -> None:
    """Keep checkbox form field XML intact in a paragraph and replace trailing text using mixed fonts."""
    runs = list(paragraph.runs)
    last_fld_idx = -1
    font_size = Pt(9)
    for i, r in enumerate(runs):
        if r.font.size:
            font_size = r.font.size
        if r._r.xpath(".//w:fldChar") or r._r.xpath(".//w:instrText"):
            last_fld_idx = i
    if last_fld_idx == -1:
        paragraph.text = ""
        _add_mixed_font_runs(paragraph, new_tail_text, font_size=font_size)
        return
    # Remove trailing runs cleanly and append freshly styled mixed-font runs
    for tr in runs[last_fld_idx + 1 :]:
        tr._r.getparent().remove(tr._r)
    _add_mixed_font_runs(paragraph, new_tail_text, font_size=font_size)


def _set_paragraph_lines(cell, lines: list[tuple[str, bool]]) -> None:
    """Populate a multiline text cell with mixed-font paragraphs (KO/num=맑은 고딕, EN=Arial)."""
    base_size = Pt(9)
    if cell.paragraphs:
        for r in cell.paragraphs[0].runs:
            if r.font.size:
                base_size = r.font.size
            break

    for p in list(cell.paragraphs):
        p._element.getparent().remove(p._element)

    for text, is_bold in lines:
        p = cell.add_paragraph()
        p.paragraph_format.space_before = Pt(1)
        p.paragraph_format.space_after = Pt(2)
        _add_mixed_font_runs(p, text, font_size=base_size, bold=is_bold)


def _dosing_periods(dosages: list) -> list[tuple[str, str, str]]:
    """Return `(frequency, start, end)` display tuples for every meaningful dosing period.

    A single dosage renders exactly as before. With multiple dosages, undated/duplicate entries are
    skipped when dated entries exist so no later dosing period is dropped or shown as `미기재`.
    """
    def _fmt(dos) -> tuple[str, str, str]:
        freq = dos.frequency_text or ""
        s_dt = _fmt_dash_date(dos.start_date)
        e_dt = "ongoing" if dos.ongoing else (_fmt_dash_date(dos.end_date) if dos.end_date else "미기재")
        return freq, s_dt, e_dt

    if not dosages:
        return [("", "미기재", "미기재")]
    if len(dosages) == 1:
        return [_fmt(dosages[0])]
    dated = [d for d in dosages if d.start_date or d.end_date or d.ongoing]
    out: list[tuple[str, str, str]] = []
    for d in (dated or dosages[:1]):
        item = _fmt(d)
        if item not in out:
            out.append(item)
    return out


def build_mrr_filename(case: CaseRecord) -> str:
    """Build output filename: (MRR) {ProtocolNo}_{SubjectNo}_{AESeq}_{AETerm_EN}_draft.docx."""
    e2b = case.e2b
    protocol = (e2b.study.c_5_3_sponsor_study_number or case.case_id).strip()
    subj = (e2b.study.subject_id or e2b.patient.d_1_patient_id or "000-000").strip()
    ae_seq = (e2b.safety_report.ae_sequence_no or "00").strip()
    rx = e2b.reactions[0] if e2b.reactions else None
    ae_en = (
        (rx.meddra.selected_pt_name if (rx and rx.meddra.verified_by_reviewer and rx.meddra.selected_pt_name) else None)
        or (rx.term_en if rx else None)
        or (rx.meddra.selected_pt_name if rx else None)
        or (rx.e_i_1_1a_verbatim_term if rx else None)
        or "SAE"
    ).strip()

    def _clean(part: str) -> str:
        cleaned = re.sub(r'[<>:"/\\|?*]+', "", part)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned or "NA"

    return f"(MRR) {_clean(protocol)}_{_clean(subj)}_{_clean(ae_seq)}_{_clean(ae_en)}_draft.docx"


def render_pv08b_mrr_docx(case: CaseRecord, template_path: Optional[Path] = None) -> bytes:
    """Render CaseRecord into the official PV08B-V03 base Word template with 맑은 고딕 + Arial typography."""
    base_path = template_path or find_pv08b_base_template()
    if not base_path or not base_path.exists():
        return DocxTplMRRRenderer().render(build_mrr_view_model(case))

    try:
        doc = Document(str(base_path))
        shape_ok = len(doc.tables) >= 3 and len(doc.tables[0].rows) >= 17 and len(doc.tables[2].rows) >= 7
    except Exception:
        shape_ok = False
    if not shape_ok:  # unreadable / non-PV08B-shaped template -> generic default (never 500)
        from app.exporters.mrr.template_builder import ensure_default_mrr_template

        return DocxTplMRRRenderer(ensure_default_mrr_template()).render(build_mrr_view_model(case))
    e2b = case.e2b
    sr = e2b.safety_report
    st = e2b.study
    pt = e2b.patient
    ma = case.medical_assessment
    rx = e2b.reactions[0] if e2b.reactions else None
    suspect_drugs = [d for d in e2b.drugs if d.g_k_1_characterization in ("1", "3")]
    concom_drugs = [d for d in e2b.drugs if d.g_k_1_characterization == "2"]
    primary_suspect = suspect_drugs[0] if suspect_drugs else (e2b.drugs[0] if e2b.drugs else None)

    # 1. HEADER TABLE (3x4, repeats on every page)
    if doc.sections and doc.sections[0].header.tables:
        ht = doc.sections[0].header.tables[0]
        is_solicited = sr.report_source == "solicited" or bool(st.c_5_3_sponsor_study_number)
        source_text = (
            "■ Solicited    □ Unsolicited / Spontaneous"
            if is_solicited
            else "□ Solicited    ■ Unsolicited / Spontaneous"
        )
        _set_cell_simple_text(ht.rows[0].cells[1], source_text)
        # 양식 A 섹션의 Investigational Product 가 있으면 우선 사용(괄호 속 성분명은 제외)
        inv_product = re.sub(r"\s*[(（][^)）]*[)）]\s*$", "", st.investigational_product or "").strip()
        _set_cell_simple_text(
            ht.rows[1].cells[1],
            inv_product
            or (primary_suspect.g_k_2_2_medicinal_product_name if primary_suspect else None)
            or "미기재",
        )
        _set_cell_simple_text(ht.rows[1].cells[3], st.institution_name_no or "미기재")
        _set_cell_simple_text(ht.rows[2].cells[1], st.c_5_3_sponsor_study_number or "N/A")

        pi_display = st.principal_investigator or (
            e2b.reporters[0].c_2_r_1_4_family_name if e2b.reporters else None
        )
        if st.deidentify_pi_in_mrr:
            pi_display = _deidentify_name(pi_display)
        _set_cell_simple_text(ht.rows[2].cells[3], pi_display or "미기재")

    # 2. BODY TABLE 0 — Section A. Subject / Event Identification
    t0 = doc.tables[0]

    r0_cbs = t0.rows[0].cells[0].paragraphs[0]._p.xpath(".//w:checkBox")
    is_fu = sr.report_category == "followup"
    if len(r0_cbs) >= 2:
        _set_checkbox_state(r0_cbs[0], not is_fu)
        _set_checkbox_state(r0_cbs[1], is_fu)
        if is_fu and sr.followup_number:
            _replace_text_after_last_checkbox(
                t0.rows[0].cells[0].paragraphs[0],
                f" Follow up ({sr.followup_number})",
            )

    aware_sponsor = sr.sponsor_awareness_date or sr.investigator_awareness_date or sr.c_1_4_first_received_date
    aware_prefix = f"Follow up ({sr.followup_number or '1'})" if is_fu else "Initial"
    _set_cell_simple_text(t0.rows[1].cells[2], f"{aware_prefix}: {_fmt_slash_date(aware_sponsor)}")
    _set_cell_simple_text(
        t0.rows[1].cells[7],
        sr.management_no or sr.c_1_1_sender_case_id or case.case_id,
    )

    if pt.d_1_patient_id and "/" not in pt.d_1_patient_id and st.subject_initials:
        subj_disp = f"{pt.d_1_patient_id} / {st.subject_initials}"
    else:
        subj_disp = pt.d_1_patient_id or (
            f"{st.subject_id or '미기재'} / {st.subject_initials or '미기재'}"
        )
    _set_cell_simple_text(t0.rows[2].cells[2], subj_disp)

    ae_en = (
        (rx.meddra.selected_pt_name if (rx and rx.meddra.verified_by_reviewer and rx.meddra.selected_pt_name) else None)
        or (rx.term_en if rx else None)
        or (rx.meddra.selected_pt_name if rx else None)
        or (rx.e_i_1_1a_verbatim_term if rx else None)
        or "미기재"
    )
    _set_cell_simple_text(t0.rows[3].cells[2], ae_en)
    _set_cell_simple_text(t0.rows[4].cells[2], _fmt_slash_date(rx.e_i_4_start_date if rx else None))

    # Row 5: SAE Criteria (6 legacy checkboxes)
    ser = rx.e_i_3_2_seriousness if rx else None
    ser_flags = [
        bool(ser and ser.death),
        bool(ser and ser.life_threatening),
        bool(ser and ser.hospitalization),
        bool(ser and ser.disability),
        bool(ser and ser.congenital_anomaly),
        bool(ser and ser.other_medically_important),
    ]
    r5_cbs = t0.rows[5].cells[2]._tc.xpath(".//w:checkBox")
    for idx_s, flag in enumerate(ser_flags):
        if idx_s < len(r5_cbs):
            _set_checkbox_state(r5_cbs[idx_s], flag)

    # Rows 6-8: Related to IP/Product? (by Investigators or HCP)
    inv_who = (rx.investigator_causality_who_umc if rx else None) or ma.relatedness.who_umc_category
    inv_bin = rx.investigator_causality_binary if rx else None
    inv_custom_text: Optional[str] = None
    # 2단계 DrugsTab(G.k.9.i.2.r.3)에서 사용자가 편집한 의심약물 평가결과를 최우선 반영
    suspect = next((d for d in e2b.drugs if d.g_k_1_characterization == "1" and d.g_k_9_i_drug_reaction_matrix), None)
    m0 = suspect.g_k_9_i_drug_reaction_matrix[0] if suspect else None
    m0_text = ((m0.result_of_assessment or m0.reporter_causality or "").strip()) if m0 else ""
    if m0_text:
        mapped_who, mapped_bin = _map_causality(m0_text)
        if mapped_who:
            inv_who, inv_bin = mapped_who, mapped_bin
        else:
            inv_custom_text = m0_text  # WHO-UMC 범주 밖 자유 입력: Row 15에만 표시, 체크박스는 기존 값 유지
    if not inv_bin and inv_who:
        inv_bin = "Not Related" if inv_who == "Unlikely" else "Related"

    is_inv_na = inv_bin == "NA"
    is_inv_not_rel = inv_bin == "Not Related" or inv_who == "Unlikely"
    is_inv_rel = (not is_inv_na) and (not is_inv_not_rel) and bool(inv_who or inv_bin == "Related")

    r6_rel_cb = t0.rows[6].cells[2]._tc.xpath(".//w:checkBox")
    if r6_rel_cb:
        _set_checkbox_state(r6_rel_cb[0], is_inv_rel)

    who_related_order = [
        "Certain",
        "Probable / Likely",
        "Possible",
        "Conditional / Unclassified",
        "Unassessable / Unclassifiable",
    ]
    r6_who_cbs = t0.rows[6].cells[3]._tc.xpath(".//w:checkBox")
    for idx_w, label in enumerate(who_related_order):
        if idx_w < len(r6_who_cbs):
            _set_checkbox_state(r6_who_cbs[idx_w], is_inv_rel and inv_who == label)

    r7_notrel_cb = t0.rows[7].cells[2]._tc.xpath(".//w:checkBox")
    if r7_notrel_cb:
        _set_checkbox_state(r7_notrel_cb[0], is_inv_not_rel)
    r7_unlikely_cb = t0.rows[7].cells[3]._tc.xpath(".//w:checkBox")
    if r7_unlikely_cb:
        _set_checkbox_state(r7_unlikely_cb[0], is_inv_not_rel)

    r8_na_cb = t0.rows[8].cells[2]._tc.xpath(".//w:checkBox")
    if r8_na_cb:
        _set_checkbox_state(r8_na_cb[0], is_inv_na)

    # Row 9: Expectedness & Reference
    r9_exp_cbs = t0.rows[9].cells[2]._tc.xpath(".//w:checkBox")
    if len(r9_exp_cbs) >= 2:
        _set_checkbox_state(r9_exp_cbs[0], ma.expectedness.category == "Expected")
        _set_checkbox_state(r9_exp_cbs[1], ma.expectedness.category == "Unexpected")

    r9_ref_cbs = t0.rows[9].cells[6]._tc.xpath(".//w:checkBox")
    if len(r9_ref_cbs) >= 3:
        _set_checkbox_state(r9_ref_cbs[0], ma.expectedness.reference_type == "IB")
        _set_checkbox_state(r9_ref_cbs[1], ma.expectedness.reference_type == "Product Information")
        _set_checkbox_state(r9_ref_cbs[2], ma.expectedness.reference_type == "Other")
        pi_date = ma.expectedness.product_info_update_date or "최신 허가사항"
        _replace_text_after_last_checkbox(
            t0.rows[9].cells[6].paragraphs[1],
            f" Product Information ({pi_date})",
        )
        if ma.expectedness.other_reference_text:
            _replace_text_after_last_checkbox(
                t0.rows[9].cells[6].paragraphs[2],
                f" Other : {ma.expectedness.other_reference_text}",
            )

    # Rows 10-11: Reporting Timeline
    rt = ma.reporting_timeline
    r10_cbs = t0.rows[10].cells[2]._tc.xpath(".//w:checkBox")
    if len(r10_cbs) >= 2:
        _set_checkbox_state(r10_cbs[0], rt.regulatory_applicable)
        _set_checkbox_state(r10_cbs[1], not rt.regulatory_applicable)
        for r in t0.rows[10].cells[2].paragraphs[0].runs:
            if "MFDS" in r.text and rt.regulatory_agency:
                r.text = r.text.replace("MFDS", rt.regulatory_agency)

    target_15d = rt.target_date_15d or compute_target_date_plus_days(aware_sponsor, 15) or "미기재"
    r11_cbs = t0.rows[11].cells[2]._tc.xpath(".//w:checkBox")
    if len(r11_cbs) >= 2:
        _set_checkbox_state(r11_cbs[0], rt.regulatory_applicable and rt.timeline_type == "15_days")
        _set_checkbox_state(r11_cbs[1], rt.regulatory_applicable and rt.timeline_type == "quarterly")
        _replace_text_after_last_checkbox(
            t0.rows[11].cells[2].paragraphs[0],
            f" 15 days   (Target date : {target_15d})",
        )
        _replace_text_after_last_checkbox(
            t0.rows[11].cells[2].paragraphs[1],
            f" Quarterly  (Target date : {rt.target_date_quarterly or ''})",
        )

    # 3. BODY TABLE 0 — Comments Sub-Rows (Rows 13, 14, 15, 16)

    # Row 13: Subject 정보
    age_txt = f"만{int(pt.d_2_2a_age_value)}세" if pt.d_2_2a_age_value is not None else "연령 미기재"
    dob_txt = pt.d_2_1_birth_date_raw or _fmt_dash_date(pt.d_2_1_birth_date)
    sex_txt = "Male" if pt.d_5_sex == "1" else ("Female" if pt.d_5_sex == "2" else "Unknown")
    subj_lines: list[tuple[str, bool]] = [
        (f"{age_txt} / {dob_txt} / {sex_txt}", False),
        ("병력 정보", True),
    ]
    if pt.d_7_1_r_medical_history:
        for mh in pt.d_7_1_r_medical_history:
            cond = mh.condition_ko or mh.condition_verbatim or mh.condition_en or "미기재"
            st_d = mh.start_date_raw or _fmt_dash_date(mh.start_date)
            en_d = "ongoing" if mh.continuing else (mh.end_date_raw or _fmt_dash_date(mh.end_date))
            subj_lines.append((f"- {cond} ({st_d} ~ {en_d})", False))
    else:
        subj_lines.append(("- 특이 병력 미기재", False))
    _set_paragraph_lines(t0.rows[13].cells[1], subj_lines)

    # Row 14: AE 정보
    inv_aw = _fmt_dash_date(sr.investigator_awareness_date or sr.c_1_4_first_received_date)
    spon_aw = _fmt_dash_date(sr.sponsor_awareness_date or sr.investigator_awareness_date or sr.c_1_4_first_received_date)
    ae_info_lines: list[tuple[str, bool]] = [
        (f"Initial 인지일(연구자/의뢰자): {inv_aw} / {spon_aw}", False),
        (f"이상사례명: {ae_en}", False),
        (
            f"증상발현일: {_fmt_dash_date(rx.e_i_4_start_date if rx else None)}"
            + (f", 증상종료일: {_fmt_dash_date(rx.e_i_5_end_date)}" if rx and rx.e_i_5_end_date else ""),
            False,
        ),
    ]
    for sd in suspect_drugs:
        for freq, s_dt, e_dt in _dosing_periods(sd.g_k_4_r_dosage):
            ae_info_lines.append(
                (f"의심약물: {sd.g_k_2_2_medicinal_product_name or '미기재'} {freq} ({s_dt} ~ {e_dt})".strip(), False)
            )

    ae_info_lines.append(("병용약물", True))
    if concom_drugs:
        for cd in concom_drugs:
            dos = cd.g_k_4_r_dosage[0] if cd.g_k_4_r_dosage else None
            dose_str = f"{dos.dose_value or ''}{dos.dose_unit or ''}".strip() if dos else ""
            freq_str = (dos.frequency_text if dos else None) or ""
            s_dt = _fmt_dash_date(dos.start_date if dos else None)
            e_dt = "ongoing" if (dos and dos.ongoing) else (_fmt_dash_date(dos.end_date) if (dos and dos.end_date) else "미기재")
            ind = cd.g_k_7_r_indications[0] if cd.g_k_7_r_indications else None
            ind_str = (ind.indication_ko or ind.verbatim or ind.indication_en) if ind else ""
            line = f"- {cd.g_k_2_2_medicinal_product_name or '미기재'} {dose_str} {freq_str} ({s_dt} ~ {e_dt})"
            line = re.sub(r"\s+", " ", line).strip()
            if ind_str:
                line = f"{line}; {ind_str}"
            ae_info_lines.append((line, False))
    else:
        ae_info_lines.append(("- 병용약물 없음", False))
    _set_paragraph_lines(t0.rows[14].cells[1], ae_info_lines)

    # Row 15: AE 발현 경위 및 경과 (timeline + nested Lab table + bottom summary)
    r15_cell = t0.rows[15].cells[1]
    nested_tbl_el = None
    if r15_cell.tables:
        nested_tbl = r15_cell.tables[0]
        template_row_el = copy.deepcopy(nested_tbl.rows[1]._tr) if len(nested_tbl.rows) > 1 else None
        for r_old in list(nested_tbl.rows[1:]):
            nested_tbl._tbl.remove(r_old._tr)

        sorted_labs = sorted(
            e2b.tests_and_procedures,
            key=lambda lb: (lb.f_r_1_test_date or "99999999", lb.f_r_2_1_test_name or ""),
        )
        if sorted_labs and template_row_el is not None:
            for l_idx, lb in enumerate(sorted_labs, start=1):
                new_tr = copy.deepcopy(template_row_el)
                nested_tbl._tbl.append(new_tr)
                row_obj = nested_tbl.rows[-1]
                res_disp = (
                    f"{lb.f_r_3_2_result_value}({lb.f_r_3_3_result_unit})"
                    if lb.f_r_3_2_result_value and lb.f_r_3_3_result_unit
                    else (lb.f_r_3_2_result_value or "-")
                )
                if lb.f_r_4_normal_low or lb.f_r_5_normal_high:
                    detail_disp = f"{lb.f_r_4_normal_low or ''}-{lb.f_r_5_normal_high or ''}".strip("-")
                else:
                    detail_disp = lb.f_r_6_comments or lb.f_r_3_4_unstructured_result or "-"
                if res_disp == detail_disp:
                    res_disp = "-"

                _set_cell_simple_text(row_obj.cells[0], str(l_idx))
                _set_cell_simple_text(row_obj.cells[1], _fmt_dash_date(lb.f_r_1_test_date))
                _set_cell_simple_text(row_obj.cells[2], lb.f_r_2_1_test_name or "-")
                _set_cell_simple_text(row_obj.cells[3], res_disp)
                _set_cell_simple_text(row_obj.cells[4], detail_disp)

        nested_tbl_el = copy.deepcopy(nested_tbl._tbl)

    for child in list(r15_cell._tc):
        if child.tag in (f"{{{W_NS}}}p", f"{{{W_NS}}}tbl"):
            r15_cell._tc.remove(child)

    def _append_p(cell, text: str, bold: bool = False) -> None:
        p = cell.add_paragraph()
        p.paragraph_format.space_before = Pt(1)
        p.paragraph_format.space_after = Pt(2)
        _add_mixed_font_runs(p, text, font_size=Pt(9), bold=bold)

    timeline = (rx.clinical_course_timeline if rx else []) or []
    if timeline:
        for item in timeline:
            _append_p(r15_cell, f"• {item}")
    elif case.narratives.auto_generated:
        # Auto-built summary boilerplate is not source clinical course — it is shown in Row 16 instead.
        _append_p(r15_cell, "경과 미기재")
    else:
        _append_p(r15_cell, case.narratives.case_narrative_ko or case.narratives.h_1_case_narrative_en or "경과 미기재")

    _append_p(r15_cell, "검사항목 및 검사결과", bold=True)
    if nested_tbl_el is not None:
        r15_cell._tc.append(nested_tbl_el)

    outcome_ko = OUTCOME_KO_LABELS.get((rx.e_i_7_outcome if rx else None) or "", "미기재")
    inv_caus_ko = inv_custom_text or CAUSALITY_KO_LABELS.get(inv_who or "", inv_who or "미기재")
    _append_p(r15_cell, f"이상사례 결과: {outcome_ko}")
    _append_p(r15_cell, f"인과관계 평가: {inv_caus_ko}")
    inv_op = (rx.investigator_opinion if rx else None) or case.narratives.h_2_reporter_comments
    if inv_op:
        _append_p(r15_cell, f"(연구자 의견: {inv_op})")

    # Row 16: AE 평가
    eval_lines: list[tuple[str, bool]] = [("[문헌조사]", True)]
    selected_arts = [a for a in ma.pubmed.articles if a.selected_for_mrr]

    if ma.literature_survey_text.strip():
        for ln in ma.literature_survey_text.splitlines():
            if ln.strip():
                eval_lines.append((ln.strip(), False))
    elif ma.literature_summary_bullets:
        for b_idx, bullet in enumerate(ma.literature_summary_bullets, start=1):
            clean_b = re.sub(r"^\d+\.\s*", "", bullet.strip())
            eval_lines.append((f"{b_idx}. {clean_b}", False))
    elif selected_arts:
        for a_idx, art in enumerate(selected_arts, start=1):
            quote = art.highlighted_sentences[0].text if art.highlighted_sentences else (art.title_ko or art.title)
            id_label = f"PMID: {art.pmid}" if (art.source == "PubMed" or (art.pmid and art.pmid.isdigit())) else f"{art.source}: {art.pmid}"
            eval_lines.append((f"{a_idx}. ({art.journal}, {art.pub_year}, {id_label}) {quote}", False))
    else:
        eval_lines.append(("1. 선택된 근거 문헌이 없습니다. HITL 화면에서 문헌검색기4MRR(PubMed / Consensus)을 실행하여 문헌을 채택해 주세요.", False))

    eval_lines.append(("", False))
    eval_lines.append(("[References]", True))
    if selected_arts:
        for r_idx, art in enumerate(selected_arts, start=1):
            authors = ", ".join(art.authors[:3]) + (" et al." if len(art.authors) > 3 else "")
            doi_part = f" https://doi.org/{art.doi}" if art.doi else (f" {art.pubmed_url}" if art.pubmed_url and art.source != "PubMed" else "")
            if art.source == "PubMed" or (art.pmid and art.pmid.isdigit()):
                id_part = f"PMID: {art.pmid}."
            else:
                id_part = f"[{art.source}]"
            eval_lines.append(
                (f"{r_idx}. {art.title} {authors}. {art.journal}. {art.pub_year}. {id_part}{doi_part}".strip(), False)
            )
    else:
        eval_lines.append(("1. 채택된 참고문헌 없음", False))

    eval_lines.append(("", False))
    eval_lines.append(("[인과관계 평가]", True))
    for line in (ma.relatedness.rationale or "검토자 인과관계 평가 의견 미기재").splitlines():
        if line.strip():
            eval_lines.append((line.strip(), False))

    eval_lines.append(("", False))
    eval_lines.append(("[예측성 평가]", True))
    for line in (ma.expectedness.rationale or "최신 허가사항 기준 예측성 평가 미기재").splitlines():
        if line.strip():
            eval_lines.append((line.strip(), False))

    if case.source_document.source_format == "excel":
        auto_lines = [ln.strip() for ln in (ma.seriousness.rationale or "").splitlines() if ln.strip()]
        if case.narratives.auto_generated and case.narratives.case_narrative_ko.strip():
            auto_lines.append(case.narratives.case_narrative_ko.strip())
        if auto_lines:
            eval_lines.append(("", False))
            eval_lines.append(("[자동 요약 및 중대성 평가]", True))
            eval_lines.extend((ln, False) for ln in auto_lines)

    _set_paragraph_lines(t0.rows[16].cells[1], eval_lines)

    # 4. BODY TABLE 1 — Prepared by (CSA)
    #    Two layouts exist: legacy 5-table (separate Prepared / CSM / Head tables) and
    #    4-table (Prepared + Reviewed combined in table 1, Head of Development in table 3).
    sec_b = ma.section_b_review
    combined_sign_layout = len(doc.tables) == 4 and len(doc.tables[1].rows) >= 5
    if len(doc.tables) > 1 and doc.tables[1].rows:
        t1 = doc.tables[1]
        prep_name = case.review_metadata.reviewer_name or sec_b.prepared_by_name
        _set_cell_simple_text(t1.rows[0].cells[0], f"Prepared by\n{prep_name}")
        if case.review_metadata.reviewed_at and len(t1.rows[0].cells) > 4:
            _set_cell_simple_text(t1.rows[0].cells[4], _fmt_slash_date(case.review_metadata.reviewed_at[:10]))

    # 5. BODY TABLE 2 — Section B. Medical Review
    if len(doc.tables) > 2:
        t2 = doc.tables[2]
        b_who = sec_b.who_umc_category or ma.relatedness.who_umc_category
        b_bin = sec_b.binary_category or (
            ma.relatedness.binary_category if ma.relatedness.binary_category in ("Related", "Not Related") else None
        )
        if not b_bin and b_who:
            b_bin = "Not Related" if b_who == "Unlikely" else "Related"

        b_not_rel = b_bin == "Not Related" or b_who == "Unlikely"
        b_rel = (not b_not_rel) and bool(b_who or b_bin == "Related")

        t2_r1_rel = t2.rows[1].cells[1]._tc.xpath(".//w:checkBox")
        if t2_r1_rel:
            _set_checkbox_state(t2_r1_rel[0], b_rel)

        t2_r1_who = t2.rows[1].cells[2]._tc.xpath(".//w:checkBox")
        for idx_w, label in enumerate(who_related_order):
            if idx_w < len(t2_r1_who):
                _set_checkbox_state(t2_r1_who[idx_w], b_rel and b_who == label)

        t2_r2_notrel = t2.rows[2].cells[1]._tc.xpath(".//w:checkBox")
        if t2_r2_notrel:
            _set_checkbox_state(t2_r2_notrel[0], b_not_rel)
        t2_r2_unlikely = t2.rows[2].cells[2]._tc.xpath(".//w:checkBox")
        if t2_r2_unlikely:
            _set_checkbox_state(t2_r2_unlikely[0], b_not_rel)

        b_exp = sec_b.expectedness or (
            ma.expectedness.category if ma.expectedness.category in ("Expected", "Unexpected") else None
        )
        t2_r3_cbs = t2.rows[3].cells[1]._tc.xpath(".//w:checkBox")
        if len(t2_r3_cbs) >= 2:
            _set_checkbox_state(t2_r3_cbs[0], b_exp == "Expected")
            _set_checkbox_state(t2_r3_cbs[1], b_exp == "Unexpected")

        t2_r4_cbs = t2.rows[4].cells[1]._tc.xpath(".//w:checkBox")
        if len(t2_r4_cbs) >= 2:
            _set_checkbox_state(t2_r4_cbs[0], not sec_b.followup_required)
            _set_checkbox_state(t2_r4_cbs[1], sec_b.followup_required)
            if sec_b.followup_required and sec_b.followup_specify:
                _replace_text_after_last_checkbox(
                    t2.rows[4].cells[1].paragraphs[0],
                    f" Yes (specify) : {sec_b.followup_specify}",
                )

        if sec_b.comments or case.review_metadata.reviewer_notes:
            _set_cell_simple_text(
                t2.rows[6].cells[0],
                sec_b.comments or case.review_metadata.reviewer_notes or "",
            )

    # 6. Reviewed by (CSM) / Approved by (Head)
    if combined_sign_layout:
        if sec_b.reviewed_by_csm and len(doc.tables[1].rows) > 2:
            _set_cell_simple_text(doc.tables[1].rows[2].cells[0], f"Reviewed by\n{sec_b.reviewed_by_csm}")
        if sec_b.approved_by_head and doc.tables[3].rows:
            head_cell = doc.tables[3].rows[0].cells[0]
            label = head_cell.text.strip()
            _set_cell_simple_text(
                head_cell, f"{sec_b.approved_by_head} {label}".strip() if label else sec_b.approved_by_head
            )
    else:
        if len(doc.tables) > 3 and sec_b.reviewed_by_csm:
            _set_cell_simple_text(doc.tables[3].rows[0].cells[0], sec_b.reviewed_by_csm)
        if len(doc.tables) > 4 and sec_b.approved_by_head:
            _set_cell_simple_text(doc.tables[4].rows[0].cells[0], sec_b.approved_by_head)

    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()
