from app.schemas.assessment import PubMedArticle
from app.schemas.case import CaseRecord, SourceDocumentMeta
from app.schemas.e2b_r3 import DrugItem, DrugSubstance, ReactionItem
from app.services import local_literature as ll
from app.services.lit_search_4mrr import apply_selected_article_numbers


def _case():
    c = CaseRecord(case_id="L1", source_document=SourceDocumentMeta(filename="x.pdf", source_format="pdf"))
    c.e2b.reactions = [ReactionItem(e_i_1_1a_verbatim_term="Hepatic enzyme increased", term_en="Hepatic enzyme increased")]
    c.e2b.drugs = [DrugItem(g_k_1_characterization="1", g_k_2_2_medicinal_product_name="PRODX",
                            g_k_2_3_r_substances=[DrugSubstance(substance_name="Drugsubstanol")])]
    c.narratives.case_narrative_ko = "환자 홍길동은 2026-01-02 입원"
    ma = c.medical_assessment
    ma.relatedness.who_umc_category = "Possible"
    ma.relatedness.rationale = "시간적 연관성이 있고 다른 원인이 불분명함."
    ma.pubmed.articles = [PubMedArticle(number=1, pmid="111", title="Liver injury with Drugsubstanol", journal="J Hepatol",
                                        pub_year="2020", abstract="Incidence was 2.5% in 400 patients.")]
    return c


def test_readiness_requires_rationale_and_selection():
    c = _case()
    assert any("선택된 문헌" in m for m in ll.readiness(c))
    apply_selected_article_numbers(c, "1")
    assert ll.readiness(c) == []
    c.medical_assessment.relatedness.rationale = " "
    assert any("근거" in m for m in ll.readiness(c))


def test_prompt_input_has_no_patient_data():
    c = _case()
    apply_selected_article_numbers(c, "1")
    src, _ = ll.build_input(c)
    assert "Drugsubstanol" in src and "Hepatic enzyme increased" in src and "Possible" in src and "2.5%" in src
    for leaked in ("홍길동", "2026-01-02", "PRODX"):
        assert leaked not in src


def test_verify_flags_invented_numbers_and_citations():
    src = "초록: Incidence was 2.5% in 400 patients."
    assert ll.verify_draft(src, "발생률 2.5% [1]", 1) == []
    assert ll.verify_draft(src, "발생률 7.9% [1]", 1)
    assert ll.verify_draft(src, "발생률 2.5% [3]", 1)


def test_selection_change_clears_stale_survey():
    c = _case()
    apply_selected_article_numbers(c, "1")
    c.medical_assessment.literature_survey_text = "초안"
    apply_selected_article_numbers(c, "1")
    assert c.medical_assessment.literature_survey_text == "초안"
    apply_selected_article_numbers(c, "")
    assert c.medical_assessment.literature_survey_text == ""


def test_docx_uses_survey_text_and_only_selected_references():
    import io
    from docx import Document
    from app.exporters.mrr.pv08b_renderer import render_pv08b_mrr_docx
    c = _case()
    c.medical_assessment.pubmed.articles.append(
        PubMedArticle(number=2, pmid="222", title="Unselected paper", journal="X", pub_year="2019"))
    apply_selected_article_numbers(c, "1")
    c.medical_assessment.literature_survey_text = "SURVEYBODY 발생률 2.5% [1]"
    try:
        data = render_pv08b_mrr_docx(c)
    except Exception as exc:  # 템플릿이 없는 환경
        import pytest
        pytest.skip(f"template unavailable: {exc}")
    doc = Document(io.BytesIO(data))
    text = "\n".join(p.text for t in doc.tables for r in t.rows for cl in r.cells for p in cl.paragraphs)
    assert "SURVEYBODY" in text and "Liver injury with Drugsubstanol" in text and "Unselected paper" not in text
