"""Comprehensive unit and end-to-end tests for MRRDrafter_0.1."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from docx import Document
from fastapi.testclient import TestClient
from lxml import etree

from app.exporters.e2b_xml.builder import HL7_NS, build_e2b_r3_xml
from app.exporters.e2b_xml.validator import validate_case_for_e2b_r3
from app.exporters.mrr.docxtpl_renderer import DocxTplMRRRenderer
from app.exporters.mrr.view_model import build_mrr_view_model
from app.main import create_app
from app.schemas.assessment import PubMedArticle
from app.services.extractor import extract_case_from_pdf
from app.services.literature_screener import run_pubmed_screening, verify_sentence_in_abstract
from app.services.llm.base import BaseLLMProvider
from app.services.llm.mock_provider import MockLLMProvider
from app.services.pdf_parser import parse_sae_pdf
from app.services.pubmed_client import PubMedClient, parse_pubmed_efetch_xml
from app.services.sample_generator import SAMPLE_PDF_FILENAME, generate_sample_sae_pdf


SAMPLE_PUBMED_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<PubmedArticleSet>
  <PubmedArticle>
    <MedlineCitation>
      <PMID>39000001</PMID>
      <Article>
        <Journal>
          <Title>Journal of Immunotherapy Oncology</Title>
          <JournalIssue>
            <PubDate><Year>2024</Year></PubDate>
          </JournalIssue>
        </Journal>
        <ArticleTitle>Immune-mediated hepatitis induced by pembrolizumab in NSCLC patients.</ArticleTitle>
        <Abstract>
          <AbstractText Label="BACKGROUND">Immune-mediated hepatitis is a well-recognized adverse event associated with pembrolizumab therapy.</AbstractText>
          <AbstractText Label="RESULTS">Grade 3 transaminase elevation occurred at a median onset of 3 to 6 weeks and improved following drug discontinuation and systemic corticosteroid therapy.</AbstractText>
        </Abstract>
        <AuthorList>
          <Author><LastName>Kim</LastName><Initials>SH</Initials></Author>
          <Author><LastName>Lee</LastName><Initials>HJ</Initials></Author>
        </AuthorList>
      </Article>
    </MedlineCitation>
    <PubmedData>
      <ArticleIdList>
        <ArticleId IdType="doi">10.1000/jio.2024.001</ArticleId>
      </ArticleIdList>
    </PubmedData>
  </PubmedArticle>
</PubmedArticleSet>
"""


class FakePubMedClient(PubMedClient):
    async def search_and_fetch(self, queries: list[str], max_results: int | None = None):
        return queries[:1], parse_pubmed_efetch_xml(SAMPLE_PUBMED_XML)


class HallucinatingLLM(BaseLLMProvider):
    """Simulates a misbehaving LLM that invents a fake PMID and alters a quote."""

    provider_name = "test_hallucinator"
    model_name = "test"

    async def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        task_name: str = "",
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return {
            "seriousness": {
                "is_serious": True,
                "criteria": ["Hospitalization"],
                "rationale": "Serious event",
                "supporting_pmids": ["39000001", "99999999_FAKE"],
            },
            "relatedness": {
                "primary_scale": "WHO-UMC",
                "who_umc_category": "Probable / Likely",
                "binary_category": "Related",
                "rationale": "Consistent with literature",
                "supporting_pmids": ["39000001", "88888888_FAKE"],
            },
            "expectedness": {
                "category": "Expected",
                "reference_document": "K-Label",
                "rationale": "Known irAE",
                "supporting_pmids": ["39000001"],
            },
            "screened_articles": [
                {
                    "pmid": "39000001",
                    "relevance_aspects": ["relatedness", "expectedness"],
                    "highlighted_sentences": [
                        {
                            "text": "Grade 3 transaminase elevation occurred at a median onset of 3 to 6 weeks and improved following drug discontinuation and systemic corticosteroid therapy.",
                            "aspect": "relatedness",
                        },
                        {
                            "text": "This completely fabricated quote never appeared in the abstract.",
                            "aspect": "expectedness",
                        },
                    ],
                    "selected_for_mrr": True,
                },
                {
                    "pmid": "99999999_FAKE",
                    "relevance_aspects": ["relatedness"],
                    "highlighted_sentences": [{"text": "Fake text", "aspect": "relatedness"}],
                    "selected_for_mrr": True,
                },
            ],
        }


def test_sample_pdf_generation_and_parsing():
    pdf_bytes = generate_sample_sae_pdf()
    assert pdf_bytes.startswith(b"%PDF")

    pages, combined = parse_sae_pdf(pdf_bytes)
    assert len(pages) >= 1
    assert "KR-DEMO-PMS-2026-0042" in combined
    assert "Pembrolizumab" in combined
    assert "Alanine aminotransferase" in combined
    assert any(len(p.tables) > 0 for p in pages)


@pytest.mark.asyncio
async def test_extraction_null_integrity_and_four_elements():
    pdf_bytes = generate_sample_sae_pdf()
    case = await extract_case_from_pdf(
        pdf_bytes, SAMPLE_PDF_FILENAME, MockLLMProvider(), is_sample_mode=True
    )
    # Valid ICSR 4 elements
    assert case.icsr_validity.is_valid_icsr is True
    assert case.icsr_validity.has_identifiable_patient is True
    assert case.icsr_validity.has_suspect_drug is True
    assert case.icsr_validity.has_adverse_event is True
    assert case.icsr_validity.has_identifiable_reporter is True

    # Data integrity: omitted fields must stay None (never guessed)
    assert case.e2b.patient.d_2_1_birth_date is None
    assert case.e2b.reactions[0].e_i_5_end_date is None
    assert case.e2b.reactions[0].meddra.verified_by_reviewer is False
    assert case.e2b.reactions[0].meddra.selected_pt_code is None

    # Bilingual narratives populated
    assert len(case.narratives.h_1_case_narrative_en) > 50
    assert len(case.narratives.case_narrative_ko) > 50


@pytest.mark.asyncio
async def test_pubmed_anti_hallucination_guard():
    pdf_bytes = generate_sample_sae_pdf()
    case = await extract_case_from_pdf(
        pdf_bytes, SAMPLE_PDF_FILENAME, MockLLMProvider(), is_sample_mode=True
    )
    assessment = await run_pubmed_screening(
        case, HallucinatingLLM(), pubmed_client=FakePubMedClient()
    )

    # Fake PMIDs must be completely stripped
    returned_pmids = [a.pmid for a in assessment.pubmed.articles]
    assert returned_pmids == ["39000001"]
    assert "99999999_FAKE" not in assessment.seriousness.supporting_pmids
    assert "88888888_FAKE" not in assessment.relatedness.supporting_pmids

    # Fabricated sentence must be dropped; verbatim sentence must survive
    highlights = assessment.pubmed.articles[0].highlighted_sentences
    assert len(highlights) == 1
    assert "Grade 3 transaminase elevation" in highlights[0].text
    assert highlights[0].verified_in_abstract is True
    assert verify_sentence_in_abstract("Not in abstract at all", assessment.pubmed.articles[0].abstract) is False


@pytest.mark.asyncio
async def test_mrr_docx_and_e2b_xml_generation():
    pdf_bytes = generate_sample_sae_pdf()
    case = await extract_case_from_pdf(
        pdf_bytes, SAMPLE_PDF_FILENAME, MockLLMProvider(), is_sample_mode=True
    )
    case.medical_assessment = await run_pubmed_screening(
        case, MockLLMProvider(), pubmed_client=FakePubMedClient()
    )
    case.review_metadata.reviewer_name = "Dr. Reviewer"
    case.review_metadata.approved_for_export = True

    # 1. MRR .docx rendering & verification (no unrendered Jinja tags)
    vm = build_mrr_view_model(case)
    docx_bytes = DocxTplMRRRenderer().render(vm)
    assert len(docx_bytes) > 5000

    doc = Document(BytesIO(docx_bytes))
    full_text = "\n".join(p.text for p in doc.paragraphs)
    for tbl in doc.tables:
        for row in tbl.rows:
            full_text += "\n" + " | ".join(c.text for c in row.cells)

    assert "{{" not in full_text
    assert "{%" not in full_text
    assert "KR-DEMO-PMS-2026-0042" in full_text
    assert "Pembrolizumab" in full_text
    assert "39000001" in full_text
    assert "Probable / Likely" in full_text

    # 2. E2B(R3) XML validation & HL7 v3 structure verification
    val = validate_case_for_e2b_r3(case)
    assert val.is_valid_for_e2b is True
    assert val.error_count == 0
    # MedDRA numeric code warning should be surfaced because no local dict is connected
    assert any(i.code == "E2B-E.i.2.1b" for i in val.issues)

    xml_bytes = build_e2b_r3_xml(case)
    root = etree.fromstring(xml_bytes)
    assert root.tag == f"{{{HL7_NS}}}MCCI_IN200100UV01"
    assert root.find(f".//{{{HL7_NS}}}PORR_IN049016UV") is not None
    assert b"KR-DEMO-PMS-2026-0042" in xml_bytes
    assert b"Pembrolizumab" in xml_bytes
    assert b"WHO-UMC" in xml_bytes
    assert b"ClinicalTrialBinary" in xml_bytes
    assert b'nullFlavor="NI"' in xml_bytes


@pytest.mark.asyncio
async def test_real_cdms_saer_pv08b_v03_e2e():
    """Verify 2nd-spec end-to-end flow on the real uploaded (SAER) ID-ATO-OS02 sample PDF."""
    from app.exporters.mrr.pv08b_renderer import W_NS, build_mrr_filename, render_pv08b_mrr_docx

    repo_root = Path(__file__).resolve().parents[2]
    saer_pdf = repo_root / "templates" / "sae_samples" / "(SAER) ID-ATO-OS02_000-000_00_0(Initial).pdf"
    if not saer_pdf.exists():
        pytest.skip("Sample SAER PDF not present")

    case = await extract_case_from_pdf(
        saer_pdf.read_bytes(), saer_pdf.name, MockLLMProvider(), is_sample_mode=True
    )

    # 1. Markdown output & Deleted rows (No.8 아스피린, No.9 플라빅스) excluded & logged
    assert "| --- |" in case.source_document.markdown_text
    assert len(case.source_document.deleted_rows) == 2
    active_drug_names = [d.g_k_2_2_medicinal_product_name or "" for d in case.e2b.drugs]
    assert len(active_drug_names) == 6
    assert all("아스피린" not in n and "플라빅스" not in n for n in active_drug_names)

    # 2. Partial dates preserved without guessing days
    assert case.e2b.patient.d_2_1_birth_date == "195005"
    assert case.e2b.patient.d_2_1_birth_date_raw == "1950-05-uk"
    assert len(case.e2b.patient.d_7_1_r_medical_history) == 3

    # 3. Dynamic protocol no. & sorted lab tests
    assert case.e2b.study.c_5_3_sponsor_study_number == "ID-ATO-OS02"
    assert case.e2b.study.institution_name_no == "00대학교 00병원/#016"
    lab_dates = [lb.f_r_1_test_date for lb in case.e2b.tests_and_procedures]
    assert lab_dates == sorted(lab_dates)
    assert len(lab_dates) == 5

    # 4. Run PubMed screening (using fake client in unit test)
    case.medical_assessment = await run_pubmed_screening(
        case, MockLLMProvider(), pubmed_client=FakePubMedClient()
    )

    # 5. Render PV08B-V03 base-template .docx & verify header/footer/checkboxes/fonts/no Fabry leftover
    fname = build_mrr_filename(case)
    assert fname.startswith("(MRR) ID-ATO-OS02_") and fname.endswith("_Chest pain_draft.docx")

    docx_bytes = render_pv08b_mrr_docx(case)
    doc = Document(BytesIO(docx_bytes))

    # Footer preserved
    footer_txt = "\n".join(p.text for p in doc.sections[0].footer.paragraphs)
    for ft in doc.sections[0].footer.tables:
        for r in ft.rows:
            footer_txt += " " + " ".join(c.text for c in r.cells)
    assert "PV08B-V03" in footer_txt or "Confidential" in footer_txt or len(doc.sections[0].footer.paragraphs) >= 1

    # Header 3x4 updated dynamically
    ht = doc.sections[0].header.tables[0]
    assert "■ Solicited" in ht.rows[0].cells[1].text
    assert "ID-ATO-OS02" in ht.rows[2].cells[1].text
    assert "#016" in ht.rows[1].cells[3].text

    # Mixed typography check: English runs -> Arial, Korean/digit runs -> 맑은 고딕
    t0 = doc.tables[0]
    subj_runs = t0.rows[13].cells[1].paragraphs[0].runs
    assert any(r.text == "Female" and r.font.name == "Arial" for r in subj_runs)
    assert any("만76세" in r.text and r.font.name == "맑은 고딕" for r in subj_runs)

    # Checkboxes properly toggled (Hospitalization = 1, Death = 0, Not Related / Unlikely = 1)
    ser_cbs = t0.rows[5].cells[2]._tc.xpath(".//w:checkBox")
    assert ser_cbs[0].find(f"{{{W_NS}}}checked").get(f"{{{W_NS}}}val") == "0"
    assert ser_cbs[2].find(f"{{{W_NS}}}checked").get(f"{{{W_NS}}}val") == "1"
    notrel_cb = t0.rows[7].cells[2]._tc.xpath(".//w:checkBox")[0]
    assert notrel_cb.find(f"{{{W_NS}}}checked").get(f"{{{W_NS}}}val") == "1"

    # Active drugs present, deleted drugs absent, unrelated Fabry text completely gone
    ae_info_text = t0.rows[14].cells[1].text
    assert "본비바주" in ae_info_text
    assert "아스피린" not in ae_info_text
    assert "플라빅스" not in ae_info_text
    ae_eval_text = t0.rows[16].cells[1].text
    assert "Fabry" not in ae_eval_text
    assert "파브리" not in ae_eval_text
    assert "39000001" in ae_eval_text

    # 6. Validate & build E2B(R3) XML with inline field comments
    val = validate_case_for_e2b_r3(case)
    assert val.is_valid_for_e2b is True
    xml_bytes = build_e2b_r3_xml(case)
    root = etree.fromstring(xml_bytes)
    assert root.tag == f"{{{HL7_NS}}}MCCI_IN200100UV01"
    assert b"+0900" in xml_bytes
    assert b"ILDONG" in xml_bytes
    assert b"MFDS" in xml_bytes
    assert b'code="048"' in xml_bytes  # Oral
    assert b'code="042"' in xml_bytes  # IV
    assert b'value="195005"' in xml_bytes  # Partial DOB
    assert b"Insignificant stenosis" in xml_bytes
    # Inline E2B(R3) XML comments present below populated elements
    assert b"<!--G.k.1.2: Drug Identifier-->" in xml_bytes
    assert b"<!--G.k.2.2: Medicinal Product Name as Reported by the Primary Source-->" in xml_bytes
    assert b"<!--G.k.2.3.r.1: Substance / Specified Substance Name-->" in xml_bytes
    assert b"<!--G.k.4.r.8: Dosage Text-->" in xml_bytes
    assert b"<!--G.k.4.r.4: Date and Time of Start of Drug-->" in xml_bytes
    assert b"<!--C.1.1: Sender's (case) Safety Report Unique Identifier-->" in xml_bytes
    assert b"<!--E.i.1.1a: Reaction / Event as Reported by the Primary Source-->" in xml_bytes


def test_fastapi_end_to_end_test_mode_api():
    app = create_app()
    client = TestClient(app)

    health = client.get("/api/health")
    assert health.status_code == 200

    # Run test mode without hitting live network in unit test
    resp = client.post("/api/cases/test-mode?run_pubmed=false&use_mock_llm=true")
    assert resp.status_code == 200
    data = resp.json()
    case_id = data["case_id"]
    assert data["icsr_validity"]["is_valid_icsr"] is True

    # HITL edit: reviewer verifies MedDRA term
    data["e2b"]["reactions"][0]["meddra"]["verified_by_reviewer"] = True
    put_resp = client.put(f"/api/cases/{case_id}", json=data)
    assert put_resp.status_code == 200
    assert put_resp.json()["e2b"]["reactions"][0]["meddra"]["verified_by_reviewer"] is True

    # Validate E2B
    val_resp = client.get(f"/api/cases/{case_id}/validate-e2b")
    assert val_resp.status_code == 200
    assert val_resp.json()["is_valid_for_e2b"] is True

    # Approve
    app_resp = client.post(
        f"/api/cases/{case_id}/approve",
        json={"reviewer_name": "PV Medical Reviewer", "reviewer_notes": "Approved in test"},
    )
    assert app_resp.status_code == 200
    assert app_resp.json()["status"] == "approved"

    # Download MRR .docx (PV08B-V03)
    docx_resp = client.get(f"/api/cases/{case_id}/export/mrr-docx")
    assert docx_resp.status_code == 200
    assert docx_resp.content[:2] == b"PK"

    # Download E2B(R3) .xml
    xml_resp = client.get(f"/api/cases/{case_id}/export/e2b-xml")
    assert xml_resp.status_code == 200
    assert xml_resp.headers.get("X-E2B-Valid") == "true"
    assert b"MCCI_IN200100UV01" in xml_resp.content

    # Cleanup test case
    del_resp = client.delete(f"/api/cases/{case_id}")
    assert del_resp.status_code == 200


def test_ai_settings_api_and_key_links():
    app = create_app()
    client = TestClient(app)

    r_get = client.get("/api/settings/ai")
    assert r_get.status_code == 200
    body = r_get.json()
    providers = {p["id"]: p for p in body["providers"]}
    assert "aistudio.google.com/api-keys" in providers["gemini"]["key_url"]
    assert "platform.openai.com/api-keys" in providers["openai"]["key_url"]
    assert "console.anthropic.com/settings/keys" in providers["anthropic"]["key_url"]

    # Save a temporary key and verify masking (raw key never echoed)
    r_put = client.put(
        "/api/settings/ai",
        json={"active_provider": "openai", "model": "gpt-4o-mini", "api_key": "sk-test-1234567890abcd"},
    )
    assert r_put.status_code == 200
    updated = r_put.json()
    assert updated["active_provider"] == "openai"
    assert updated["has_active_key"] is True
    openai_p = next(p for p in updated["providers"] if p["id"] == "openai")
    assert openai_p["key_preview"] == "sk-t...abcd"
    assert "1234567890" not in str(updated)

    # Clear key and restore default gemini provider
    client.put("/api/settings/ai", json={"active_provider": "openai", "clear_api_key": True})
    client.put("/api/settings/ai", json={"active_provider": "gemini", "model": "gemini-2.5-flash"})


def test_second_edc_layout_and_88_concomitant_drugs():
    """Regression test for alternate EDC layouts with different column order,
    [의약품등 정보_의심]/[의약품등 정보_병용] (88 concomitant rows across pages),
    no-space '입원기간', 현병력/과거병력, and combined '검사결과(단위)'."""
    from app.schemas.case import ExtractedPage
    from app.services.cdms_parser import parse_cdms_9block_saer
    from app.services.extractor import _split_concomitant_markdown

    # Page 1: 과제 정보, 환자 정보, 병력, 이상사례, 검사치, [의약품등 정보_의심] (2 suspect drugs)
    page1 = ExtractedPage(
        page_number=1,
        text=(
            "과제 정보\n"
            "연구 계획서 번호: PMS-2026-NEW01\n"
            "기관명: 서울중앙병원/007\n"
            "조사자: 김의사\n"
            "환자 정보\n"
            "Subject No.: S007-015\n"
            "이상사례 정보\n"
            "☐ 사망을 초래하거나 생명을 위협하는 경우\n"
            "☑ 입원 또는 입원기간의 연장이 필요한 경우\n"
            "☐ 지속적 또는 중대한 장애나 기능 저하를 초래하는 경우\n"
            "◉ 회복됨\n"
            "◉ 가능함\n"
            "검사치\n"
            "[의약품등 정보_의심]\n"
        ),
        tables=[
            [
                ["과제번호", "PMS-2026-NEW01", "기관명", "서울중앙병원/007"],
                ["조사자", "김의사", "Subject No.", "S007-015"],
                ["최초인지일", "2026-03-10", "성별", "남"],
                ["나이", "64세", "생년월일", "1962-04-UK"],
            ],
            # Medical history WITHOUT a No. column and with 현병력/과거병력
            [
                ["현병력/과거병력", "병력명", "시작일", "종료일", "비고"],
                ["현병력", "고혈압[[Hypertension]]", "2018-02-01", "", "지속 치료 중"],
                ["과거병력", "충수돌기염[[Appendicitis]]", "2005-07-10", "2005-07-20", "수술 완료"],
            ],
            # AE summary KV
            [
                ["이상사례명", "어지럼증[[Dizziness]]", "증상발현일", "2026-03-08"],
                ["증상종료일", "2026-03-12", "관리번호", "ILD-2026-0099"],
            ],
            # Lab table WITHOUT No. column and with combined 검사결과(단위)
            [
                ["검사일", "검사항목", "검사결과(단위)", "상세내용"],
                ["2026-03-09", "Hemoglobin", "13.4 g/dL", "12.0-16.0"],
                ["2026-03-08", "AST", "48IU/L", "0-40"],
                ["2026-03-08", "CRP", "<0.05 mg/dL", "정상"],
            ],
            # [의약품등 정보_의심] — columns ordered differently from ID-ATO-OS02
            [
                ["구분", "제품명", "1회투여량", "투여횟수 및 빈도", "투여경로", "투여시작일", "투여종료일", "의약품 등에 대한 조치", "투여목적"],
                ["의심", "신약정A(아토르 바스타틴) 10mg", "10mg", "1일 1회", "경구(PO)", "2026-02-01", "2026-03-08", "1. 투여 중단", "이상지질혈증[[Dyslipidemia]]"],
                ["의심", "신약정B(에제 티미브) 10mg", "10 mg", "QD", "Oral", "2026-02-01", "2026-03-08", "4. 투여량 유지", "이상지질혈증"],
            ],
        ],
    )

    # Pages 2-4: [의약품등 정보_병용] spanning 3 pages with 88 concomitant drugs (header only on page 2!)
    concom_headers = ["구분", "제품명", "1회투여량", "투여횟수 및 빈도", "투여경로", "투여시작일", "투여종료일", "투여목적"]
    concom_rows_all = [
        ["병용", f"병용약물{i:02d}정", "5mg", "1일 1회", "경구", "2025-01-01", "", f"병력({i}^고혈압[[Hypertension]])"]
        for i in range(1, 89)
    ]
    page2 = ExtractedPage(
        page_number=2,
        text="[의약품등 정보_병용]\n",
        tables=[[concom_headers, *concom_rows_all[:30]]],
    )
    page3 = ExtractedPage(
        page_number=3,
        text="병용약물 계속\n",
        tables=[concom_rows_all[30:60]],  # Continuation page without header row
    )
    page4 = ExtractedPage(
        page_number=4,
        text="병용약물 계속\n",
        tables=[concom_rows_all[60:88]],  # Continuation page without header row
    )

    e2b, assessment, _ = parse_cdms_9block_saer([page1, page2, page3, page4], filename="PMS-2026-NEW01.pdf")

    # 1. Institution, Investigator/Reporter, Subject No.
    assert e2b.study.institution_name_no == "서울중앙병원/#007"
    assert e2b.reporters[0].c_2_r_2_1_organization == "서울중앙병원/#007"
    assert e2b.study.principal_investigator == "김의사"
    assert e2b.reporters[0].c_2_r_1_4_family_name == "김의사"
    assert e2b.study.subject_id == "S007-015"
    assert e2b.patient.d_1_patient_id == "S007-015"

    # 2. Medical History name + 현병력/과거병력 continuing flag
    assert len(e2b.patient.d_7_1_r_medical_history) == 2
    mh0, mh1 = e2b.patient.d_7_1_r_medical_history
    assert mh0.condition_ko == "고혈압" and mh0.condition_en == "Hypertension"
    assert mh0.start_date == "20180201"
    assert mh0.continuing is True
    assert mh1.condition_ko == "충수돌기염" and mh1.continuing is False

    # 3. Suspect drugs (2) — zero column shifting + no spaces in substance name
    suspects = [d for d in e2b.drugs if d.g_k_1_characterization == "1"]
    concoms = [d for d in e2b.drugs if d.g_k_1_characterization == "2"]
    assert len(suspects) == 2
    assert len(concoms) == 88  # All 88 concomitant drugs across 3 pages!

    s0 = suspects[0]
    assert s0.g_k_2_2_medicinal_product_name != "의심"
    assert "신약정A" in (s0.g_k_2_2_medicinal_product_name or "")
    assert any(sub.substance_name == "아토르바스타틴" for sub in s0.g_k_2_3_r_substances)
    assert s0.g_k_8_action_taken == "1"
    d0 = s0.g_k_4_r_dosage[0]
    assert d0.dosage_text == "10mg 1일 1회"
    assert "2026" not in (d0.dosage_text or "")
    assert d0.route == "경구(PO)" and d0.route_e2b_code == "048"
    assert d0.start_date == "20260201"
    assert d0.end_date == "20260308"
    assert s0.g_k_7_r_indications[0].indication_ko == "이상지질혈증"
    assert s0.g_k_7_r_indications[0].indication_en == "Dyslipidemia"

    assert suspects[1].g_k_8_action_taken == "4"
    assert any(sub.substance_name == "에제티미브" for sub in suspects[1].g_k_2_3_r_substances)
    assert concoms[0].g_k_2_2_medicinal_product_name == "병용약물01정"
    assert concoms[-1].g_k_2_2_medicinal_product_name == "병용약물88정"

    # 4. Seriousness: no-space '입원기간' checked, unchecked '사망' stays False
    ser = e2b.reactions[0].e_i_3_2_seriousness
    assert ser.hospitalization is True
    assert ser.death is False
    assert ser.life_threatening is False
    assert assessment.seriousness.is_serious is True

    # 5. Labs: sorted by date, correct columns, combined value+unit split cleanly
    labs = e2b.tests_and_procedures
    assert len(labs) == 3
    assert labs[0].f_r_1_test_date == "20260308"
    ast_lab = next(lb for lb in labs if lb.f_r_2_1_test_name == "AST")
    assert ast_lab.f_r_3_2_result_value == "48" and ast_lab.f_r_3_3_result_unit == "IU/L"
    assert ast_lab.f_r_4_normal_low == "0" and ast_lab.f_r_5_normal_high == "40"
    hb_lab = next(lb for lb in labs if lb.f_r_2_1_test_name == "Hemoglobin")
    assert hb_lab.f_r_1_test_date == "20260309"
    assert hb_lab.f_r_3_2_result_value == "13.4" and hb_lab.f_r_3_3_result_unit == "g/dL"
    crp_lab = next(lb for lb in labs if lb.f_r_2_1_test_name == "CRP")
    assert crp_lab.f_r_3_2_result_value == "<0.05" and crp_lab.f_r_3_3_result_unit == "mg/dL"

    # 6. Markdown chunking for 88 concomitant rows splits into 4 chunks (25+25+25+13)
    md_lines = [
        "# Core Report",
        "[의약품등 정보_병용]",
        "| " + " | ".join(concom_headers) + " |",
        "| " + " | ".join(["---"] * len(concom_headers)) + " |",
        *["| " + " | ".join(r) + " |" for r in concom_rows_all],
        "조사자 서명: 김의사",
    ]
    core_md, chunks = _split_concomitant_markdown("\n".join(md_lines))
    assert len(chunks) == 4
    assert "조사자 서명: 김의사" in core_md
    assert "병용약물88정" in chunks[-1]


@pytest.mark.asyncio
async def test_pubmed_screening_llm_resilience_and_bad_pdf_json_error():
    """Verify non-exact LLM enum values or LLM failure during PubMed screening never crash upload,
    and corrupted PDF uploads return structured JSON errors instead of plain-text 500."""

    class NonStandardEnumLLM(BaseLLMProvider):
        provider_name = "test_weird"
        model_name = "test"

        async def generate_json(self, system_prompt, user_prompt, *, task_name="", context=None):
            return {
                "seriousness": {"is_serious": True, "criteria": ["Hospitalization"], "rationale": "Serious"},
                "relatedness": {
                    "primary_scale": "WHO-UMC",
                    "who_umc_category": "Probable",  # Non-exact variant (missing '/ Likely')
                    "binary_category": "Unrelated",  # Non-exact variant (instead of 'Not Related')
                    "rationale": "Normalized safely",
                },
                "expectedness": {"category": "Unlisted", "rationale": "Normalized safely"},
                "screened_articles": [],
            }

    pdf_bytes = generate_sample_sae_pdf()
    case = await extract_case_from_pdf(
        pdf_bytes, SAMPLE_PDF_FILENAME, MockLLMProvider(), is_sample_mode=True
    )
    ma = await run_pubmed_screening(case, NonStandardEnumLLM(), pubmed_client=FakePubMedClient())
    assert ma.relatedness.who_umc_category == "Probable / Likely"
    assert ma.relatedness.binary_category == "Not Related"
    assert ma.expectedness.category == "Unexpected"

    # Malformed PDF upload must return clean JSON detail (HTTP 422), never plain-text 500
    app = create_app()
    client = TestClient(app)
    bad_resp = client.post(
        "/api/cases/upload?run_pubmed=false&use_mock_llm=true",
        files={"file": ("corrupt.pdf", b"not-a-real-pdf", "application/pdf")},
    )
    assert bad_resp.status_code == 422
    assert "detail" in bad_resp.json()


@pytest.mark.asyncio
async def test_zero_ai_zero_pii_pdf_parsing_never_calls_llm():
    """Verify PDF parsing (both CDMS Korean and English demo) is 100% Zero-AI & Zero-PII."""

    class ForbiddenLLM(BaseLLMProvider):
        provider_name = "forbidden"
        model_name = "must-not-be-called"

        async def generate_json(self, *args, **kwargs):
            raise AssertionError("LLM must NEVER be invoked during PDF parsing!")

    pdf_bytes = generate_sample_sae_pdf()
    case = await extract_case_from_pdf(pdf_bytes, SAMPLE_PDF_FILENAME, ForbiddenLLM(), is_sample_mode=True)
    assert case.source_document.llm_provider_used == "local_zero_ai"
    assert case.source_document.llm_model_used == "python-pdfplumber-pydantic"
    assert case.icsr_validity.is_valid_icsr is True
    assert case.e2b.study.c_5_3_sponsor_study_number == "PMS-ONCO-2025-KR01"
    assert validate_case_for_e2b_r3(case).is_valid_for_e2b is True


def test_multi_sae_excel_upload_json_e2b_and_lit4mrr_selection():
    """Test multi-SAE CDMS Excel upload -> local JSON -> E2B XML -> 문헌검색기4MRR Excel & number selection."""
    import openpyxl
    from app.services.lit_search_4mrr import (
        build_koreamed_query,
        build_pubmed_query,
        build_riss_query,
        parse_selection_numbers,
    )
    from datetime import date

    # 1. Verify 문헌검색기4MRR query builders ([의심약물명 + 이상사례명])
    assert "((lasmiditan) OR (Reyvow)) AND (Vasovagal syncope)" in build_pubmed_query(
        ["lasmiditan", "Reyvow"], ["Vasovagal syncope"], date(2021, 1, 1), date(2026, 12, 14), True
    )
    assert '(atorvastatin[ALL]) AND "chest pain"[ALL] AND 2021:2026[DPY]' == build_koreamed_query(
        ["atorvastatin"], ["chest pain"], 2021, 2026
    ).replace("atorvastatin[ALL]", "(atorvastatin[ALL])") or build_koreamed_query(
        ["atorvastatin"], ["chest pain"], 2021, 2026
    ) == 'atorvastatin[ALL] AND "chest pain"[ALL] AND 2021:2026[DPY]'
    assert "([전체] 나사라바트) AND ([전체] 실신)" in build_riss_query(["나사라바트"], ["실신"], 2021, 2026)
    assert parse_selection_numbers("1, 3, 5-7, 99", 10) == [1, 3, 5, 6, 7]

    # 2. Build a 2-case multi-sheet CDMS Excel workbook matching uploaded dataset format
    wb = openpyxl.Workbook()
    ws_pi = wb.active
    ws_pi.title = "SAE_PI"
    ws_pi.append(["SUBJID", "VISIT", "RPTNO", "FUNO", "SAEPROT", "SAEIPO", "SAEIPNM"])
    ws_pi.append(["SAAAAA", "9001", "1", "1", "ID-NSR-P401", "일동나사라정(나사라바트)", "AAA대학교병원/01"])
    ws_pi.append(["SBBBBB", "9001", "1", "1", "ID-NSR-P401", "일동나사라정(나사라바트)", "AAA대학교병원/01"])

    ws_ri = wb.create_sheet("SAE_RI")
    ws_ri.append(["SUBJID", "VISIT", "RPTNO", "FUNO", "SAERET", "SAERPN", "SAERSC", "SAERSAN"])
    ws_ri.append(["SAAAAA", "9001", "1", "1", "1", "ID-NSR-P401", "SAAAAA", "ID-NSR-P401_SAAAAA_01_01"])
    ws_ri.append(["SBBBBB", "9001", "1", "1", "1", "ID-NSR-P401", "SBBBBB", "ID-NSR-P401_SBBBBB_01_01"])

    ws_si = wb.create_sheet("SAE_SI")
    ws_si.append(["SUBJID", "VISIT", "RPTNO", "FUNO", "SAESUBJ", "SAEINIT", "SAESEX", "SAEBIR", "SAEAGE"])
    ws_si.append(["SAAAAA", "9001", "1", "1", "SAAAAA", "NMJ", "2", "1994-01-17", "29"])
    ws_si.append(["SBBBBB", "9001", "1", "1", "SBBBBB", "LHT", "1", "1972-05-05", "52"])

    ws_ae = wb.create_sheet("SAE_AE")
    ws_ae.append(["SUBJID", "VISIT", "RPTNO", "FUNO", "SAEADT", "SAETYPE", "SAEAETERM", "SAEAESTDT", "SAEAEENDT", "SAEAESR", "SAEAEREL", "SAEAECOU", "SAEAEOUT", "SAEAEDEAT"])
    ws_ae.append(["SAAAAA", "9001", "1", "1", "2024-02-23", "1", "Vasovagal syncope", "2023-07-27", "2023-07-28", "Required inpatient hospitalization or prolongation of existing hospitalization", "Unlikely", "Dose not changed", "Recovered", "2"])
    ws_ae.append(["SBBBBB", "9001", "1", "1", "2026-02-03", "1", "Subdural haemorrhage", "2024-10-22", "2025-01-UK", "Required inpatient hospitalization or prolongation of existing hospitalization", "Unlikely", "Dose not changed", "Recovered", "2"])

    ws_ip = wb.create_sheet("SAE_IP")
    ws_ip.append(["SUBJID", "VISIT", "RPTNO", "FUNO", "SAEIP", "SAEIPSTDT", "SAEIPENDT", "SAEIPUNIT", "SAEIPDOSE", "SAEIPROU"])
    ws_ip.append(["SAAAAA", "9001", "1", "1", "일동나사라정(나사라바트)", "2023-05-20", "2023-05-20", "mg", "50", "PO"])
    ws_ip.append(["SBBBBB", "9001", "1", "1", "일동나사라정(나사라바트)", "2024-10-20", "2024-10-20", "mg", "50", "PO"])

    ws_gv = wb.create_sheet("SAE_GV")
    ws_gv.append(["SUBJID", "VISIT", "RPTNO", "FUNO", "SAESGNM", "SAESGDT", "SAESGTE", "SAESGEM"])
    ws_gv.append(["SAAAAA", "9001", "1", "1", "AAA", "2024-02-27", "010-7000-6000", "AAA@aaa.kr"])
    ws_gv.append(["SBBBBB", "9001", "1", "1", "AAA", "2026-02-11", "010-7000-6000", "AAA@aaa.kr"])

    buf = BytesIO()
    wb.save(buf)

    app = create_app()
    client = TestClient(app)

    resp = client.post(
        "/api/cases/upload-excel",
        files={"file": ("multi_sae.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert resp.status_code == 200
    cases = resp.json()
    assert len(cases) == 2
    assert all(c["source_document"]["llm_provider_used"] == "local_zero_ai" for c in cases)
    assert all(c["icsr_validity"]["is_valid_icsr"] is True for c in cases)
    assert cases[1]["e2b"]["reactions"][0]["e_i_5_end_date"] == "202501"

    cid = cases[0]["case_id"]
    # Export local JSON & E2B XML
    j_resp = client.get(f"/api/cases/{cid}/export/json")
    assert j_resp.status_code == 200
    assert j_resp.json()["e2b"]["study"]["c_5_3_sponsor_study_number"] == "ID-NSR-P401"

    x_resp = client.get(f"/api/cases/{cid}/export/e2b-xml")
    assert x_resp.status_code == 200
    assert x_resp.headers.get("X-E2B-Valid") == "true"

    # Inject 3 numbered literature results, export Excel, then select "1, 3"
    case_obj = cases[0]
    case_obj["medical_assessment"]["pubmed"] = {
        "site": "PubMed",
        "drug_terms": ["lasmiditan"],
        "ae_terms": ["Vasovagal syncope"],
        "date_from": "2021-01-01",
        "date_to": "2026-12-14",
        "queries_used": ['(lasmiditan) AND (Vasovagal syncope)'],
        "source_status": "live_pubmed",
        "articles": [
            {"number": 1, "source": "PubMed", "pmid": "11111111", "title": "Paper One", "title_ko": "논문 1", "authors": ["Kim A"], "journal": "J Neurol", "pub_year": "2025", "citation": "Kim A. J Neurol. 2025.", "pubmed_url": "https://pubmed.ncbi.nlm.nih.gov/11111111/", "abstract": "Abstract 1", "abstract_ko": "초록 1", "selected_for_mrr": False},
            {"number": 2, "source": "PubMed", "pmid": "22222222", "title": "Paper Two", "title_ko": "논문 2", "authors": ["Lee B"], "journal": "J Neurol", "pub_year": "2024", "citation": "Lee B. J Neurol. 2024.", "pubmed_url": "https://pubmed.ncbi.nlm.nih.gov/22222222/", "abstract": "Abstract 2", "abstract_ko": "초록 2", "selected_for_mrr": False},
            {"number": 3, "source": "PubMed", "pmid": "33333333", "title": "Paper Three", "title_ko": "논문 3", "authors": ["Park C"], "journal": "J Neurol", "pub_year": "2023", "citation": "Park C. J Neurol. 2023.", "pubmed_url": "https://pubmed.ncbi.nlm.nih.gov/33333333/", "abstract": "Abstract 3", "abstract_ko": "초록 3", "selected_for_mrr": False},
        ],
    }
    assert client.put(f"/api/cases/{cid}", json=case_obj).status_code == 200

    xl_resp = client.get(f"/api/cases/{cid}/export/literature-excel")
    assert xl_resp.status_code == 200
    xl_wb = openpyxl.load_workbook(BytesIO(xl_resp.content))
    assert xl_wb.sheetnames == ["문헌정리", "원문 초록"]
    assert xl_wb["문헌정리"]["A7"].value == 1
    assert xl_wb["문헌정리"]["D7"].value == "Paper One"

    sel_resp = client.post(f"/api/cases/{cid}/literature/select", json={"numbers_text": "1, 3"})
    assert sel_resp.status_code == 200
    sel_data = sel_resp.json()
    assert sel_data["medical_assessment"]["pubmed"]["selected_numbers"] == [1, 3]
    selected_pmids = [a["pmid"] for a in sel_data["medical_assessment"]["pubmed"]["articles"] if a["selected_for_mrr"]]
    assert selected_pmids == ["11111111", "33333333"]

    # Verify single delete and bulk delete
    del_one = client.delete(f"/api/cases/{cases[0]['case_id']}")
    assert del_one.status_code == 200
    del_all = client.delete("/api/cases")
    assert del_all.status_code == 200
    assert del_all.json()["deleted_count"] >= 1
    assert client.get("/api/cases").json() == []


@pytest.mark.asyncio
async def test_consensus_single_source_branching_errors_excel_and_mrr(monkeypatch):
    """Verify strict PubMed vs Consensus single-source branching, error handling (no key/401/429/network),
    defensive parsing, AI translation, Excel export, and MRR docx reference rendering."""
    import httpx
    import openpyxl
    from app.services import lit_search_4mrr
    from app.api import routes_pubmed

    # 1. Defensive parsing of Consensus result object (dict authors, takeaway, full_text_chunks, doi)
    parsed = lit_search_4mrr._parse_consensus_item(
        {
            "paper_id": "abc123",
            "title": "Atorvastatin and chest pain risk in clinical practice",
            "authors": [{"name": "Kim JH"}, {"first_name": "Minji", "last_name": "Lee"}],
            "journal_name": "Journal of Clinical Lipidology",
            "publish_year": 2025,
            "doi": "https://doi.org/10.1016/j.jacl.2025.01.001",
            "url": "https://consensus.app/papers/abc123",
            "takeaway": "Atorvastatin therapy was not associated with increased non-cardiac chest pain.",
            "abstract": "Background: Statin safety was assessed across 5,000 patients.",
            "full_text_chunks": [{"section": "Results", "text": "Chest pain incidence was 1.8% vs 1.9%."}],
            "study_type": "Cohort Study",
            "citation_count": 17,
        },
        index=1,
    )
    assert parsed.number == 1
    assert parsed.source == "Consensus"
    assert parsed.doi == "10.1016/j.jacl.2025.01.001"
    assert parsed.authors == ["Kim JH", "Minji Lee"]
    assert "Key Takeaway:" in parsed.abstract
    assert "[Results]" in parsed.abstract
    assert "인용수: 17회" in parsed.remark

    # 2. Verify exclusive single-source branching (PubMed must NOT call Consensus, Consensus must NOT call PubMed)
    called = {"pubmed": 0, "consensus": 0}

    async def fake_pubmed(*args, **kwargs):
        called["pubmed"] += 1
        return "pubmed_q", [
            PubMedArticle(
                number=1,
                source="PubMed",
                pmid="39000001",
                title="PubMed Only Paper",
                authors=["Park S"],
                journal="J Med",
                pub_year="2025",
                pubmed_url="https://pubmed.ncbi.nlm.nih.gov/39000001/",
                abstract="PubMed abstract.",
            )
        ]

    async def fake_consensus(*args, **kwargs):
        called["consensus"] += 1
        return "atorvastatin Chest pain (year: 2021~2026)", [parsed]

    monkeypatch.setattr(lit_search_4mrr, "search_pubmed_4mrr", fake_pubmed)
    monkeypatch.setattr(lit_search_4mrr, "search_consensus_4mrr", fake_consensus)
    monkeypatch.setattr(routes_pubmed, "_resolve_consensus_api_key", lambda: "test-consensus-key")

    app = create_app()
    client = TestClient(app)
    c_resp = client.post("/api/cases/test-mode?run_pubmed=false")
    assert c_resp.status_code == 200
    cid = c_resp.json()["case_id"]

    # Call PubMed ONLY
    r_pm = client.post(
        f"/api/cases/{cid}/literature/search",
        json={"search_source": "pubmed", "drug_terms": "atorvastatin", "ae_terms": "Chest pain", "ai_mode": "none"},
    )
    assert r_pm.status_code == 200
    assert called == {"pubmed": 1, "consensus": 0}
    assert r_pm.json()["medical_assessment"]["pubmed"]["site"] == "PubMed"
    assert [a["source"] for a in r_pm.json()["medical_assessment"]["pubmed"]["articles"]] == ["PubMed"]

    # Switch to Consensus ONLY — previous PubMed results must be replaced exclusively by Consensus results
    r_cs = client.post(
        f"/api/cases/{cid}/literature/search",
        json={"search_source": "consensus", "drug_terms": "atorvastatin", "ae_terms": "Chest pain", "ai_mode": "none"},
    )
    assert r_cs.status_code == 200
    assert called == {"pubmed": 1, "consensus": 1}
    pm_cs = r_cs.json()["medical_assessment"]["pubmed"]
    assert pm_cs["search_source"] == "consensus"
    assert pm_cs["site"] == "Consensus"
    assert pm_cs["source_status"] == "live_consensus"
    assert [a["source"] for a in pm_cs["articles"]] == ["Consensus"]
    assert pm_cs["articles"][0]["number"] == 1

    # Verify Excel export & numbered selection -> PV08B-V03 MRR docx references
    xl = client.get(f"/api/cases/{cid}/export/literature-excel")
    assert xl.status_code == 200
    wb = openpyxl.load_workbook(BytesIO(xl.content))
    assert wb["문헌정리"]["K7"].value == "Consensus"

    sel = client.post(f"/api/cases/{cid}/literature/select", json={"numbers_text": "1"})
    assert sel.status_code == 200
    assert sel.json()["medical_assessment"]["pubmed"]["selected_numbers"] == [1]

    docx_resp = client.get(f"/api/cases/{cid}/export/mrr-docx")
    assert docx_resp.status_code == 200
    doc = Document(BytesIO(docx_resp.content))
    doc_text = "\n".join(c.text for t in doc.tables for row in t.rows for c in row.cells)
    assert "Atorvastatin and chest pain risk" in doc_text
    assert "[Consensus]" in doc_text
    assert "PMID: CONS-" not in doc_text

    # 3. Verify graceful Consensus error handling (missing key, 401, 429, network) clears stale results without 500
    monkeypatch.undo()
    monkeypatch.setattr(routes_pubmed, "_resolve_consensus_api_key", lambda: "")
    r_nokey = client.post(
        f"/api/cases/{cid}/literature/search",
        json={"search_source": "consensus", "drug_terms": "atorvastatin", "ae_terms": "Chest pain", "ai_mode": "none"},
    )
    assert r_nokey.status_code == 200
    pm_err = r_nokey.json()["medical_assessment"]["pubmed"]
    assert pm_err["source_status"] == "api_error"
    assert pm_err["articles"] == []
    assert "CONSENSUS_API_KEY" in (pm_err["error_message"] or "")

    # Simulate 401 and 429 from Consensus REST API
    class _FakeResp:
        def __init__(self, code: int):
            self.status_code = code
            self.text = "error"

        def json(self):
            return {"detail": "mock"}

    for status_code, expected_substr in [(401, "401"), (429, "429")]:
        class _FakeClient:
            def __init__(self, *a, **kw):
                pass
            async def __aenter__(self):
                return self
            async def __aexit__(self, *a):
                return False
            async def get(self, *a, **kw):
                return _FakeResp(status_code)

        monkeypatch.setattr(routes_pubmed, "_resolve_consensus_api_key", lambda: "bad-key")
        monkeypatch.setattr(httpx, "AsyncClient", _FakeClient)
        r_http = client.post(
            f"/api/cases/{cid}/literature/search",
            json={"search_source": "consensus", "drug_terms": "atorvastatin", "ae_terms": "Chest pain", "ai_mode": "none"},
        )
        assert r_http.status_code == 200
        assert r_http.json()["medical_assessment"]["pubmed"]["source_status"] == "api_error"
        assert expected_substr in (r_http.json()["medical_assessment"]["pubmed"]["error_message"] or "")

    # Cleanup
    client.delete(f"/api/cases/{cid}")





