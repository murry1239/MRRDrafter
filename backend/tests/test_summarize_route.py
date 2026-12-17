import json

from fastapi.testclient import TestClient

from app.api import routes_references as rr
from app.main import app
from app.services.lit_search_4mrr import apply_selected_article_numbers
from app.storage.repository import CaseRepository
from tests.test_literature_analysis import FakeLLM, _case


def _setup(tmp_path, monkeypatch, llm):
    repo = CaseRepository(tmp_path)
    monkeypatch.setattr(rr, "repo", repo)
    monkeypatch.setattr(rr, "get_llm_provider", lambda **kw: llm)
    c = _case()
    apply_selected_article_numbers(c, "1")
    c.medical_assessment.pubmed.articles[0].fulltext_status = "abstract_only"
    repo.save(c)
    return repo, c


def test_summarize_streams_and_persists(tmp_path, monkeypatch):
    llm = FakeLLM()
    repo, c = _setup(tmp_path, monkeypatch, llm)
    r = TestClient(app).post(f"/api/cases/{c.case_id}/literature-survey/summarize")
    assert r.status_code == 200
    evs = [json.loads(x) for x in r.text.splitlines() if x.strip()]
    assert evs[-1]["finished"] and any(e.get("stage") == "analyze" for e in evs)
    saved = repo.get(c.case_id)
    assert "[1] J Hepatol" in saved.medical_assessment.literature_survey_text
    assert saved.medical_assessment.pubmed.articles[0].extraction


def test_summarize_requires_ai_key_and_prereqs(tmp_path, monkeypatch):
    from app.services.llm.mock_provider import MockLLMProvider
    repo, c = _setup(tmp_path, monkeypatch, MockLLMProvider())
    assert TestClient(app).post(f"/api/cases/{c.case_id}/literature-survey/summarize").status_code == 400
    c.medical_assessment.relatedness.rationale = ""
    repo.save(c)
    monkeypatch.setattr(rr, "get_llm_provider", lambda **kw: FakeLLM())
    assert TestClient(app).post(f"/api/cases/{c.case_id}/literature-survey/summarize").status_code == 400


def test_blocked_identifier_returns_error_event_without_calling_llm(tmp_path, monkeypatch):
    llm = FakeLLM()
    repo, c = _setup(tmp_path, monkeypatch, llm)
    c.medical_assessment.relatedness.rationale = "대상자 S03-006"
    repo.save(c)
    r = TestClient(app).post(f"/api/cases/{c.case_id}/literature-survey/summarize")
    evs = [json.loads(x) for x in r.text.splitlines() if x.strip()]
    assert "error" in evs[-1] and not llm.calls


def test_summarize_route_uses_step4_payload_terms(tmp_path, monkeypatch):
    llm = FakeLLM()
    repo, c = _setup(tmp_path, monkeypatch, llm)
    r = TestClient(app).post(
        f"/api/cases/{c.case_id}/literature-survey/summarize",
        json={"drug_terms": ["Atorvastatin", "Ezetimibe"], "ae_terms": ["Chest pain"]},
    )
    assert r.status_code == 200
    evs = [json.loads(x) for x in r.text.splitlines() if x.strip()]
    assert evs[-1]["finished"] and len(llm.calls) == 1
    sent = json.loads(llm.calls[0])
    assert sent["drug_substances"] == ["Atorvastatin", "Ezetimibe"]
    assert sent["adverse_events"] == ["Chest pain"]


def test_summarize_route_falls_back_to_extracted_when_payload_empty(tmp_path, monkeypatch):
    llm = FakeLLM()
    repo, c = _setup(tmp_path, monkeypatch, llm)
    r = TestClient(app).post(
        f"/api/cases/{c.case_id}/literature-survey/summarize",
        json={"drug_terms": [], "ae_terms": []},
    )
    assert r.status_code == 200
    evs = [json.loads(x) for x in r.text.splitlines() if x.strip()]
    assert evs[-1]["finished"] and len(llm.calls) == 1
    sent = json.loads(llm.calls[0])
    assert sent["drug_substances"] == ["Drugsubstanol"]
    assert sent["adverse_events"] == ["Hepatic enzyme increased"]


def test_summarize_route_blocks_pii_in_step4_terms(tmp_path, monkeypatch):
    llm = FakeLLM()
    repo, c = _setup(tmp_path, monkeypatch, llm)
    r = TestClient(app).post(
        f"/api/cases/{c.case_id}/literature-survey/summarize",
        json={"drug_terms": ["S03-006"], "ae_terms": ["Chest pain"]},
    )
    assert r.status_code == 200
    evs = [json.loads(x) for x in r.text.splitlines() if x.strip()]
    assert "error" in evs[-1] and not llm.calls


def test_summarize_route_sends_step4_step5_only_and_blocks_expectedness_pii(tmp_path, monkeypatch):
    llm = FakeLLM()
    repo, c = _setup(tmp_path, monkeypatch, llm)
    c.medical_assessment.expectedness.rationale = "2025-02-01 개정 기준 예측됨"
    repo.save(c)
    r = TestClient(app).post(f"/api/cases/{c.case_id}/literature-survey/summarize")
    evs = [json.loads(x) for x in r.text.splitlines() if x.strip()]
    assert evs[-1]["finished"] and len(llm.calls) == 1
    sent = json.loads(llm.calls[0])
    assert set(sent) <= {"drug_substances", "adverse_events", "causality", "expectedness", "literature"}
    assert sent["expectedness"]["category"] == "Expected"
    assert "2025-02-01" not in llm.calls[0] and "2024-03-05" not in llm.calls[0]
    assert "SAE-ORIGINAL-TEXT-MARKER" not in llm.calls[0] and "홍길동" not in llm.calls[0]

    llm2 = FakeLLM()
    repo2, c2 = _setup(tmp_path / "b", monkeypatch, llm2)
    c2.medical_assessment.expectedness.rationale = "대상자 S03-006 에서 예측됨"
    repo2.save(c2)
    r2 = TestClient(app).post(f"/api/cases/{c2.case_id}/literature-survey/summarize")
    evs2 = [json.loads(x) for x in r2.text.splitlines() if x.strip()]
    assert "error" in evs2[-1] and not llm2.calls


def test_summarize_route_blocks_overlong_terms(tmp_path, monkeypatch):
    llm = FakeLLM()
    _, c = _setup(tmp_path, monkeypatch, llm)
    r = TestClient(app).post(
        f"/api/cases/{c.case_id}/literature-survey/summarize",
        json={"drug_terms": ["X" * 81], "ae_terms": ["Chest pain"]},
    )
    assert r.status_code == 200
    evs = [json.loads(x) for x in r.text.splitlines() if x.strip()]
    assert "error" in evs[-1] and "80자" in evs[-1]["error"] and not llm.calls
