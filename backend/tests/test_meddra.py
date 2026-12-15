"""Tests for offline local SQLite MedDRA 29.1 (EN + KO) loader, API, and E2B/MRR/Literature integration."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.exporters.e2b_xml.builder import build_e2b_r3_xml
from app.exporters.e2b_xml.validator import validate_case_for_e2b_r3
from app.exporters.mrr.pv08b_renderer import build_mrr_filename, render_pv08b_mrr_docx
from app.main import app
from app.schemas.case import CaseRecord, SourceDocumentMeta
from app.schemas.e2b_r3 import (
    DrugIndication,
    DrugItem,
    DrugSubstance,
    E2BR3Data,
    MedDRACoding,
    MedicalHistoryItem,
    PatientInfo,
    ReactionItem,
    ReporterInfo,
    SafetyReportInfo,
    StudyInfo,
    TestResultItem as LabTestItem,
)
from app.services.lit_search_4mrr import suggest_default_keywords_from_case
from app.services.meddra_service import (
    get_meddra_hierarchy,
    get_meddra_status,
    search_meddra,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
LOADER_PATH = PROJECT_ROOT / "scripts" / "load_meddra.py"


def _load_script_module():
    spec = importlib.util.spec_from_file_location("load_meddra_script", LOADER_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write_meddra_29_1_fixture(base_dir: Path) -> tuple[Path, Path]:
    """Create realistic MedDRA 29.1 EN + KO $-delimited ASCII directories under base_dir."""
    en_ascii = base_dir / "MedDRA_29_1_English_v2" / "MedAscii"
    ko_ascii = base_dir / "MedDRA_29_1_Korean_26.10.30" / "MedAscii"
    en_ascii.mkdir(parents=True, exist_ok=True)
    ko_ascii.mkdir(parents=True, exist_ok=True)

    # meddra_release.asc
    (en_ascii / "meddra_release.asc").write_text("29.1$English$2026-03-01$\n", encoding="utf-8")
    (ko_ascii / "meddra_release.asc").write_text("29.1$Korean$2026-10-30$\n", encoding="utf-8-sig")

    # soc.asc
    (en_ascii / "soc.asc").write_text(
        "\n".join(
            [
                "10018065$General disorders and administration site conditions$Genrl$$$$$",
                "10029205$Nervous system disorders$Nerv$$$$$",
                "10007541$Cardiac disorders$Card$$$$$",
                "10022891$Investigations$Inv$$$$$",
                "10027433$Metabolism and nutrition disorders$Metab$$$$$",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (ko_ascii / "soc.asc").write_text(
        "\n".join(
            [
                "10018065$전신 장애 및 투여 부위 병태$Genrl$$$$$",
                "10029205$신경계 장애$Nerv$$$$$",
                "10007541$심장 장애$Card$$$$$",
                "10022891$각종 검사$Inv$$$$$",
                "10027433$대사 및 영양 장애$Metab$$$$$",
            ]
        )
        + "\n",
        encoding="utf-8-sig",
    )

    # hlgt.asc
    (en_ascii / "hlgt.asc").write_text(
        "\n".join(
            [
                "10018073$General system disorders NEC$$$$$$",
                "10019231$Headaches$$$$$$",
                "10011082$Coronary artery disorders$$$$$$",
                "10007560$Cardiac and vascular investigations (excl enzyme tests)$$$$$$",
                "10018425$Glucose metabolism disorders (incl diabetes mellitus)$$$$$$",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (ko_ascii / "hlgt.asc").write_text(
        "\n".join(
            [
                "10018073$달리 분류되지 않은 전신계 장애$$$$$$",
                "10019231$두통$$$$$$",
                "10011082$관상동맥 장애$$$$$$",
                "10007560$심장 및 혈관 검사(효소 검사 제외)$$$$$$",
                "10018425$포도당 대사 장애(당뇨병 포함)$$$$$$",
            ]
        )
        + "\n",
        encoding="utf-8-sig",
    )

    # hlt.asc
    (en_ascii / "hlt.asc").write_text(
        "\n".join(
            [
                "10033372$Pain and discomfort NEC$$$$$$",
                "10019233$Headaches NEC$$$$$$",
                "10023030$Ischaemic coronary artery disorders$$$$$$",
                "10014362$ECG investigations$$$$$$",
                "10012602$Diabetes mellitus (incl subtypes)$$$$$$",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (ko_ascii / "hlt.asc").write_text(
        "\n".join(
            [
                "10033372$달리 분류되지 않은 통증 및 불편감$$$$$$",
                "10019233$달리 분류되지 않은 두통$$$$$$",
                "10023030$허혈성 관상동맥 장애$$$$$$",
                "10014362$심전도 검사$$$$$$",
                "10012602$당뇨병(아형 포함)$$$$$$",
            ]
        )
        + "\n",
        encoding="utf-8-sig",
    )

    # pt.asc: pt_code$pt_name$null$pt_soc_code$
    (en_ascii / "pt.asc").write_text(
        "\n".join(
            [
                "10008479$Chest pain$$10018065$$$$$$",
                "10019211$Headache$$10029205$$$$$$",
                "10002383$Angina pectoris$$10007541$$$$$$",
                "10014363$Electrocardiogram$$10022891$$$$$$",
                "10067585$Type 2 diabetes mellitus$$10027433$$$$$$",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (ko_ascii / "pt.asc").write_text(
        "\n".join(
            [
                "10008479$흉통$$10018065$$$$$$",
                "10019211$두통$$10029205$$$$$$",
                "10002383$협심증$$10007541$$$$$$",
                "10014363$심전도$$10022891$$$$$$",
                "10067585$2형 당뇨병$$10027433$$$$$$",
            ]
        )
        + "\n",
        encoding="utf-8-sig",
    )

    # llt.asc: llt_code$llt_name$pt_code$...$llt_currency (col 9, 0-based)
    (en_ascii / "llt.asc").write_text(
        "\n".join(
            [
                "10008479$Chest pain$10008479$$$$$$$Y$",
                "10008481$Chest pain aggravated$10008479$$$$$$$Y$",
                "10008489$Chest pain NOS$10008479$$$$$$$N$",
                "10019211$Headache$10019211$$$$$$$Y$",
                "10019238$Headache frontal$10019211$$$$$$$Y$",
                "10002383$Angina pectoris$10002383$$$$$$$Y$",
                "10014363$Electrocardiogram$10014363$$$$$$$Y$",
                "10067585$Type 2 diabetes mellitus$10067585$$$$$$$Y$",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (ko_ascii / "llt.asc").write_text(
        "\n".join(
            [
                "10008479$흉통$10008479$$$$$$$Y$",
                "10008481$흉통 악화$10008479$$$$$$$Y$",
                "10008489$달리 명시되지 않은 흉통$10008479$$$$$$$N$",
                "10019211$두통$10019211$$$$$$$Y$",
                "10019238$전두부 두통$10019211$$$$$$$Y$",
                "10002383$협심증$10002383$$$$$$$Y$",
                "10014363$심전도$10014363$$$$$$$Y$",
                "10067585$2형 당뇨병$10067585$$$$$$$Y$",
            ]
        )
        + "\n",
        encoding="utf-8-sig",
    )

    # mdhier.asc: pt_code$hlt_code$hlgt_code$soc_code$pt_name$hlt_name$hlgt_name$soc_name$soc_abbrev$null$pt_soc_code$primary_soc_fg$
    (en_ascii / "mdhier.asc").write_text(
        "\n".join(
            [
                "10008479$10033372$10018073$10018065$Chest pain$Pain and discomfort NEC$General system disorders NEC$General disorders and administration site conditions$Genrl$$10018065$Y$",
                "10008479$10023030$10011082$10007541$Chest pain$Ischaemic coronary artery disorders$Coronary artery disorders$Cardiac disorders$Card$$10018065$N$",
                "10019211$10019233$10019231$10029205$Headache$Headaches NEC$Headaches$Nervous system disorders$Nerv$$10029205$Y$",
                "10002383$10023030$10011082$10007541$Angina pectoris$Ischaemic coronary artery disorders$Coronary artery disorders$Cardiac disorders$Card$$10007541$Y$",
                "10014363$10014362$10007560$10022891$Electrocardiogram$ECG investigations$Cardiac and vascular investigations (excl enzyme tests)$Investigations$Inv$$10022891$Y$",
                "10067585$10012602$10018425$10027433$Type 2 diabetes mellitus$Diabetes mellitus (incl subtypes)$Glucose metabolism disorders (incl diabetes mellitus)$Metabolism and nutrition disorders$Metab$$10027433$Y$",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (ko_ascii / "mdhier.asc").write_text(
        "\n".join(
            [
                "10008479$10033372$10018073$10018065$흉통$달리 분류되지 않은 통증 및 불편감$달리 분류되지 않은 전신계 장애$전신 장애 및 투여 부위 병태$Genrl$$10018065$Y$",
                "10008479$10023030$10011082$10007541$흉통$허혈성 관상동맥 장애$관상동맥 장애$심장 장애$Card$$10018065$N$",
                "10019211$10019233$10019231$10029205$두통$달리 분류되지 않은 두통$두통$신경계 장애$Nerv$$10029205$Y$",
                "10002383$10023030$10011082$10007541$협심증$허혈성 관상동맥 장애$관상동맥 장애$심장 장애$Card$$10007541$Y$",
                "10014363$10014362$10007560$10022891$심전도$심전도 검사$심장 및 혈관 검사(효소 검사 제외)$각종 검사$Inv$$10022891$Y$",
                "10067585$10012602$10018425$10027433$2형 당뇨병$당뇨병(아형 포함)$포도당 대사 장애(당뇨병 포함)$대사 및 영양 장애$Metab$$10027433$Y$",
            ]
        )
        + "\n",
        encoding="utf-8-sig",
    )

    return en_ascii.parent, ko_ascii.parent


@pytest.fixture()
def loaded_meddra_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    en_dir, ko_dir = _write_meddra_29_1_fixture(tmp_path)
    db_path = tmp_path / "data" / "meddra.db"
    loader = _load_script_module()
    summary = loader.load_meddra_to_sqlite(en_dir=en_dir, ko_dir=ko_dir, db_path=db_path, version="29.1")
    assert summary["version"] == "29.1"
    assert summary["llt_count"] == 8
    assert summary["pt_count"] == 5
    assert summary["soc_count"] == 5
    monkeypatch.setattr(get_settings(), "meddra_db_path", str(db_path))
    return db_path


def test_meddra_loader_idempotent(tmp_path: Path):
    en_dir, ko_dir = _write_meddra_29_1_fixture(tmp_path)
    db_path = tmp_path / "meddra.db"
    loader = _load_script_module()

    first = loader.load_meddra_to_sqlite(en_dir=en_dir, ko_dir=ko_dir, db_path=db_path, version="29.1")
    second = loader.load_meddra_to_sqlite(en_dir=en_dir, ko_dir=ko_dir, db_path=db_path, version="29.1")
    assert first["llt_count"] == second["llt_count"] == 8
    assert first["pt_count"] == second["pt_count"] == 5
    assert first["soc_count"] == second["soc_count"] == 5
    assert first["hierarchy_rows"] == second["hierarchy_rows"] == 6


def test_meddra_graceful_fallback_when_db_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    missing_path = tmp_path / "does_not_exist" / "meddra.db"
    monkeypatch.setattr(get_settings(), "meddra_db_path", str(missing_path))

    st = get_meddra_status()
    assert st["available"] is False
    assert "MedDRA DB 미적재" in st["message"]

    res = search_meddra(q="흉통")
    assert res["available"] is False
    assert res["items"] == []

    client = TestClient(app)
    r_status = client.get("/api/meddra/status")
    assert r_status.status_code == 200
    assert r_status.json()["available"] is False

    r_sys = client.get("/api/cases/system-status")
    assert r_sys.status_code == 200
    assert r_sys.json()["meddra_available"] is False

    r_search = client.get("/api/meddra/search", params={"q": "흉통"})
    assert r_search.status_code == 200
    assert r_search.json()["available"] is False


@pytest.mark.parametrize(
    "query,expected_code,expected_en,expected_ko",
    [
        ("흉통", "10008479", "Chest pain", "흉통"),
        ("Chest pain", "10008479", "Chest pain", "흉통"),
        ("두통", "10019211", "Headache", "두통"),
        ("10019211", "10019211", "Headache", "두통"),
    ],
)
def test_meddra_search_api_four_required_queries(
    loaded_meddra_db: Path,
    query: str,
    expected_code: str,
    expected_en: str,
    expected_ko: str,
):
    client = TestClient(app)

    r_status = client.get("/api/meddra/status")
    assert r_status.status_code == 200
    body_st = r_status.json()
    assert body_st["available"] is True
    assert body_st["active_version"] == "29.1"
    assert body_st["llt_count"] == 8
    assert body_st["pt_count"] == 5
    assert body_st["soc_count"] == 5

    resp = client.get("/api/meddra/search", params={"q": query, "current_only": "true"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["available"] is True
    assert data["version"] == "29.1"
    assert len(data["items"]) >= 1

    top = data["items"][0]
    assert top["llt_code"] == expected_code
    assert top["llt_name_en"] == expected_en
    assert top["llt_name_ko"] == expected_ko
    assert top["pt_code"] == expected_code
    assert top["llt_currency"] == "Y"
    assert top["primary_soc_code"]
    assert top["primary_soc_name_en"]
    assert top["primary_soc_name_ko"]


def test_meddra_current_only_and_hierarchy_api(loaded_meddra_db: Path):
    client = TestClient(app)

    # Current only excludes Non-current LLT 10008489
    r_cur = client.get("/api/meddra/search", params={"q": "Chest pain", "current_only": "true"})
    codes_cur = [item["llt_code"] for item in r_cur.json()["items"]]
    assert "10008479" in codes_cur
    assert "10008489" not in codes_cur

    # current_only=false includes Non-current LLT 10008489
    r_all = client.get("/api/meddra/search", params={"q": "Chest pain", "current_only": "false"})
    codes_all = [item["llt_code"] for item in r_all.json()["items"]]
    assert "10008489" in codes_all

    # Hierarchy endpoint returns Primary + Secondary SOC and sibling LLTs
    r_hier = client.get("/api/meddra/hierarchy/10008479")
    assert r_hier.status_code == 200
    h = r_hier.json()
    assert h["available"] is True
    assert h["pt_code"] == "10008479"
    assert h["pt_name_en"] == "Chest pain"
    assert h["pt_name_ko"] == "흉통"
    assert len(h["llts"]) == 3
    primary_paths = [p for p in h["paths"] if p["primary_soc_fg"] == "Y"]
    secondary_paths = [p for p in h["paths"] if p["primary_soc_fg"] != "Y"]
    assert len(primary_paths) == 1
    assert primary_paths[0]["soc_name_en"] == "General disorders and administration site conditions"
    assert len(secondary_paths) == 1
    assert secondary_paths[0]["soc_name_en"] == "Cardiac disorders"

    # Direct service lookup for non-existent PT returns None gracefully
    assert get_meddra_hierarchy("99999999") is None


def test_meddra_e2b_xml_mrr_and_literature_integration():
    case = CaseRecord(
        case_id="CASE-MEDDRA-TEST-01",
        source_document=SourceDocumentMeta(filename="sample.pdf"),
        e2b=E2BR3Data(
            safety_report=SafetyReportInfo(
                c_1_1_sender_case_id="ID-ATO-OS02_000-000_00_0",
                c_1_3_report_type="2",
                c_1_4_first_received_date="20260810",
                management_no="ID-ATO-OS02_000-000_00_0",
                investigator_awareness_date="2026-08-10",
                sponsor_awareness_date="2026-08-10",
            ),
            study=StudyInfo(
                c_5_3_sponsor_study_number="ID-ATO-OS02",
                subject_id="000-000",
            ),
            reporters=[
                ReporterInfo(
                    id="rep-1",
                    c_2_r_1_4_family_name="Kim",
                    c_2_r_2_1_organization="Test Hospital",
                    c_2_r_3_country_code="KR",
                    c_2_r_4_qualification="1",
                )
            ],
            patient=PatientInfo(
                d_1_patient_id="000-000",
                d_2_2a_age_value=75,
                d_5_sex="1",
                d_7_1_r_medical_history=[
                    MedicalHistoryItem(
                        id="mh-1",
                        condition_verbatim="2형 당뇨병[[Type 2 diabetes mellitus]]",
                        condition_ko="2형 당뇨병",
                        condition_en="Type 2 diabetes mellitus",
                        start_date="201501",
                        continuing=True,
                    )
                ],
            ),
            drugs=[
                DrugItem(
                    id="drug-1",
                    g_k_1_characterization="1",
                    g_k_2_2_medicinal_product_name="아토미브정10/10밀리그램",
                    g_k_2_3_r_substances=[DrugSubstance(substance_name="Atorvastatin")],
                    g_k_7_r_indications=[
                        DrugIndication(indication_verbatim="협심증[[Angina pectoris]]")
                    ],
                )
            ],
            reactions=[
                ReactionItem(
                    id="rx-1",
                    e_i_1_1a_verbatim_term="흉통[[Chest pain]]",
                    term_ko="흉통",
                    term_en="Chest pain",
                    e_i_4_start_date="20260805",
                    meddra=MedDRACoding(),
                )
            ],
            tests_and_procedures=[
                LabTestItem(
                    id="test-1",
                    f_r_1_test_date="20260805",
                    f_r_2_1_test_name="심전도(ECG)",
                    f_r_3_2_result_value="Normal",
                )
            ],
        ),
    )

    # 1. Before coding AE LLT, validator must emit a warning for E.i.2.1b
    val_uncoded = validate_case_for_e2b_r3(case)
    assert any(
        issue.code == "E2B-E.i.2.1b" and issue.severity == "warning"
        for issue in val_uncoded.issues
    )

    # 2. Apply confirmed MedDRA 29.1 coding across AE, Medical History, Indication, Lab Test
    rx = case.e2b.reactions[0]
    rx.meddra.version = "29.1"
    rx.meddra.selected_llt_code = "10008479"
    rx.meddra.selected_llt_name = "Chest pain"
    rx.meddra.selected_llt_name_ko = "흉통"
    rx.meddra.selected_pt_code = "10008479"
    rx.meddra.selected_pt_name = "Chest pain"
    rx.meddra.selected_pt_name_ko = "흉통"
    rx.meddra.soc_code = "10018065"
    rx.meddra.soc_name = "General disorders and administration site conditions"
    rx.meddra.soc_name_ko = "전신 장애 및 투여 부위 병태"
    rx.meddra.coding_source = "local_db"
    rx.meddra.verified_by_reviewer = True

    mh = case.e2b.patient.d_7_1_r_medical_history[0]
    mh.meddra_version = "29.1"
    mh.meddra_llt_code = "10067585"
    mh.meddra_llt_name = "Type 2 diabetes mellitus"
    mh.meddra_pt_code = "10067585"
    mh.meddra_pt_name = "Type 2 diabetes mellitus"

    ind = case.e2b.drugs[0].g_k_7_r_indications[0]
    ind.meddra_version = "29.1"
    ind.meddra_llt_code = "10002383"
    ind.meddra_llt_name = "Angina pectoris"
    ind.meddra_pt_code = "10002383"
    ind.meddra_pt_name = "Angina pectoris"

    t = case.e2b.tests_and_procedures[0]
    t.meddra_version = "29.1"
    t.meddra_llt_code = "10014363"
    t.meddra_llt_name = "Electrocardiogram"
    t.meddra_pt_code = "10014363"
    t.meddra_pt_name = "Electrocardiogram"

    # Validator should now have NO E2B-E.i.2.1b warning
    val_coded = validate_case_for_e2b_r3(case)
    assert not any(issue.code == "E2B-E.i.2.1b" for issue in val_coded.issues)

    # XML must serialize version 29.1 & 8-digit LLT codes for all 4 coded elements
    xml_bytes = build_e2b_r3_xml(case)
    xml_str = xml_bytes.decode("utf-8")
    ET.fromstring(xml_bytes)
    assert 'code="10008479"' in xml_str
    assert 'codeSystemVersion="29.1"' in xml_str
    assert 'code="10067585"' in xml_str
    assert 'code="10002383"' in xml_str
    assert 'code="10014363"' in xml_str

    # MRR filename and docx rendering reflect confirmed PT
    fname = build_mrr_filename(case)
    assert "Chest pain" in fname
    docx_bytes = render_pv08b_mrr_docx(case)
    assert len(docx_bytes) > 5000

    # [문헌검색기4MRR] default keyword suggestion uses confirmed MedDRA PT (EN)
    _, ae_terms = suggest_default_keywords_from_case(case)
    assert "Chest pain" in ae_terms

