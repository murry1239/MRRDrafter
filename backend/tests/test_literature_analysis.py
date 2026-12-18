import io
import json

import pytest

from app.schemas.assessment import PubMedArticle
from app.schemas.case import CaseRecord, SourceDocumentMeta
from app.schemas.e2b_r3 import DrugItem, DrugSubstance, ReactionItem
from app.services import literature_analysis as la
from app.services.lit_search_4mrr import apply_selected_article_numbers


def _case():
    c = CaseRecord(case_id="L1", source_document=SourceDocumentMeta(filename="x.pdf", source_format="pdf"))
    c.e2b.reactions = [ReactionItem(e_i_1_1a_verbatim_term="Hepatic enzyme increased", term_en="Hepatic enzyme increased")]
    c.e2b.drugs = [DrugItem(g_k_1_characterization="1", g_k_2_2_medicinal_product_name="PRODX",
                            g_k_2_3_r_substances=[DrugSubstance(substance_name="Drugsubstanol")])]
    c.e2b.study.subject_id = "S03-006"
    c.e2b.study.institution_name_no = "Seoul Test Hospital"
    c.narratives.case_narrative_ko = "환자 홍길동은 2026-01-02 입원"
    ma = c.medical_assessment
    ma.relatedness.who_umc_category = "Possible"
    ma.relatedness.rationale = "시간적 연관성이 있고 다른 원인이 불분명함."
    ma.expectedness.category = "Expected"
    ma.expectedness.reference_type = "Product Information"
    ma.expectedness.product_info_update_date = "2024-03-05"
    ma.expectedness.rationale = "허가사항에 간효소 상승이 기재되어 있음."
    c.source_document.markdown_text = "SAE-ORIGINAL-TEXT-MARKER subject details"
    ma.pubmed.articles = [PubMedArticle(number=1, pmid="111", title="Liver injury with Drugsubstanol", journal="J Hepatol",
                                        pub_year="2020", doi="10.1/abc", abstract="Incidence was 2.5% in 400 patients.")]
    return c


class FakeLLM:
    provider_name, model_name = "fake", "m"

    def __init__(self, result=None):
        self.calls = []
        self.system_prompts = []
        self.result = result or {"relatedness": "연관 보고", "incidence": {"text": "2.5%", "location": "초록"},
                                 "mechanism": "", "causality_link": "시간적 연관성을 지지", "stance": "support"}

    async def generate_json(self, system, user, *, task_name="", context=None):
        from app.services.egress_guard import assert_llm_task_allowed
        assert_llm_task_allowed(task_name, "fake")
        self.system_prompts.append(system)
        self.calls.append(user)
        return self.result


def test_readiness_requires_rationale_and_selection():
    c = _case()
    assert any("선택된 문헌" in m for m in la.readiness(c))
    apply_selected_article_numbers(c, "1")
    assert la.readiness(c) == []
    c.medical_assessment.relatedness.rationale = " "
    assert any("근거" in m for m in la.readiness(c))


def test_payload_contains_only_whitelisted_fields_and_no_pii(tmp_path):
    c = _case()
    apply_selected_article_numbers(c, "1")
    payload, basis, _ = la.build_payload(c, c.medical_assessment.pubmed.articles[0], tmp_path)
    assert set(payload) == la.ALLOWED_TOP_FIELDS
    assert set(payload["literature"]) <= la.ALLOWED_LITERATURE_FIELDS and set(payload["causality"]) == la.ALLOWED_CAUSALITY_FIELDS
    dumped = json.dumps(payload, ensure_ascii=False)
    for leaked in ("홍길동", "2026-01-02", "PRODX", "S03-006", "Seoul Test Hospital", "L1"):
        assert leaked not in dumped
    assert "Drugsubstanol" in dumped and "Possible" in dumped and "2.5%" in dumped and basis == "초록"


def test_rationale_dates_masked_and_identifiers_blocked(tmp_path):
    c = _case()
    apply_selected_article_numbers(c, "1")
    art = c.medical_assessment.pubmed.articles[0]
    c.medical_assessment.relatedness.rationale = "2026-05-21 투여 후 발생"
    payload, _, notes = la.build_payload(c, art, tmp_path)
    assert "2026-05-21" not in payload["causality"]["rationale"] and notes
    c.medical_assessment.relatedness.rationale = "대상자 S03-006 에서 발생"
    with pytest.raises(la.PayloadPolicyError):
        la.build_payload(c, art, tmp_path)
    c.medical_assessment.relatedness.rationale = "Seoul Test Hospital 입원"
    with pytest.raises(la.PayloadPolicyError):
        la.build_payload(c, art, tmp_path)


def test_payload_expectedness_is_step5_only_and_masks_dates(tmp_path):
    c = _case()
    apply_selected_article_numbers(c, "1")
    art = c.medical_assessment.pubmed.articles[0]
    c.medical_assessment.expectedness.rationale = "2025-01-31 개정 허가사항 기준 예측됨"
    payload, _, notes = la.build_payload(c, art, tmp_path)
    assert set(payload["expectedness"]) == la.ALLOWED_EXPECTEDNESS_FIELDS
    assert payload["expectedness"]["category"] == "Expected"
    assert payload["expectedness"]["reference_type"] == "Product Information"
    assert "2025-01-31" not in payload["expectedness"]["rationale"] and "[날짜 제외]" in payload["expectedness"]["rationale"]
    assert any("예측성" in n for n in notes)
    dumped = json.dumps(payload, ensure_ascii=False)
    for leaked in ("2024-03-05", "SAE-ORIGINAL-TEXT-MARKER", "홍길동", "S03-006", "Seoul Test Hospital"):
        assert leaked not in dumped
    assert set(payload) == la.ALLOWED_TOP_FIELDS


def test_payload_omits_expectedness_when_unassessed(tmp_path):
    c = _case()
    c.medical_assessment.expectedness.category = None
    apply_selected_article_numbers(c, "1")
    payload, _, _ = la.build_payload(c, c.medical_assessment.pubmed.articles[0], tmp_path)
    assert "expectedness" not in payload


def test_expectedness_rationale_blocks_identifiers(tmp_path):
    c = _case()
    apply_selected_article_numbers(c, "1")
    art = c.medical_assessment.pubmed.articles[0]
    for bad in ("대상자 S03-006 사례", "Seoul Test Hospital 기준", "연락처 test@example.com"):
        c.medical_assessment.expectedness.rationale = bad
        with pytest.raises(la.PayloadPolicyError):
            la.build_payload(c, art, tmp_path)


def test_whitelist_rejects_bad_expectedness_keys():
    with pytest.raises(la.PayloadPolicyError):
        la.assert_payload_whitelisted({"expectedness": {"category": "Expected", "product_info_update_date": "2024-01-01"}})
    assert "expectedness" in la.ALLOWED_TOP_FIELDS


def test_system_prompt_describes_step4_step5_inputs():
    assert "Step 4" in la.SYSTEM_PROMPT and "Step 5" in la.SYSTEM_PROMPT and "expectedness" in la.SYSTEM_PROMPT


def test_unlisted_field_is_rejected():
    with pytest.raises(la.PayloadPolicyError):
        la.assert_payload_whitelisted({"drug_substances": [], "adverse_events": [], "causality": {}, "literature": {}, "narrative": "x"})


def test_normalize_and_verify():
    ext = la.normalize_result({"relatedness": "a", "incidence": {"text": "", "location": "미기재"}, "mechanism": "", "causality_link": "b", "stance": "conflict"})
    assert ext["발생률/빈도"] == la.NO_INCIDENCE and ext["병태생리/기전"] == la.NO_MECHANISM and ext["인과관계 평가 근거 연결"].startswith("[상충]")
    assert la.verify_extraction("rate 2.5%", {"발생률/빈도": "2.5% (초록)"}) == []
    assert la.verify_extraction("rate 2.5%", {"발생률/빈도": "7.9% (초록)"})


@pytest.mark.asyncio
async def test_stream_summary_end_to_end_with_fake_llm(tmp_path):
    c = _case()
    apply_selected_article_numbers(c, "1")
    art = c.medical_assessment.pubmed.articles[0]
    art.fulltext_status = "abstract_only"  # 다운로드 불가(유료) 폴백 상태
    llm = FakeLLM()
    events = [e async for e in la.stream_summary(c, tmp_path, llm)]
    assert events[-1]["finished"] and len(llm.calls) == 1
    body = c.medical_assessment.literature_survey_text
    assert "[1] J Hepatol, 2020" in body and "해당 문헌에 기전 미기재" in body and "2.5% (초록)" in body
    for leaked in ("홍길동", "S03-006", "PRODX"):
        assert leaked not in llm.calls[0]


def test_docx_uses_survey_text_and_references_with_ids():
    from docx import Document
    from app.exporters.mrr.pv08b_renderer import render_pv08b_mrr_docx
    c = _case()
    c.medical_assessment.pubmed.articles.append(PubMedArticle(number=2, pmid="222", title="Unselected paper", journal="X", pub_year="2019"))
    apply_selected_article_numbers(c, "1")
    c.medical_assessment.literature_survey_text = "SURVEYBODY 발생률 2.5% [1]"
    try:
        data = render_pv08b_mrr_docx(c)
    except Exception as exc:
        pytest.skip(f"template unavailable: {exc}")
    doc = Document(io.BytesIO(data))
    text = "\n".join(p.text for t in doc.tables for r in t.rows for cl in r.cells for p in cl.paragraphs)
    assert "SURVEYBODY" in text and "PMID: 111" in text and "doi.org/10.1/abc" in text and "Unselected paper" not in text


def test_selection_change_clears_stale_survey():
    c = _case()
    apply_selected_article_numbers(c, "1")
    c.medical_assessment.literature_survey_text = "초안"
    apply_selected_article_numbers(c, "1")
    assert c.medical_assessment.literature_survey_text == "초안"
    apply_selected_article_numbers(c, "")
    assert c.medical_assessment.literature_survey_text == ""


def test_payload_prioritizes_step4_search_terms_over_extracted(tmp_path):
    c = _case()
    apply_selected_article_numbers(c, "1")
    art = c.medical_assessment.pubmed.articles[0]
    c.medical_assessment.pubmed.drug_terms = ["StoredStep4Drug"]
    c.medical_assessment.pubmed.ae_terms = ["StoredStep4AE"]

    # 1) 명시적 요청의 4단계 검색어가 저장된 검색어 및 추출값보다 최우선
    payload, _, _ = la.build_payload(
        c, art, tmp_path, drug_terms=["Atorvastatin", "Ezetimibe"], ae_terms=["Chest pain"]
    )
    assert payload["drug_substances"] == ["Atorvastatin", "Ezetimibe"]
    assert payload["adverse_events"] == ["Chest pain"]
    assert "Drugsubstanol" not in payload["drug_substances"]
    assert "Hepatic enzyme increased" not in payload["adverse_events"]

    # 2) 요청 검색어가 비어 있으면 저장된 4단계 검색어(pubmed.drug_terms / ae_terms) 사용
    payload_stored, _, _ = la.build_payload(c, art, tmp_path, drug_terms=[], ae_terms=[])
    assert payload_stored["drug_substances"] == ["StoredStep4Drug"]
    assert payload_stored["adverse_events"] == ["StoredStep4AE"]


def test_payload_falls_back_to_extracted_terms_when_step4_empty(tmp_path):
    c = _case()
    apply_selected_article_numbers(c, "1")
    art = c.medical_assessment.pubmed.articles[0]

    # 4단계 미검색 시 기존 추출값으로 fallback
    payload, _, _ = la.build_payload(c, art, tmp_path, drug_terms=[], ae_terms=[])
    assert payload["drug_substances"] == ["Drugsubstanol"]
    assert payload["adverse_events"] == ["Hepatic enzyme increased"]

    # 부분 fallback: 약물명만 4단계 검색어 제공, 이상사례명은 비어 있으면 이상사례명만 추출값 fallback
    partial, _, _ = la.build_payload(c, art, tmp_path, drug_terms=["Nintedanib"], ae_terms=[])
    assert partial["drug_substances"] == ["Nintedanib"]
    assert partial["adverse_events"] == ["Hepatic enzyme increased"]


def test_step4_terms_keep_zero_pii_and_date_masking(tmp_path):
    c = _case()
    apply_selected_article_numbers(c, "1")
    art = c.medical_assessment.pubmed.articles[0]

    # 4단계 검색어에 식별값 혼입 시 차단
    with pytest.raises(la.PayloadPolicyError):
        la.build_payload(c, art, tmp_path, drug_terms=["S03-006"], ae_terms=["Chest pain"])
    with pytest.raises(la.PayloadPolicyError):
        la.build_payload(c, art, tmp_path, drug_terms=["Atorvastatin"], ae_terms=["Seoul Test Hospital"])

    # 인과성 사유 날짜 자동 제외 규칙 유지
    c.medical_assessment.relatedness.rationale = "2026-05-21 투여 후 발생"
    payload, _, notes = la.build_payload(
        c, art, tmp_path, drug_terms=["Atorvastatin"], ae_terms=["Chest pain"]
    )
    assert payload["drug_substances"] == ["Atorvastatin"]
    assert payload["adverse_events"] == ["Chest pain"]
    assert "2026-05-21" not in payload["causality"]["rationale"] and notes


def test_step4_terms_enforce_80_char_limit(tmp_path):
    c = _case()
    apply_selected_article_numbers(c, "1")
    art = c.medical_assessment.pubmed.articles[0]

    # 정확히 80자 키워드는 허용
    ok_term = "A" * 80
    payload, _, _ = la.build_payload(c, art, tmp_path, drug_terms=[ok_term], ae_terms=[ok_term])
    assert payload["drug_substances"] == [ok_term]
    assert payload["adverse_events"] == [ok_term]

    # 80자 초과 의심약물명·이상사례명은 외부 AI 전송 차단
    too_long = "B" * 81
    with pytest.raises(la.PayloadPolicyError, match="80자"):
        la.build_payload(c, art, tmp_path, drug_terms=[too_long], ae_terms=["Chest pain"])
    with pytest.raises(la.PayloadPolicyError, match="80자"):
        la.build_payload(c, art, tmp_path, drug_terms=["Atorvastatin"], ae_terms=[too_long])


@pytest.mark.asyncio
async def test_stream_summary_sends_step4_terms_and_anchored_prompt(tmp_path):
    c = _case()
    apply_selected_article_numbers(c, "1")
    art = c.medical_assessment.pubmed.articles[0]
    art.fulltext_status = "abstract_only"
    llm = FakeLLM()

    events = [
        e
        async for e in la.stream_summary(
            c, tmp_path, llm, drug_terms=["Atorvastatin"], ae_terms=["Chest pain"]
        )
    ]
    assert events[-1]["finished"] and len(llm.calls) == 1
    sent = json.loads(llm.calls[0])
    assert sent["drug_substances"] == ["Atorvastatin"]
    assert sent["adverse_events"] == ["Chest pain"]
    assert "drug_substances" in llm.system_prompts[0] and "adverse_events" in llm.system_prompts[0]


# ---------------------------------------------------------------------------
# 속도 최적화: 빠른 모드 · 초록 단일 배치 · 전문 병렬 · 타임아웃/재시도/데드라인
# ---------------------------------------------------------------------------
import asyncio  # noqa: E402

from app.services import reference_store  # noqa: E402
from app.services.llm.base import LLMProviderError  # noqa: E402


def _multi_case(n, *, status="abstract_only"):
    c = _case()
    c.medical_assessment.pubmed.articles = [
        PubMedArticle(number=i, pmid=str(100 + i), title=f"Paper {i} on Drugsubstanol", journal=f"J{i}", pub_year="2020",
                      abstract=f"Incidence was {i}.5% in {i}00 patients.", fulltext_status=status)
        for i in range(1, n + 1)
    ]
    apply_selected_article_numbers(c, ",".join(str(i) for i in range(1, n + 1)))
    return c


class BatchLLM(FakeLLM):
    """배치 payload("literatures")면 items를, 단건이면 단일 객체를 반환."""

    async def generate_json(self, system, user, *, task_name="", context=None):
        await super().generate_json(system, user, task_name=task_name, context=context)
        sent = json.loads(user)
        if "literatures" in sent:
            return {"items": [{"number": x["number"], "relatedness": "연관", "incidence": {"text": f"{x['number']}.5%", "location": "초록"},
                               "mechanism": "", "causality_link": "지지", "stance": "support"} for x in sent["literatures"]]}
        return self.result


@pytest.mark.asyncio
async def test_default_fast_mode_never_downloads(tmp_path, monkeypatch):
    c = _multi_case(1, status=None)

    async def boom(*a, **k):
        raise AssertionError("fetch must not be called in fast mode")

    monkeypatch.setattr(reference_store, "fetch_fulltext", boom)
    monkeypatch.setattr(reference_store, "fetch_fulltexts_parallel", boom)
    llm = FakeLLM()
    events = [e async for e in la.stream_summary(c, tmp_path, llm)]
    fetch = [e for e in events if e.get("stage") == "fetch"]
    assert fetch == [{"stage": "fetch", "number": 1, "status": "abstract_only", "skipped": True}]
    assert c.medical_assessment.pubmed.articles[0].fulltext_status is None
    assert events[-1]["finished"] and len(llm.calls) == 1
    assert events[-1]["timing"]["mode"] == "fast"
    phases = [e["phase"] for e in events if e.get("stage") == "phase"]
    assert phases == ["prepare", "analyze", "compose"]


@pytest.mark.asyncio
async def test_fetch_missing_fulltext_fetches_only_unfetched_in_parallel(tmp_path, monkeypatch):
    c = _multi_case(3, status=None)
    a1, a2, a3 = c.medical_assessment.pubmed.articles
    a2.fulltext_status = "abstract_only"  # 이미 시도됨 → 재다운로드 금지
    a3.fulltext_status = "pdf"
    a3.fulltext_files = ["missing.pdf"]  # 파일 없음 → 초록 처리
    seen: list = []

    async def fake_parallel(arts, ref_dir, *, max_concurrency=4, client=None, on_done=None):
        seen.append((list(arts), max_concurrency))
        for a in arts:
            a.fulltext_status = "abstract_only"
            if on_done:
                on_done(a)
        return arts

    async def boom(*a, **k):
        raise AssertionError("sequential fetch_fulltext must not be used")

    monkeypatch.setattr(reference_store, "fetch_fulltexts_parallel", fake_parallel)
    monkeypatch.setattr(reference_store, "fetch_fulltext", boom)
    llm = BatchLLM()
    events = [e async for e in la.stream_summary(c, tmp_path, llm, fetch_missing_fulltext=True)]
    assert len(seen) == 1 and [a.number for a in seen[0][0]] == [1] and seen[0][1] == la.FETCH_CONCURRENCY == 4
    fetch = {e["number"]: e for e in events if e.get("stage") == "fetch"}
    assert not fetch[1].get("skipped") and fetch[2]["skipped"] and fetch[3]["skipped"]
    assert events[-1]["finished"] and events[-1]["timing"]["mode"] == "fetch"


@pytest.mark.asyncio
async def test_abstract_articles_use_one_batch_call_with_zero_pii(tmp_path):
    c = _multi_case(4)
    c.medical_assessment.relatedness.rationale = "2026-05-21 투여 후 발생"
    llm = BatchLLM()
    events = [e async for e in la.stream_summary(c, tmp_path, llm, drug_terms=["Atorvastatin"], ae_terms=["Chest pain"])]
    assert len(llm.calls) == 1 and "literatures" in json.loads(llm.calls[0])
    assert "literature" not in json.loads(llm.calls[0])
    sent = json.loads(llm.calls[0])
    assert set(sent) <= la.ALLOWED_BATCH_TOP_FIELDS
    assert [x["number"] for x in sent["literatures"]] == [1, 2, 3, 4]
    assert all(set(x) <= la.ALLOWED_LITERATURE_FIELDS for x in sent["literatures"])
    assert sent["drug_substances"] == ["Atorvastatin"] and "2026-05-21" not in llm.calls[0]
    for leaked in ("홍길동", "S03-006", "PRODX", "Seoul Test Hospital"):
        assert leaked not in llm.calls[0]
    assert "items" in llm.system_prompts[0] and "ONE response" in llm.system_prompts[0]
    arts = c.medical_assessment.pubmed.articles
    assert all(a.extraction and a.extraction_basis == "초록" for a in arts)
    analyze = [e for e in events if e.get("stage") == "analyze"]
    assert sorted(e["number"] for e in analyze) == [1, 2, 3, 4] and all(e["basis"] == "초록" and "elapsed_sec" in e for e in analyze)
    assert events[-1]["timing"]["total_sec"] >= 0 and events[-1]["finished"]
    # 번호 검증: 문헌 텍스트에 없는 숫자는 문헌별 경고
    assert not any("확인 필요" in w for w in arts[0].extraction_warnings)


@pytest.mark.asyncio
async def test_batch_number_verification_per_article_and_missing_item(tmp_path):
    c = _multi_case(3)

    class L(FakeLLM):
        async def generate_json(self, system, user, *, task_name="", context=None):
            await super().generate_json(system, user, task_name=task_name, context=context)
            return {"items": [
                {"number": 1, "relatedness": "r", "incidence": {"text": "99.9%", "location": "초록"}, "stance": "support"},
                {"number": 2, "relatedness": "r", "incidence": {"text": "2.5%", "location": "초록"}, "stance": "support"},
            ]}

    llm = L()
    events = [e async for e in la.stream_summary(c, tmp_path, llm)]
    arts = c.medical_assessment.pubmed.articles
    assert len(llm.calls) == 1
    assert any("99" in w for w in arts[0].extraction_warnings)  # 1번만 문헌에 없는 숫자
    assert not any("확인 필요" in w for w in arts[1].extraction_warnings)
    err = [e for e in events if e.get("stage") == "analyze" and e.get("error")]
    assert [e["number"] for e in err] == [3] and events[-1]["finished"]
    assert any("#3" in w for w in events[-1]["warnings"])


@pytest.mark.asyncio
async def test_batch_blocks_overlong_terms_and_pii_before_any_call(tmp_path):
    c = _multi_case(3)
    llm = BatchLLM()
    with pytest.raises(la.PayloadPolicyError, match="80자"):
        _ = [e async for e in la.stream_summary(c, tmp_path, llm, drug_terms=["X" * 81])]
    with pytest.raises(la.PayloadPolicyError):
        _ = [e async for e in la.stream_summary(c, tmp_path, llm, ae_terms=["S03-006"])]
    assert not llm.calls
    with pytest.raises(la.PayloadPolicyError):
        la.assert_payload_whitelisted({"drug_substances": [], "literatures": [{"number": 1, "subject_id": "x"}]})
    with pytest.raises(la.PayloadPolicyError):
        la.assert_payload_whitelisted({"literatures": [], "narrative": "x"})


def _write_xml(tmp_path, art):
    name = f"{art.number}_x.xml"
    body = "<?xml version='1.0'?><article><body><sec><title>Results</title><p>" + (
        f"Drugsubstanol incidence of hepatic events was {art.number}.5% in the treated cohort of patients. " * 2) + "</p></sec></body></article>"
    (tmp_path / name).write_text(body, encoding="utf-8")
    art.fulltext_status, art.fulltext_files = "xml", [name]


@pytest.mark.asyncio
async def test_fulltext_articles_run_in_parallel_bounded_and_compose_in_order(tmp_path):
    c = _multi_case(5)
    for a in c.medical_assessment.pubmed.articles:
        _write_xml(tmp_path, a)
    state = {"active": 0, "peak": 0}

    class Slow(FakeLLM):
        async def generate_json(self, system, user, *, task_name="", context=None):
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
            try:
                await asyncio.sleep(0.05 * (6 - json.loads(user)["literature"]["number"]))  # 번호 큰 문헌이 먼저 끝남
                return await super().generate_json(system, user, task_name=task_name, context=context)
            finally:
                state["active"] -= 1

    llm = Slow()
    events = [e async for e in la.stream_summary(c, tmp_path, llm)]
    assert la.FULLTEXT_CONCURRENCY == 3 and state["peak"] == 3 and len(llm.calls) == 5
    order = [e["number"] for e in events if e.get("stage") == "analyze"]
    assert sorted(order) == [1, 2, 3, 4, 5] and order != [1, 2, 3, 4, 5]  # 완료 순으로 스트리밍
    assert all(e["basis"] == "전문 발췌" for e in events if e.get("stage") == "analyze")
    body = events[-1]["text"]
    assert [body.index(f"[{n}] J{n}") for n in range(1, 6)] == sorted(body.index(f"[{n}] J{n}") for n in range(1, 6))


class _Err(Exception):
    def __init__(self, msg, status_code=None):
        super().__init__(msg)
        self.status_code = status_code


class Flaky(FakeLLM):
    def __init__(self, errors):
        super().__init__()
        self.errors = list(errors)

    async def generate_json(self, system, user, *, task_name="", context=None):
        out = await super().generate_json(system, user, task_name=task_name, context=context)
        if self.errors:
            raise self.errors.pop(0)
        return out


@pytest.mark.asyncio
async def test_transient_error_retried_once_only(tmp_path):
    c = _multi_case(1)
    llm = Flaky([asyncio.TimeoutError()])
    events = [e async for e in la.stream_summary(c, tmp_path, llm)]
    assert len(llm.calls) == 2 and events[-1]["finished"] and not any(e.get("error") for e in events)
    assert events[-1]["timing"] and la.LLM_MAX_RETRIES == 1

    c2 = _multi_case(1)
    llm2 = Flaky([_Err("서버 오류", 503), _Err("서버 오류", 503), _Err("서버 오류", 503)])
    events2 = [e async for e in la.stream_summary(c2, tmp_path, llm2)]
    assert len(llm2.calls) == 2 and any(e.get("error") for e in events2) and events2[-1]["finished"]


@pytest.mark.asyncio
@pytest.mark.parametrize("exc", [_Err("quota", 429), _Err("nf", 404), _Err("bad", 400), _Err("auth", 401), _Err("deny", 403),
                                 LLMProviderError("x", status_code=429), la.PayloadPolicyError("차단")])
async def test_non_retryable_errors_are_not_retried(tmp_path, exc):
    c = _multi_case(1)
    llm = Flaky([exc, exc])
    if isinstance(exc, la.PayloadPolicyError):
        with pytest.raises(la.PayloadPolicyError):
            _ = [e async for e in la.stream_summary(c, tmp_path, llm)]
    else:
        events = [e async for e in la.stream_summary(c, tmp_path, llm)]
        assert any(e.get("error") for e in events) and events[-1]["finished"]
    assert len(llm.calls) == 1


@pytest.mark.asyncio
async def test_per_call_timeout_retries_once_then_reports(tmp_path, monkeypatch):
    monkeypatch.setattr(la, "LLM_CALL_TIMEOUT_SEC", 0.05)
    c = _multi_case(1)

    class Hang(FakeLLM):
        async def generate_json(self, system, user, *, task_name="", context=None):
            self.calls.append(user)
            await asyncio.sleep(5)

    llm = Hang()
    events = [e async for e in la.stream_summary(c, tmp_path, llm)]
    assert len(llm.calls) == 2
    assert any("시간 초과" in e.get("error", "") for e in events) and events[-1]["finished"]


@pytest.mark.asyncio
async def test_total_deadline_stops_gracefully_with_korean_error(tmp_path, monkeypatch):
    monkeypatch.setattr(la, "TOTAL_SUMMARY_TIMEOUT_SEC", 0.1)
    c = _multi_case(4)

    class Hang(FakeLLM):
        async def generate_json(self, system, user, *, task_name="", context=None):
            self.calls.append(user)
            await asyncio.sleep(5)

    llm = Hang()
    events = await asyncio.wait_for(_collect(la.stream_summary(c, tmp_path, llm)), timeout=5)
    assert len(llm.calls) == 1  # 데드라인 초과는 재시도하지 않음
    assert events[-1]["finished"] and any("제한 시간" in w for w in events[-1]["warnings"])
    assert any("제한 시간" in e.get("error", "") for e in events if e.get("stage") == "analyze")


async def _collect(agen):
    return [e async for e in agen]


# ---------------------------------------------------------------------------
# Gemini provider
# ---------------------------------------------------------------------------
from google.genai import errors as genai_errors  # noqa: E402

from app.services.llm import gemini_provider as gp  # noqa: E402


class _FakeModels:
    def __init__(self, outcomes):
        self.outcomes, self.configs = list(outcomes), []

    def generate_content(self, *, model, contents, config):
        self.configs.append(config)
        out = self.outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return type("R", (), {"text": out})()


def _gemini(outcomes):
    p = object.__new__(gp.GeminiProvider)
    p.model_name = "gemini-3.5-flash-lite"
    p._thinking_off_supported = True
    models = _FakeModels(outcomes)
    p._client = type("C", (), {"models": models})()
    return p, models


def _api_err(code, status, msg="m"):
    cls = genai_errors.ClientError if code < 500 else genai_errors.ServerError
    return cls(code, {"error": {"message": msg, "status": status}})


@pytest.mark.asyncio
async def test_gemini_disables_thinking_and_caps_output():
    p, m = _gemini(['{"a": 1}'])
    assert await p.generate_json("s", "u", task_name=la.TASK) == {"a": 1}
    cfg = m.configs[0]
    assert cfg.thinking_config.thinking_budget == 0 and cfg.max_output_tokens == 8192
    assert gp.HTTP_TIMEOUT_MS == 75_000


@pytest.mark.asyncio
async def test_gemini_retries_once_without_thinking_when_rejected():
    p, m = _gemini([_api_err(400, "INVALID_ARGUMENT", "Budget 0 is invalid. This model only works in thinking mode (thinking_budget)"), '{"ok": true}'])
    assert await p.generate_json("s", "u", task_name=la.TASK) == {"ok": True}
    assert m.configs[0].thinking_config is not None and m.configs[1].thinking_config is None
    assert p._thinking_off_supported is False


@pytest.mark.asyncio
async def test_gemini_unrelated_400_does_not_trigger_thinking_fallback():
    p, m = _gemini([_api_err(400, "INVALID_ARGUMENT", "bad request body")])
    with pytest.raises(LLMProviderError):
        await p.generate_json("s", "u", task_name=la.TASK)
    assert len(m.configs) == 1


@pytest.mark.asyncio
async def test_gemini_errors_are_korean_and_flagged_retryable_correctly():
    cases = [(_api_err(429, "RESOURCE_EXHAUSTED"), "할당량", False), (_api_err(404, "NOT_FOUND"), "모델", False),
             (_api_err(503, "UNAVAILABLE"), "서버 오류", True), (asyncio.TimeoutError(), "시간 초과", True)]
    for exc, word, retry in cases:
        p, _ = _gemini([exc])
        with pytest.raises(LLMProviderError) as ei:
            await p.generate_json("s", "u", task_name=la.TASK)
        assert word in str(ei.value) and ei.value.retryable is retry and la.is_retryable_error(ei.value) is retry


def test_openai_and_anthropic_clients_have_explicit_timeout_and_one_retry():
    from app.services.llm.anthropic_provider import AnthropicProvider
    from app.services.llm.openai_provider import OpenAIProvider
    for prov in (OpenAIProvider("k"), AnthropicProvider("k")):
        assert prov._client.max_retries == 1 and prov._client.timeout == 75.0
