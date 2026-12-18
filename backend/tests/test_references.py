import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app
from app.schemas.assessment import PubMedArticle
from app.services import reference_store as rs
from app.storage.repository import CaseRepository
from tests.test_literature_analysis import _case
from app.services.lit_search_4mrr import apply_selected_article_numbers

PDF = b"%PDF-1.4\n%fake"


def _art(**kw):
    return PubMedArticle(number=1, pmid="111", title="Liver injury: a/b?", journal="J", pub_year="2020", abstract="Abstract text.", **kw)


def test_filename_rule_is_safe():
    n = rs.base_name(_art(doi="10.1/abc:d"))
    assert n.startswith("1_10.1-abc-d_".replace(".", "").replace("-", "")) or n.startswith("1_")
    assert "/" not in n and ":" not in n and "?" not in n


def test_manual_pdf_rejects_non_pdf(tmp_path):
    a = _art()
    with pytest.raises(ValueError):
        rs.save_manual_pdf(a, tmp_path, b"<html>")
    rs.save_manual_pdf(a, tmp_path, PDF)
    assert a.fulltext_status == "pdf" and a.fulltext_source == "수동 첨부"
    assert rs.resolve_file(a, tmp_path, "pdf").read_bytes() == PDF


def _mock_client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True)


@pytest.mark.asyncio
async def test_fetch_pmc_then_fallback(tmp_path):
    def handler(req: httpx.Request):
        u = str(req.url)
        if "search" in u:
            return httpx.Response(200, json={"resultList": {"result": [{"pmcid": "PMC1", "isOpenAccess": "Y", "doi": "10.1/x"}]}})
        if "fullTextXML" in u:
            return httpx.Response(200, content=b"<?xml version='1.0'?><article><body><p>" + b"x" * 60 + b"</p></body></article>")
        if "ptpmcrender" in u:
            return httpx.Response(200, content=PDF)
        return httpx.Response(404)
    a = _art()
    async with _mock_client(handler) as c:
        await rs.fetch_fulltext(a, tmp_path, c)
    assert a.fulltext_status == "pdf" and a.fulltext_source == "Europe PMC" and len(a.fulltext_files) == 2

    b = _art()  # 유료: 모든 조회 실패 → 초록만 사용
    async with _mock_client(lambda r: httpx.Response(404)) as c:
        await rs.fetch_fulltext(b, tmp_path / "b", c)
    assert b.fulltext_status == "abstract_only" and "초록만 사용" in b.fulltext_note


@pytest.mark.asyncio
async def test_unpaywall_skipped_without_email(tmp_path, monkeypatch):
    monkeypatch.setattr(rs, "get_settings", lambda: Settings(UNPAYWALL_EMAIL=""))
    a = _art(doi="10.1/x")
    async with _mock_client(lambda r: httpx.Response(404)) as c:
        await rs.fetch_fulltext(a, tmp_path, c)
    assert a.fulltext_status == "abstract_only" and "UNPAYWALL_EMAIL" in a.fulltext_note


def test_excerpt_prioritises_keywords_and_limits_length():
    paras = ["Intro filler " * 10, "Drugsubstanol caused hepatic injury; incidence was 2.5% of patients.",
             "The mechanism is mediated by a metabolite pathway.", "Unrelated methods text " * 30]
    ex = rs.select_excerpt("Abstract here.", paras, ["Drugsubstanol"], ["hepatic injury"])
    assert "2.5%" in ex and "mechanism" in ex and "Intro filler" not in ex and len(ex) <= rs.EXCERPT_MAX
    long = ["Drugsubstanol incidence 5% patients " * 40] * 30
    assert len(rs.select_excerpt("a", long, ["Drugsubstanol"], [])) <= rs.EXCERPT_MAX


def test_case_delete_removes_reference_folder(tmp_path):
    repo = CaseRepository(tmp_path)
    c = _case()
    repo.save(c)
    d = repo.references_dir(c.case_id)
    (d / "1_x.pdf").write_bytes(PDF)
    repo.delete(c.case_id)
    assert not d.exists()
    repo.save(c)
    (repo.references_dir(c.case_id) / "1_x.pdf").write_bytes(PDF)
    repo.delete_all()
    assert not any(p.is_dir() for p in repo.cases_dir.iterdir())


def test_file_endpoint_404_for_unknown_case():
    assert TestClient(app).get("/api/cases/nope/references/1/file").status_code == 404


def test_large_excerpt_for_external_ai_prefers_results_sections():
    xml = (b"<article><body><sec><title>Introduction</title><p>" + b"Background text. " * 10 + b"</p></sec>"
           b"<sec><title>Results</title><p>" + b"Drugsubstanol incidence 3.1% of patients. " * 3 + b"</p></sec></body></article>")
    paras, boost = rs._paragraphs_from_xml(xml)
    assert len(paras) == 2 and boost == {1}
    ex = rs.select_excerpt("abs", paras * 50, ["Drugsubstanol"], [], max_chars=25000, para_cap=3000, boost={1})
    assert 3500 < len(ex) <= 25000 and "3.1%" in ex


def test_fetch_timeout_is_strict_and_client_has_no_hidden_retries():
    t = rs.FETCH_TIMEOUT
    assert (t.connect, t.read, t.write, t.pool) == (5.0, 12.0, 10.0, 5.0)
    client = rs._new_client()
    try:
        assert client.timeout == t and client.follow_redirects is True
    finally:
        import asyncio
        asyncio.run(client.aclose())


@pytest.mark.asyncio
async def test_fetch_fulltexts_parallel_runs_concurrently_with_bound(tmp_path):
    import asyncio
    state = {"active": 0, "peak": 0}

    async def handler(req: httpx.Request):
        state["active"] += 1
        state["peak"] = max(state["peak"], state["active"])
        await asyncio.sleep(0.05)
        state["active"] -= 1
        return httpx.Response(404)

    arts = [PubMedArticle(number=i, pmid=str(100 + i), title=f"T{i}", journal="J", pub_year="2020") for i in range(1, 7)]
    done = []
    async with _mock_client(handler) as c:
        out = await rs.fetch_fulltexts_parallel(arts, tmp_path, max_concurrency=3, client=c, on_done=done.append)
    assert [a.number for a in out] == [1, 2, 3, 4, 5, 6] and len(done) == 6
    assert 1 < state["peak"] <= 3
    assert all(a.fulltext_status == "abstract_only" for a in out)
    assert await rs.fetch_fulltexts_parallel([], tmp_path) == []


@pytest.mark.asyncio
async def test_fetch_fulltexts_parallel_isolates_failures(tmp_path, monkeypatch):
    async def flaky(art, ref_dir, client=None):
        if art.number == 2:
            raise RuntimeError("boom")
        art.fulltext_status = "pdf"
        return art

    monkeypatch.setattr(rs, "fetch_fulltext", flaky)
    arts = [PubMedArticle(number=i, pmid=str(i), title="T", journal="J", pub_year="2020") for i in (1, 2, 3)]
    out = await rs.fetch_fulltexts_parallel(arts, tmp_path)
    assert [a.fulltext_status for a in out] == ["pdf", "abstract_only", "pdf"]


def test_fetch_route_uses_parallel_and_skips_manual_pdf(tmp_path, monkeypatch):
    from app.api import routes_references as rr
    repo = CaseRepository(tmp_path)
    monkeypatch.setattr(rr, "repo", repo)
    c = _case()
    apply_selected_article_numbers(c, "1")
    c.medical_assessment.pubmed.articles.append(PubMedArticle(number=2, pmid="222", title="B", journal="J", pub_year="2021",
                                                              fulltext_status="pdf", fulltext_source="수동 첨부"))
    apply_selected_article_numbers(c, "1,2")
    repo.save(c)
    seen = []

    async def fake(arts, ref_dir, *, max_concurrency=4, **kw):
        seen.append(([a.number for a in arts], max_concurrency))
        for a in arts:
            a.fulltext_status = "abstract_only"
        return arts

    monkeypatch.setattr(rs, "fetch_fulltexts_parallel", fake)
    r = TestClient(app).post(f"/api/cases/{c.case_id}/references/fetch")
    assert r.status_code == 200 and seen == [([1], 4)]
