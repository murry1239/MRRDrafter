"""Synthetic tests for generalized CDMS Excel parsing / PV08B rendering across export variants.

All values are synthetic; nothing here mirrors a real study.
"""

from __future__ import annotations

import datetime
from io import BytesIO

import openpyxl
import pytest
from docx import Document

from app.exporters.mrr.pv08b_renderer import render_pv08b_mrr_docx
from app.services.excel_parser import (
    _extract_ae_detail,
    _map_causality,
    _parse_seriousness,
    extract_cases_from_excel,
    normalize_cdms_excel_date,
)

KEY = ["SUBJID", "VISIT", "RPTNO", "FUNO"]


def _wb_bytes(sheets: dict[str, tuple[list[str], list[list]]]) -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, (headers, rows) in sheets.items():
        ws = wb.create_sheet(name)
        ws.append(headers)
        for r in rows:
            ws.append(r)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _variant_a() -> bytes:
    ae_headers = KEY + [
        "SAEAETERM", "SAEAESTDAT", "SAEAEENDAT", "SAEAEDTH1", "SAEAEHOSP", "SAEAESDISAB", "SAEAESCONG",
        "SAEAESMIE", "SAEAESER", "SAEAEOUT", "SAEAEDTH", "SAENAEDTH", "SAEAEREL", "SAEAECOM",
    ]
    assert ae_headers.index("SAEAECOM") == 17
    return _wb_bytes(
        {
            # one PI row per SUBJID, cases below have different RPTNO
            "SAE_PI": (KEY + ["SAEPROT", "SAEIPO", "SAEIPNM"], [["S1", "1", "1", "1", "PROT-X", "ProdA정(substA)", "Hosp/12"]]),
            "SAE_RI": (KEY + ["SAERET", "SAEPIDAT", "SAESPONO"], [
                ["S1", "1", "1", "1", "1", "2026-04-06", "PROT-X_S1_01_1"],
                ["S1", "1", "2", "1", "1", "2026-05-06", "PROT-X_S1_02_1"],
            ]),
            "SAE_SI": (KEY + ["SAESUBJ", "SAEINIT", "SAESEX", "SAEBRTHDAT", "SAEAGE"], [
                ["S1", "1", "1", "1", "S1", "ABC", "1", "1943-11-UK", "82"],
                ["S1", "1", "2", "1", "S1", "ABC", "1", "1943-11-UK", "82"],
            ]),
            "SAE_AE": (ae_headers, [
                ["S1", "1", "1", "1", "Term one", "2026-04-UK", "2026-04-06", None, 1, None, None, None, 2, 1, None, None, 4,
                 "Detailed clinical course A"],
                ["S1", "1", "2", "1", "Term two", "2026-05-01", None, 2, None, None, None, None, "3", 3, None, None, 1, None],
            ]),
            "SAE_IP": (KEY + ["SPID", "SAEIP", "SAEIPINDC", "SAEIPDOSE", "SAEIPFREQ", "SAEIPSTDAT", "SAEIPENDAT", "SAEIPONGO", "SAEIPACN"], [
                ["S1", "1", "1", "1", "1", "6", "indication-x", "1정", "1일 1회", "2025-12-08", None, 1, "4"],
                ["S1", "1", "1", "1", "2", "6", "indication-x", "1정", "1일 1회", "2025-10-24", "2026-01-05", 1, "4"],
            ]),
            "SAE_CM": (KEY + ["SPID", "SAECMTRT", "SAECMSTDAT", "SAECMENDAT", "SAECMONGO", "SAECMFREQ", "SAECMROUTE", "SAECMINDC"], [
                ["S1", "1", "1", "1", "1", "CM-one", "2025-08-25", "2025-09-01", 1, "QD", "Per oral", "병력(4^Coronary disease)"],
                ["S1", "1", "1", "1", "2", "CM-two", "2025-08-25", None, 1, "BID", "Per oral", None],
            ]),
            "SAE_LB": (KEY + ["SPID", "SAELBDAT", "SAELBTEST", "SAELBRUL", "SAELBCOM"], [
                ["S1", "1", "1", "1", "1", "2026-01-08", "TestA", "60.2", "<10~ IU/L"],
                ["S1", "1", "1", "1", "2", "2026-01-08", "TestB", "5", "1"],
            ]),
            "SAE_GI": (KEY + ["SAEIVNA", "SAEINVM", "SAEINVDT"], [
                ["S1", "1", "1", "1", "1", "Dr Syn", "2026-04-08 09:54:07 (UTC+9)"],
                ["S1", "1", "2", "1", "1", "Dr Syn", "2026-05-08 09:54:07 (UTC+9)"],
            ]),
        }
    )


def _variant_b() -> bytes:
    ae_headers = KEY + [
        "SAEADT", "SAETYPE", "SAETYFU", "SAENOTC", "SAENOTCO", "SAEHAMDT", "SAEHDIDT", "SAEAETERM", "SAEAESTDT",
        "SAEAEENDT", "SAEAEONG", "SAEAESR", "SAEAEITS", "SAEAEREL", "SAEAECOU", "SAEAEOUT", "SAEAEDEAT",
    ]
    assert ae_headers.index("SAEAEREL") == 17
    return _wb_bytes(
        {
            "SAE_PI": (KEY + ["SAEPROT", "SAEIPO", "SAEIPNM"], [["S2", "1", "1", "1", "PROT-Y", "ProdB정(substB)", "Hosp/01"]]),
            "SAE_RI": (KEY + ["SAERET", "SAERSAN"], [["S2", "1", "1", "1", "1", "PROT-Y_S2_01_01"]]),
            "SAE_SI": (KEY + ["SAESUBJ", "SAEINIT", "SAESEX", "SAEBIR", "SAEAGE"], [["S2", "1", "1", "1", "S2", "XYZ", "2", "1994-01-17", "29"]]),
            "SAE_AE": (ae_headers, [[
                "S2", "1", "1", "1", "2024-02-23", "1", None, "2", None, "2023-07-27", "2023-07-28", "Term B",
                "2023-07-27", "2023-07-28", None, "Required inpatient hospitalization or prolongation", "Mild",
                "Unlikely", "Dose not changed", "Recovered", "2",
            ]]),
            "SAE_IP": (KEY + ["SEQ", "SAEIP", "SAEIPSTDT", "SAEIPENDT", "SAEIPDOSE", "SAEIPUNIT"], [
                ["S2", "1", "1", "1", "1", "ProdB정(substB)", None, None, None, None],
                ["S2", "1", "1", "1", "2", "ProdB정(substB)", "2023-05-20", "2023-05-20", "50", "mg"],
                ["S2", "1", "1", "1", "3", "ProdB정(substB)", "2023-06-20", "2023-06-20", "50", "mg"],
            ]),
            "SAE_NC": (KEY + ["SAEDE", "SAECOMT"], [["S2", "1", "1", "1", "Source narrative text", "Investigator remark"]]),
            "SAE_GV": (KEY + ["SAESGNM", "SAESGDT"], [["S2", "1", "1", "1", "Dr Gv", "2024-02-27"]]),
            "SAE_GI": (KEY + ["SAEIVNA", "SAEINVM"], []),
        }
    )


# ---------------------------------------------------------------- date normalization
@pytest.mark.parametrize(
    "raw,expected",
    [
        ("2026-04-08 09:54:07 (UTC+9)", ("20260408", "2026-04-08")),
        (45999, ("20251208", "2025-12-08")),
        (45999.0, ("20251208", "2025-12-08")),
        (datetime.date(2025, 1, 2), ("20250102", "2025-01-02")),
        (datetime.datetime(2025, 1, 2, 3, 4), ("20250102", "2025-01-02")),
        ("2025-01-UK", ("202501", "2025-01-UK")),
        ("1995-UK-UK", ("1995", "1995-UK-UK")),
        ("202501", ("202501", "202501")),
        ("2025", ("2025", "2025")),
        ("2025/03/04", ("20250304", "2025/03/04")),
        ("2025.03.04", ("20250304", "2025.03.04")),
    ],
)
def test_date_normalization(raw, expected):
    assert normalize_cdms_excel_date(raw) == expected


@pytest.mark.parametrize("raw", ["UKUK-UK-UK", "ongoing", "투여중", "진행중"])
def test_unknown_and_ongoing_tokens_have_no_date(raw):
    norm, _ = normalize_cdms_excel_date(raw)
    assert norm is None


# ---------------------------------------------------------------- mapping helpers
def test_causality_numeric_and_text():
    assert _map_causality("1") == ("Certain", "Related")
    assert _map_causality("4") == ("Unlikely", "Not Related")
    assert _map_causality("6") == ("Unassessable / Unclassifiable", "Related")
    assert _map_causality("Unlikely") == ("Unlikely", "Not Related")


def test_seriousness_flags_and_codes():
    assert _parse_seriousness({"SAEAEHOSP": "1"}).hospitalization is True
    assert _parse_seriousness({"SAEAEDEAT": "2"}).death is False  # 2 == No
    assert _parse_seriousness({"SAEAEDTH1": "Yes", "SAEAESMIE": "checked"}).other_medically_important is True
    assert _parse_seriousness({"SAESER": "3"}).hospitalization is True
    assert _parse_seriousness({"SAEAESR": "Required inpatient hospitalization"}).hospitalization is True
    # legacy string signature still works
    assert _parse_seriousness("Life-threatening", "").life_threatening is True


def test_column_r_fallback_safe():
    assert _extract_ae_detail({"WEIRD": "free text"}, "WEIRD") == "free text"
    assert _extract_ae_detail({"SAEAEREL": "Unlikely"}, "SAEAEREL") == ""
    assert _extract_ae_detail({"SAEAECOM": "alias text", "X": "y"}, "X") == "alias text"
    assert _extract_ae_detail({"saeaecom": "case-insens"}, None) == "case-insens"


# ---------------------------------------------------------------- Variant A
def test_variant_a_parsing():
    cases = extract_cases_from_excel(_variant_a(), "a.xlsx")
    assert len(cases) == 2  # PI must not create ghost cases nor be dropped
    c1, c2 = cases
    for c in cases:
        assert c.e2b.study.c_5_3_sponsor_study_number == "PROT-X"
        assert c.e2b.study.institution_name_no
        assert c.e2b.study.investigational_product == "ProdA정(substA)"
        assert c.e2b.study.principal_investigator == "Dr Syn"  # not the SAEIVNA checkbox "1"
    assert c1.e2b.safety_report.management_no == "PROT-X_S1_01_1"
    assert c1.e2b.safety_report.investigator_awareness_date == "2026-04-06"
    assert c1.e2b.patient.d_5_sex == "1"
    assert c1.e2b.patient.d_2_1_birth_date_raw == "1943-11-UK"

    rx1, rx2 = c1.e2b.reactions[0], c2.e2b.reactions[0]
    assert rx1.e_i_4_start_date == "202604" and rx1.e_i_5_end_date == "20260406"
    assert rx1.e_i_3_2_seriousness.hospitalization is True
    assert rx1.e_i_3_2_seriousness.death is False
    assert rx2.e_i_3_2_seriousness.death is False  # SAEAEDEAT-like "2" style flag stays False
    assert rx1.severity_grade == "Moderate"
    assert rx2.severity_grade == "Severe"
    assert rx1.investigator_causality_who_umc == "Unlikely"
    assert rx1.investigator_causality_binary == "Not Related"
    assert rx2.investigator_causality_who_umc == "Certain"
    assert rx1.clinical_course_timeline == ["Detailed clinical course A"]

    suspect = [d for d in c1.e2b.drugs if d.g_k_1_characterization == "1"]
    assert len(suspect) == 1
    assert suspect[0].g_k_2_2_medicinal_product_name == "ProdA정(substA)"  # numeric SAEIP "6" resolved
    assert suspect[0].g_k_8_action_taken == "4"
    assert suspect[0].g_k_7_r_indications[0].verbatim == "indication-x"
    d1, d2 = suspect[0].g_k_4_r_dosage
    assert d1.ongoing is True and d1.frequency_text == "1일 1회"
    assert d2.ongoing is False and d2.end_date == "20260105"  # explicit end beats ongoing flag

    cm = {d.g_k_2_2_medicinal_product_name: d for d in c1.e2b.drugs if d.g_k_1_characterization == "2"}
    cm1, cm2 = cm["CM-one"].g_k_4_r_dosage[0], cm["CM-two"].g_k_4_r_dosage[0]
    assert cm1.ongoing is False and cm1.end_date == "20250901"
    assert cm2.ongoing is True and cm2.frequency_text == "BID" and cm2.route == "Per oral"

    labs = {lb.f_r_2_1_test_name: lb for lb in c1.e2b.tests_and_procedures}
    assert labs["TestA"].f_r_6_comments == "<10~ IU/L"
    assert labs["TestB"].f_r_6_comments is None  # bare "1" flag not copied
    assert labs["TestA"].f_r_1_test_date == "20260108"


def _rows15_16(case) -> tuple[str, str, str, str]:
    doc = Document(BytesIO(render_pv08b_mrr_docx(case)))
    t0 = doc.tables[0]
    header = "\n".join(c.text for r in doc.sections[0].header.tables[0].rows for c in r.cells)
    r15 = t0.rows[15].cells[1]
    nested = "\n".join(c.text for t in r15.tables for r in t.rows for c in r.cells)
    return header, t0.rows[14].cells[1].text, r15.text + "\n" + nested, t0.rows[16].cells[1].text


def test_variant_a_rendering():
    c1 = extract_cases_from_excel(_variant_a(), "a.xlsx")[0]
    header, r14, r15, r16 = _rows15_16(c1)
    assert "ProdA정" in header and "PROT-X" in header and "Dr Syn" in header
    assert "2025-12-08 ~ ongoing" in r14
    assert "2025-10-24 ~ 2026-01-05" in r14  # second dosing period is not dropped
    assert "CM-one" in r14 and "2025-08-25 ~ 2025-09-01" in r14
    assert "CM-two" in r14 and "~ ongoing" in r14
    assert "Detailed clinical course A" in r15
    assert "해당하여 중대한 이상사례" not in r15
    assert "[자동 요약 및 중대성 평가]" in r16
    assert "중대한 이상사례(SAE)" in r16
    assert "<10~ IU/L" in r15


def test_variant_a_hospitalization_checkbox():
    c1 = extract_cases_from_excel(_variant_a(), "a.xlsx")[0]
    doc = Document(BytesIO(render_pv08b_mrr_docx(c1)))
    cbs = doc.tables[0].rows[5].cells[2]._tc.xpath(".//w:checkBox")
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    states = []
    for cb in cbs:
        el = cb.find(f"{ns}checked")
        states.append(el is not None and el.get(f"{ns}val") in (None, "1", "true", "on"))
    assert states[2] is True and not any(states[i] for i in (0, 1, 3, 4, 5))


# ---------------------------------------------------------------- Variant B
def test_variant_b_parsing_and_rendering():
    cases = extract_cases_from_excel(_variant_b(), "b.xlsx")
    assert len(cases) == 1
    c = cases[0]
    assert c.e2b.study.principal_investigator == "Dr Gv"
    assert c.e2b.patient.d_5_sex == "2"
    rx = c.e2b.reactions[0]
    # Column R is SAEAEREL -> never misread as narrative
    assert "Unlikely" not in " ".join(rx.clinical_course_timeline)
    assert rx.clinical_course_timeline[-1] == "Source narrative text"
    assert rx.e_i_3_2_seriousness.hospitalization is True and rx.e_i_3_2_seriousness.death is False
    assert c.narratives.auto_generated is False
    assert c.e2b.safety_report.investigator_awareness_date == "2024-02-23"

    suspect = [d for d in c.e2b.drugs if d.g_k_1_characterization == "1"]
    assert len(suspect) == 1 and len(suspect[0].g_k_4_r_dosage) == 3

    _, r14, r15, _ = _rows15_16(c)
    assert "미기재" not in [ln for ln in r14.splitlines() if ln.startswith("의심약물")][0]
    assert r14.count("의심약물") == 2  # blank-date row skipped, both dated periods rendered
    assert "2023-05-20 ~ 2023-05-20" in r14 and "2023-06-20 ~ 2023-06-20" in r14
    assert "Source narrative text" in r15


def test_awareness_date_priority_fallback_to_gv():
    cases = extract_cases_from_excel(_variant_b(), "b.xlsx")
    assert cases[0].e2b.safety_report.investigator_awareness_date == "2024-02-23"  # SAE_AE.SAEADT first


def test_ongoing_token_in_end_date_cell_sets_ongoing():
    wb = _wb_bytes(
        {
            "SAE_PI": (KEY + ["SAEPROT", "SAEIPO", "SAEIPNM"], [["S3", "1", "1", "1", "PROT-Z", "DrugZ", "Hosp/01"]]),
            "SAE_RI": (KEY + ["SAERET", "SAEPIDAT", "SAESPONO"], [["S3", "1", "1", "1", "1", "2026-04-01", "PROT-Z_S3_01_1"]]),
            "SAE_SI": (KEY + ["SAESUBJ", "SAESEX", "SAEAGE"], [["S3", "1", "1", "1", "S3", "1", "50"]]),
            "SAE_AE": (KEY + ["SAEAETERM", "SAEAESTDAT", "SAEAEHOSP", "SAEAEREL"], [["S3", "1", "1", "1", "Headache", "2026-03-30", 1, 4]]),
            "SAE_IP": (KEY + ["SAEIP", "SAEIPSTDT", "SAEIPENDT"], [["S3", "1", "1", "1", "DrugZ", 45999, "Ongoing"]]),
            "SAE_CM": (KEY + ["SAECMTRT", "SAECMSTDAT", "SAECMENDAT"], [["S3", "1", "1", "1", "ConMedZ", "2025-11-01", "투여중"]]),
        }
    )
    c = extract_cases_from_excel(wb, "z.xlsx")[0]
    susp = [d for d in c.e2b.drugs if d.g_k_1_characterization == "1"][0].g_k_4_r_dosage[0]
    cm = [d for d in c.e2b.drugs if d.g_k_1_characterization == "2"][0].g_k_4_r_dosage[0]
    assert susp.start_date == "20251208" and susp.ongoing is True and susp.end_date is None
    assert cm.start_date == "20251101" and cm.ongoing is True and cm.end_date is None
    _, r14, _, _ = _rows15_16(c)
    assert "2025-12-08 ~ ongoing" in r14
    assert "2025-11-01 ~ ongoing" in r14
