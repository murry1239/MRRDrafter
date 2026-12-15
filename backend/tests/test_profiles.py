import asyncio

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.schemas.case import ExtractedPage
from app.services.layout_profiles import UnsupportedLayoutError, compute_coverage, detect_profile, load_profiles
from app.schemas.e2b_r3 import E2BR3Data


def test_profiles_loaded():
    ids = {p.id for p in load_profiles()}
    assert {"cdms_9block", "id_las_p401", "general_kv_en"} <= ids


def test_unknown_layout_is_rejected():
    pages = [ExtractedPage(page_number=1, text="전혀 다른 양식의 문서", tables=[[["a", "b"], ["c", "d"]]])]
    with pytest.raises(UnsupportedLayoutError):
        detect_profile(pages)


def test_las_layout_detected_by_markers():
    text = "A. PROTOCOL INFORMATION B. REPORT INFORMATION C. SUBJECT INFORMATION D. SAE INFORMATION"
    assert detect_profile([ExtractedPage(page_number=1, text=text, tables=[])]).id == "id_las_p401"


def test_empty_case_coverage_flags_all_required_missing():
    from app.services.layout_profiles import load_profiles
    rep = compute_coverage(E2BR3Data(), load_profiles()[0])
    assert {"피험자", "이상사례", "의심약물", "발현일"} <= set(rep.missing)


def test_upload_of_unsupported_pdf_is_422_and_not_saved(tmp_path):
    import io
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(100, 750, "Unrelated document with no SAE form structure")
    c.save()
    client = TestClient(app)
    before = len(client.get("/api/cases").json()) if client.get("/api/cases").status_code == 200 else 0
    r = client.post("/api/cases/upload", files={"file": ("x.pdf", buf.getvalue(), "application/pdf")})
    assert r.status_code == 422
    assert "unsupported_layout" in r.text or "지원하지 않는" in r.text
    after = len(client.get("/api/cases").json()) if client.get("/api/cases").status_code == 200 else 0
    assert after == before
