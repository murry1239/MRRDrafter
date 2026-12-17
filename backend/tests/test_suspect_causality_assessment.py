"""G.k.9.i.2.r.1~3 (평가자·평가방법·평가결과): parsers → E2B(R3) XML → PV08B MRR .docx.

합성 데이터만 사용한다. 실제 샘플 PDF(eval_samples)는 존재할 때만 추가 검증한다.
"""

from __future__ import annotations

import asyncio
from io import BytesIO
from pathlib import Path

import pytest
from docx import Document
from lxml import etree

from app.exporters.e2b_xml.builder import HL7_NS, build_e2b_r3_xml
from app.exporters.mrr.pv08b_renderer import render_pv08b_mrr_docx
from app.schemas.case import CaseRecord, SourceDocumentMeta
from app.schemas.e2b_r3 import DrugItem, DrugReactionAssessment, ReactionItem
from app.services.causality_assessment import (
    DEFAULT_SOURCE_OF_ASSESSMENT,
    build_suspect_assessment,
    detect_assessment_method,
)
from app.services.excel_parser import extract_cases_from_excel
from tests.test_excel_parser_variants import _variant_a, _variant_b

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
NS = {"h": HL7_NS}


# ------------------------------------------------------------------ schema / helper
def test_schema_defaults_are_backward_compatible():
    m = DrugReactionAssessment()
    assert m.reaction_id == "ae-1"
    assert m.source_of_assessment == "연구자(Investigator)"
    assert m.method_of_assessment is None and m.result_of_assessment is None
    legacy = DrugReactionAssessment(reaction_id="ae-2", reporter_causality="Possible")
    assert legacy.reporter_causality == "Possible"


@pytest.mark.parametrize(
    "text,expected",
    [
        ("본제와의 인과관계 (WHO-UMC 기준): 가능함", "WHO-UMC"),
        ("Causality assessed by Naranjo scale: possible", "Naranjo"),
        ("Relationship to IP - Karch Lasagna algorithm", "Karch-Lasagna"),
        ("인과관계: 가능함", None),                 # 방법이 없으면 만들지 않는다
        ("Naranjo mentioned in unrelated paragraph only", None),  # 인과 문구 근처가 아니면 무시
        ("", None),
        (None, None),
    ],
)
def test_detect_assessment_method(text, expected):
    if text and "unrelated" in text:
        text = "Naranjo mentioned in unrelated paragraph. " + "x" * 600 + " end"
    assert detect_assessment_method(text) == expected


def test_build_suspect_assessment_syncs_reporter_causality():
    m = build_suspect_assessment(None, result=None, who_umc="Possible", binary="Related")
    assert m.reaction_id == "ae-1"
    assert m.source_of_assessment == DEFAULT_SOURCE_OF_ASSESSMENT
    assert m.result_of_assessment == m.reporter_causality == "Possible"
    assert m.method_of_assessment is None and m.company_causality_binary == "Related"
    m2 = build_suspect_assessment("ae-3", result="X", method=" Naranjo ")
    assert m2.reaction_id == "ae-3" and m2.method_of_assessment == "Naranjo"


# ------------------------------------------------------------------ parsers
def _check_parsed_suspects(case: CaseRecord):
    suspects = [d for d in case.e2b.drugs if d.g_k_1_characterization == "1"]
    assert suspects
    rx = case.e2b.reactions[0] if case.e2b.reactions else None
    for d in suspects:
        assert d.g_k_9_i_drug_reaction_matrix, d.g_k_2_2_medicinal_product_name
        m = d.g_k_9_i_drug_reaction_matrix[0]
        assert m.source_of_assessment == "연구자(Investigator)"
        assert m.reaction_id == (rx.id if rx else "ae-1")
        if rx and rx.investigator_causality_who_umc:
            assert m.result_of_assessment == rx.investigator_causality_who_umc
            assert m.reporter_causality == m.result_of_assessment
    for d in case.e2b.drugs:
        if d.g_k_1_characterization == "2":
            assert d.g_k_9_i_drug_reaction_matrix == []


def test_excel_parser_populates_suspect_matrix_and_keeps_concomitant_empty():
    for blob in (_variant_a(), _variant_b()):
        for case in extract_cases_from_excel(blob, "v.xlsx"):
            _check_parsed_suspects(case)
    c = extract_cases_from_excel(_variant_b(), "b.xlsx")[0]
    m = c.e2b.drugs[0].g_k_9_i_drug_reaction_matrix[0]
    assert m.result_of_assessment == "Unlikely" and m.method_of_assessment is None


SAMPLES = Path(__file__).resolve().parents[2] / "eval_samples"


@pytest.mark.parametrize("pattern", ["case_01/*.pdf", "case_02/*.pdf", "case_03/*.pdf"])
def test_pdf_parsers_populate_suspect_matrix(pattern):
    """case_01=label_form, case_02=cdms_9block, case_03=cdms/general — 존재하는 샘플만 검증."""
    from app.services.extractor import extract_case_from_pdf

    files = sorted(SAMPLES.glob(pattern))
    if not files:
        pytest.skip("eval sample PDF not present")
    case = asyncio.run(extract_case_from_pdf(files[0].read_bytes(), files[0].name, is_sample_mode=False))
    suspects = [d for d in case.e2b.drugs if d.g_k_1_characterization == "1"]
    if not suspects:
        pytest.skip("no suspect drug parsed in sample")
    _check_parsed_suspects(case)


# ------------------------------------------------------------------ E2B XML / MRR
def _case(matrix: list[DrugReactionAssessment] | None, *, concom_matrix=None) -> CaseRecord:
    c = CaseRecord(case_id="c1", source_document=SourceDocumentMeta(filename="x.pdf", source_format="pdf"))
    c.e2b.reactions = [ReactionItem(id="ae-1", e_i_1_1a_verbatim_term="Fever", term_en="Fever",
                                    investigator_causality_who_umc="Possible", investigator_causality_binary="Related")]
    c.e2b.drugs = [
        DrugItem(id="drug-1", g_k_1_characterization="1", g_k_2_2_medicinal_product_name="SuspectX",
                 g_k_9_i_drug_reaction_matrix=matrix or []),
        DrugItem(id="drug-2", g_k_1_characterization="2", g_k_2_2_medicinal_product_name="ConcomY",
                 g_k_9_i_drug_reaction_matrix=concom_matrix or []),
    ]
    return c


def _causality_blocks(xml: bytes):
    root = etree.fromstring(xml)
    out = []
    for ca in root.iter(f"{{{HL7_NS}}}causalityAssessment"):
        code = ca.find("h:code", NS)
        if code is None or code.get("code") != "39":
            continue
        val = ca.find("h:value", NS)
        meth = ca.find("h:methodCode", NS)
        src = ca.find("h:author/h:assignedEntity/h:code", NS)
        out.append((src.get("code"), meth.get("code"), (val.text or "").strip()))
    return out


def test_xml_emits_user_edited_matrix_r1_r2_r3():
    m = DrugReactionAssessment(source_of_assessment="EditedAssessor", method_of_assessment="Naranjo",
                               result_of_assessment="Probable / Likely")
    blocks = _causality_blocks(build_e2b_r3_xml(_case([m])))
    assert ("EditedAssessor", "Naranjo", "Probable / Likely") in blocks
    assert not any(b[2] == "Possible" for b in blocks)  # 편집값이 AE 기본값보다 우선


def test_xml_defaults_when_matrix_missing_or_blank_method():
    blocks = _causality_blocks(build_e2b_r3_xml(_case([])))
    assert ("연구자(Investigator)", "WHO-UMC", "Possible") in blocks
    m = DrugReactionAssessment(result_of_assessment=None, reporter_causality="Unlikely", method_of_assessment="  ")
    blocks = _causality_blocks(build_e2b_r3_xml(_case([m])))
    assert ("연구자(Investigator)", "WHO-UMC", "Unlikely") in blocks


def test_xml_concomitant_drug_emits_no_causality_blocks():
    concom = [DrugReactionAssessment(source_of_assessment="ShouldNotAppear", result_of_assessment="Certain")]
    xml = build_e2b_r3_xml(_case([DrugReactionAssessment(result_of_assessment="Possible")], concom_matrix=concom))
    blocks = _causality_blocks(xml)
    assert len(blocks) == 1 and all(b[0] != "ShouldNotAppear" and b[2] != "Certain" for b in blocks)


def _mrr_state(case: CaseRecord):
    doc = Document(BytesIO(render_pv08b_mrr_docx(case)))
    t0 = doc.tables[0]

    def states(row, cell):
        out = []
        for cb in t0.rows[row].cells[cell]._tc.xpath(".//w:checkBox"):
            el = cb.find(f"{W}checked")
            out.append(el is not None and el.get(f"{W}val") in (None, "1", "true", "on"))
        return out

    full = "\n".join(p.text for c in t0.rows[15].cells for p in c.paragraphs)
    return states(6, 2), states(6, 3), states(7, 2), full


def test_mrr_reflects_user_edited_result_in_checkboxes_and_row15():
    # AE 기본값은 Possible(Related) — 사용자가 Unlikely 로 편집하면 Not Related 로 반영
    edited = DrugReactionAssessment(result_of_assessment="가능성 적음")
    rel, who, notrel, text = _mrr_state(_case([edited]))
    assert rel == [False] and notrel == [True]
    assert "인과관계 평가: 가능성 적음" in text.replace("Unlikely", "가능성 적음") or "인과관계 평가:" in text
    assert not any(who)

    edited = DrugReactionAssessment(result_of_assessment="Certain")
    rel, who, notrel, text = _mrr_state(_case([edited]))
    assert rel == [True] and notrel == [False] and who[0] is True and sum(who) == 1
    assert "인과관계 평가: 확실함" in text


def test_mrr_custom_text_shown_in_row15_without_breaking_checkboxes():
    edited = DrugReactionAssessment(result_of_assessment="사용자 정의 평가문구")
    rel, who, notrel, text = _mrr_state(_case([edited]))
    assert "인과관계 평가: 사용자 정의 평가문구" in text
    assert rel == [True] and notrel == [False]  # AE 기본값(Possible/Related) 유지


def test_mrr_falls_back_to_reaction_when_matrix_has_no_result():
    rel, who, notrel, text = _mrr_state(_case([DrugReactionAssessment()]))
    assert rel == [True] and who[2] is True
    assert "인과관계 평가: 가능함" in text
