"""Security & external data egress policy tests for MRRDrafter 0.2."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.schemas.case import CaseRecord, SourceDocumentMeta
from app.schemas.e2b_r3 import E2BR3Data, PatientInfo, ReporterInfo, SafetyReportInfo, StudyInfo
from app.services.egress_guard import assert_llm_task_allowed, log_egress, validate_search_terms
from app.services.lit_search_4mrr import run_literature_search_4mrr
from app.storage.repository import CaseRepository


def test_valid_terms_and_composite_drug_dosages_pass():
    # Regular drug/AE terms AND composite drug dosages (10/10, 50/500mg) must NOT false-positive
    terms = [
        "Pioglitazone",
        "diverticulitis",
        "아토미브정10/10밀리그램",
        "Janumet 50/500",
        "Cozaar 50/12.5mg",
    ]
    assert validate_search_terms(terms) == terms


@pytest.mark.parametrize(
    "bad",
    [
        "S03-006",
        "000-000",
        "016_001",
        "2026-05-21",
        "a.b@ildong.com",
        "010-1234-5678",
        "900101-1234567",
        "x" * 81,
    ],
)
def test_identifying_terms_rejected(bad):
    with pytest.raises(ValueError):
        validate_search_terms([bad])


def test_case_id_rejected():
    with pytest.raises(ValueError):
        validate_search_terms(["case_abc123 hepatitis"], case_id="case_abc123")


def test_case_specific_pii_and_protocol_identifiers_rejected():
    case = CaseRecord(
        case_id="MRR-20261215-TEST01",
        source_document=SourceDocumentMeta(filename="test.pdf"),
        e2b=E2BR3Data(
            safety_report=SafetyReportInfo(
                management_no="ILD-2026-9988",
                c_1_1_sender_case_id="ILD-2026-9988",
            ),
            study=StudyInfo(
                c_5_3_sponsor_study_number="ID-ATO-OS02",
                subject_id="SUBJ7788",
                principal_investigator="김연구",
                institution_name_no="서울중앙병원/#016",
            ),
            patient=PatientInfo(
                d_1_patient_id="SUBJ7788",
                d_2_1_birth_date="195005",
            ),
            reporters=[
                ReporterInfo(
                    c_2_r_1_4_family_name="박보고",
                    c_2_r_2_1_organization="서울중앙병원/#016",
                )
            ],
        ),
    )

    for leak in ["ID-ATO-OS02", "SUBJ7788", "ILD-2026-9988", "김연구", "박보고", "서울중앙병원", "195005"]:
        with pytest.raises(ValueError):
            validate_search_terms([f"Atorvastatin {leak}"], case_id=case.case_id, case=case)

    # Non-identifying drug/AE keywords still pass cleanly
    assert validate_search_terms(["Atorvastatin", "Chest pain"], case_id=case.case_id, case=case) == [
        "Atorvastatin",
        "Chest pain",
    ]


def test_llm_engine_task_allowlist_enforced():
    assert_llm_task_allowed("lit_4mrr_translate", "gemini")
    assert_llm_task_allowed("connection_test", "openai")

    for forbidden_task in ("", "extract_case", "screen_literature", "regenerate_narratives", "extract_concom_chunk"):
        with pytest.raises(PermissionError):
            assert_llm_task_allowed(forbidden_task, "gemini")


@pytest.mark.asyncio
async def test_unexposed_html_scraping_sources_blocked():
    case = CaseRecord(
        case_id="MRR-20261215-SCRAPE",
        source_document=SourceDocumentMeta(filename="test.pdf"),
    )
    for blocked_site in ("KoreaMed", "RISS", "국회도서관"):
        with pytest.raises(ValueError, match="비활성화"):
            await run_literature_search_4mrr(
                case,
                search_source="pubmed",
                site=blocked_site,  # type: ignore[arg-type]
                drug_terms="Atorvastatin",
                ae_terms="Chest pain",
            )


def test_case_summary_endpoint_removed():
    r = TestClient(app).post("/api/cases/anything/pubmed-screen")
    assert r.status_code == 410


def test_egress_audit_log_endpoint_returns_metadata():
    log_egress("pubmed/eutils.ncbi.nlm.nih.gov", "pubmed_search", items=2, chars=42, note="unit_test")
    r = TestClient(app).get("/api/settings/egress-log?limit=10")
    assert r.status_code == 200
    body = r.json()
    assert body["policy"] == "zero_ai_zero_pii_except_public_literature_translation"
    assert "lit_4mrr_translate" in body["allowed_llm_tasks"]
    assert any(rec.get("note") == "unit_test" for rec in body["logs"])


def test_shared_excel_upload_reference_counted_deletion(tmp_path):
    repo = CaseRepository(base_dir=tmp_path)
    shared = repo.save_shared_upload("BATCH1", "multi_sae.xlsx", b"PK\x03\x04dummy")
    c1 = CaseRecord(
        case_id="CASE-1",
        source_document=SourceDocumentMeta(filename="multi_sae.xlsx", source_format="excel", stored_upload_file=shared.name),
    )
    c2 = CaseRecord(
        case_id="CASE-2",
        source_document=SourceDocumentMeta(filename="multi_sae.xlsx", source_format="excel", stored_upload_file=shared.name),
    )
    repo.save(c1)
    repo.save(c2)

    # Deleting CASE-1 must keep shared Excel because CASE-2 still references it
    assert repo.delete("CASE-1") is True
    assert shared.exists() is True

    # Deleting CASE-2 removes the last reference -> shared Excel is cleaned up
    assert repo.delete("CASE-2") is True
    assert shared.exists() is False
