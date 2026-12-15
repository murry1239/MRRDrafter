import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.egress_guard import validate_search_terms


def test_valid_terms_pass():
    assert validate_search_terms(["Pioglitazone", "diverticulitis"]) == ["Pioglitazone", "diverticulitis"]


@pytest.mark.parametrize("bad", ["S03-006", "2026-05-21", "a.b@ildong.com", "x" * 81])
def test_identifying_terms_rejected(bad):
    with pytest.raises(ValueError):
        validate_search_terms([bad])


def test_case_id_rejected():
    with pytest.raises(ValueError):
        validate_search_terms(["case_abc123 hepatitis"], case_id="case_abc123")


def test_case_summary_endpoint_removed():
    r = TestClient(app).post("/api/cases/anything/pubmed-screen")
    assert r.status_code == 410
