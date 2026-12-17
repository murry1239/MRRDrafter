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
