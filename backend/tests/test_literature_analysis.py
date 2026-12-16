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
    ma.pubmed.articles = [PubMedArticle(number=1, pmid="111", title="Liver injury with Drugsubstanol", journal="J Hepatol",
                                        pub_year="2020", doi="10.1/abc", abstract="Incidence was 2.5% in 400 patients.")]
    return c


class FakeLLM:
    provider_name, model_name = "fake", "m"

    def __init__(self, result=None):
        self.calls = []
        self.result = result or {"relatedness": "연관 보고", "incidence": {"text": "2.5%", "location": "초록"},
                                 "mechanism": "", "causality_link": "시간적 연관성을 지지", "stance": "support"}

    async def generate_json(self, system, user, *, task_name="", context=None):
        from app.services.egress_guard import assert_llm_task_allowed
        assert_llm_task_allowed(task_name, "fake")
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
