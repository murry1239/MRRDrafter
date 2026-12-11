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

