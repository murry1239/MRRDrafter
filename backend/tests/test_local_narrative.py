import json

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app
from app.schemas.case import CaseRecord, SourceDocumentMeta
from app.services import local_narrative as ln
from app.services.local_narrative import LocalAIError, build_input, check_settings, readiness, verify_draft


def _cfg(**kw):
    return Settings(**kw)


def test_only_loopback_allowed():
    with pytest.raises(LocalAIError):
        check_settings(_cfg(OLLAMA_BASE_URL="http://10.1.2.3:11434"))
    assert check_settings(_cfg(OLLAMA_BASE_URL="http://127.0.0.1:11434/"))[0] == "http://127.0.0.1:11434"


@pytest.mark.parametrize("model", ["qwen3:4b-cloud", "gpt-oss:120b:cloud", ""])
def test_cloud_tag_blocked(model):
    with pytest.raises(LocalAIError):
        check_settings(_cfg(OLLAMA_MODEL=model))


def test_default_model_is_non_thinking_qwen3_4b():
    assert _cfg().ollama_model == "qwen3:4b-instruct"


def test_verify_draft_flags_new_numbers_and_cjk():
    assert verify_draft("2026-05-21 입원 38.5", "2026-05-21 입원 38.5") == []
    assert verify_draft("2026-05-21", "2026-05-22")
    assert verify_draft("abc", "abc 患者")


def _empty_case():
    return CaseRecord(case_id="t1", source_document=SourceDocumentMeta(filename="x.pdf", source_format="pdf"))


def _rich_case():
    from app.schemas.assessment import PubMedArticle
    from app.schemas.case import ExtractedPage
    from app.schemas.e2b_r3 import DrugItem, DrugReactionAssessment, ReactionItem

    case = CaseRecord(
        case_id="t2",
        source_document=SourceDocumentMeta(
            filename="x.pdf", source_format="pdf",
            raw_pages=[ExtractedPage(page_number=1, text="ORIGINAL-REPORT-MARKER fever began after dose")],
        ),
    )
    case.e2b.reactions = [ReactionItem(id="ae-1", e_i_1_1a_verbatim_term="Fever", term_en="Fever",
                                       clinical_course_timeline=["STEP2-TIMELINE-EDIT"])]
    case.e2b.drugs = [
        DrugItem(id="drug-1", g_k_1_characterization="1", g_k_2_2_medicinal_product_name="SuspectX",
                 g_k_9_i_drug_reaction_matrix=[DrugReactionAssessment(
                     reaction_id="ae-1", source_of_assessment="EDITED-SOURCE",
                     method_of_assessment="Naranjo", result_of_assessment="Possible")]),
        DrugItem(id="drug-2", g_k_1_characterization="2", g_k_2_2_medicinal_product_name="ConcomY"),
    ]
    ma = case.medical_assessment
    ma.pubmed.articles = [PubMedArticle(pmid="1", title="STEP4-ARTICLE-TITLE", selected_for_mrr=True)]
    ma.pubmed.queries_used = ["STEP4-QUERY"]
    ma.literature_survey_text = "STEP53-SURVEY-TEXT"
    ma.literature_summary_bullets = ["STEP53-BULLET"]
    ma.relatedness.rationale = "STEP5-RELATEDNESS-RATIONALE"
    ma.expectedness.rationale = "STEP5-EXPECTEDNESS-RATIONALE"
    ma.seriousness.rationale = "STEP5-SERIOUSNESS-RATIONALE"
    return case


def test_readiness_requires_only_step2_data():
    assert readiness(_empty_case())  # 이상사례·약물 없음 → 차단
    miss = readiness(_empty_case())
    assert not any("문헌" in m or "중대성" in m or "인과성" in m or "예상성" in m for m in miss)
    # 4·5단계 미완료여도 2단계 데이터만 있으면 통과
    case = _rich_case()
    case.medical_assessment.pubmed.articles = []
    case.medical_assessment.pubmed.searched_at = None
    assert readiness(case) == []


def test_build_input_uses_step2_and_source_only():
    case = _rich_case()
    for lang, head, src_head in (("ko", "[2단계 로컬 파싱 결과]", "[원본 SAE 보고서]"),
                                 ("en", "[STEP 2 LOCAL PARSED DATA]", "[ORIGINAL SAE REPORT]")):
        text = build_input(case, lang)
        assert head in text and src_head in text
        assert "STEP2-TIMELINE-EDIT" in text and "EDITED-SOURCE" in text
        assert "Naranjo" in text and "Possible" in text
        assert "ORIGINAL-REPORT-MARKER" in text
        assert "ConcomY" in text
        for banned in ("STEP4-ARTICLE-TITLE", "STEP4-QUERY", "STEP53-SURVEY-TEXT", "STEP53-BULLET",
                       "STEP5-RELATEDNESS-RATIONALE", "STEP5-EXPECTEDNESS-RATIONALE", "STEP5-SERIOUSNESS-RATIONALE",
                       "[선택 문헌]", "[사용자 확정 평가]", "SELECTED LITERATURE"):
            assert banned not in text


def test_build_input_prefers_markdown_text_and_budgets_source():
    case = _rich_case()
    case.source_document.markdown_text = "MD-MARKER " + "가" * 20000
    text = build_input(case)
    assert "MD-MARKER" in text and "ORIGINAL-REPORT-MARKER" not in text
    assert len(text) <= ln.MAX_INPUT_CHARS + 200


def test_system_prompts_restrict_inputs():
    for p in (ln.SYSTEM_PROMPT_KO, ln.SYSTEM_PROMPT_EN):
        assert "[사용자 확정 평가]" not in p and "[선택 문헌]" not in p
        assert "USER-CONFIRMED" not in p and "SELECTED LITERATURE" not in p
    assert "[2단계 로컬 파싱 결과]" in ln.SYSTEM_PROMPT_KO and "[원본 SAE 보고서]" in ln.SYSTEM_PROMPT_KO
    assert "[STEP 2 LOCAL PARSED DATA]" in ln.SYSTEM_PROMPT_EN and "[ORIGINAL SAE REPORT]" in ln.SYSTEM_PROMPT_EN


def test_build_input_respects_budget():
    case = _empty_case()
    assert len(build_input(case)) <= ln.MAX_INPUT_CHARS + 500


def test_stream_endpoint_blocked_until_ready():
    client = TestClient(app)
    assert client.post("/api/cases/nope/narrative/stream").status_code == 404


def test_reasoning_leak_pattern():
    assert ln._REASONING_START.match("Okay, let's see. The user wants")
    assert not ln._REASONING_START.match("환자는 2026-05-21 입원하였다.")


# ---------------------------------------------------------------------------
# Step 2 investigator causality (no Step 5-1 dependency)
# ---------------------------------------------------------------------------
def _legacy_case(matrix):
    from app.schemas.e2b_r3 import DrugItem, ReactionItem

    case = CaseRecord(case_id="t3", source_document=SourceDocumentMeta(filename="x.pdf", source_format="pdf"))
    case.e2b.reactions = [ReactionItem(id="ae-1", e_i_1_1a_verbatim_term="Rash", term_en="Rash",
                                       investigator_causality_who_umc="Probable",
                                       investigator_causality_binary="Related")]
    kw = {} if matrix is None else {"g_k_9_i_drug_reaction_matrix": matrix}
    case.e2b.drugs = [DrugItem(id="drug-1", g_k_1_characterization="1", g_k_2_2_medicinal_product_name="SuspectX", **kw)]
    return case


def test_readiness_ready_without_step5_causality(monkeypatch):
    case = _rich_case()
    ma = case.medical_assessment
    ma.relatedness.who_umc_category = None
    ma.relatedness.rationale = ""
    ma.expectedness.rationale = ""
    assert readiness(case) == []

    from app.api import routes_cases
    monkeypatch.setattr(routes_cases.repo, "get", lambda cid: case)
    res = TestClient(app).get(f"/api/cases/{case.case_id}/narrative/readiness")
    assert res.status_code == 200 and res.json()["ready"] is True


def test_build_input_falls_back_to_investigator_causality_for_legacy_case():
    for matrix in (None, []):
        text = build_input(_legacy_case(matrix))
        assert "조사자(연구자) 인과관계 평가: Probable / Related" in text
        assert "평가자(G.k.9.i.2.r.1) 연구자(Investigator)" in text and "평가결과(r.3) Probable / Related" in text
    from app.schemas.e2b_r3 import DrugReactionAssessment
    text = build_input(_legacy_case([DrugReactionAssessment(reaction_id="ae-1")]))
    assert "평가결과(r.3) Probable / Related" in text


def test_build_input_user_edited_g_k_9_takes_precedence():
    from app.schemas.e2b_r3 import DrugReactionAssessment
    m = DrugReactionAssessment(reaction_id="ae-1", source_of_assessment="EDITED-SRC",
                               method_of_assessment="EDITED-METHOD", result_of_assessment="EDITED-RESULT")
    text = build_input(_legacy_case([m]))
    assert "EDITED-SRC" in text and "EDITED-METHOD" in text and "평가결과(r.3) EDITED-RESULT" in text
    assert "평가결과(r.3) Probable / Related" not in text
    # explicit clear ("") is respected: no fallback
    cleared = DrugReactionAssessment(reaction_id="ae-1", result_of_assessment="")
    assert "평가결과(r.3) Probable" not in build_input(_legacy_case([cleared]))


def test_build_input_never_leaks_step5_relatedness_or_expectedness():
    case = _legacy_case(None)
    ma = case.medical_assessment
    ma.relatedness.who_umc_category = "SENTINEL-UMC-CAT"
    ma.relatedness.rationale = "SENTINEL-REL-RATIONALE"
    ma.expectedness.rationale = "SENTINEL-EXP-RATIONALE"
    for lang in ("ko", "en"):
        text = build_input(case, lang)
        for s in ("SENTINEL-UMC-CAT", "SENTINEL-REL-RATIONALE", "SENTINEL-EXP-RATIONALE"):
            assert s not in text


def test_system_prompts_direct_step2_investigator_causality():
    assert "조사자/연구자 인과관계" in ln.SYSTEM_PROMPT_KO and "G.k.9.i.2.r.1~3" in ln.SYSTEM_PROMPT_KO
    assert "investigator causality" in ln.SYSTEM_PROMPT_EN and "G.k.9.i.2.r.1-3" in ln.SYSTEM_PROMPT_EN
