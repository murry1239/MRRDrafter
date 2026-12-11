"""PubMed literature screening and 3-element Medical Assessment service with anti-hallucination guard."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Optional

from app.schemas.assessment import (
    AssessmentAspect,
    ExpectednessAssessment,
    HighlightedSentence,
    MedicalAssessment,
    PubMedArticle,
    PubMedSearchResult,
    RelatednessAssessment,
    SeriousnessAssessment,
)
from app.schemas.case import CaseRecord
from app.services.llm.base import BaseLLMProvider
from app.services.pubmed_client import PubMedClient, build_pubmed_queries


SCREENING_SYSTEM_PROMPT = """You are a senior Pharmacovigilance Medical Reviewer preparing a PV08B-V03 Medical Review Report (MRR).
You are given a structured SAE case summary (including suspect drug, adverse event, and ACTUAL patient medical history) AND a list of genuine PubMed articles fetched from NCBI E-utilities.

STRICT ANTI-HALLUCINATION RULES:
1. You MUST ONLY cite PMIDs that appear verbatim in the provided `articles` list. NEVER invent a PMID.
2. NEVER introduce any disease or medical condition NOT present in this patient's actual medical history or adverse event.
3. For `highlighted_sentences`, copy exact verbatim sentence(s) directly from that article's `abstract` without modifying words.
4. Generate `literature_summary_bullets`: 1-3 concise Korean numbered evidence summaries strictly grounded in the selected real PubMed articles.
5. Evaluate all 3 core MRR elements:
   - Seriousness (중대성): ICH E2B criteria & clinical severity.
   - Relatedness / Causality (인과관계): WHO-UMC 6-tier scale (`Certain`, `Probable / Likely`, `Possible`, `Unlikely`, `Conditional / Unclassified`, `Unassessable / Unclassifiable`) AND binary scale (`Related` / `Not Related`). Write structured Korean rationale covering temporal relationship, patient age/comorbid risk factors, underlying disease symptom overlap, action taken on suspect drug & recovery, and final causality conclusion.
   - Expectedness (예측성): `Expected`, `Unexpected`, or `Undetermined` with reminder to verify against latest Product Information (허가사항).
6. Return ONLY a single valid JSON object.
"""


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def verify_sentence_in_abstract(sentence: str, abstract: str) -> bool:
    """Programmatically verify that a highlighted sentence truly exists verbatim in the PubMed abstract."""
    norm_sent = _normalize_ws(sentence).strip("\"'“”‘’ ")
    norm_abs = _normalize_ws(abstract)
    if len(norm_sent) < 12 or not norm_abs:
        return False
    return norm_sent in norm_abs


def _build_case_summary(case: CaseRecord) -> dict[str, Any]:
    suspect_drugs: list[str] = []
    suspect_product_names: list[str] = []
    suspect_action_taken: Optional[str] = None
    has_positive_dechallenge = False

    for d in case.e2b.drugs:
        if d.g_k_1_characterization in ("1", "3"):
            if d.g_k_2_2_medicinal_product_name:
                suspect_product_names.append(d.g_k_2_2_medicinal_product_name)
            subs = [s.substance_name for s in d.g_k_2_3_r_substances if s.substance_name]
            suspect_drugs.extend(subs if subs else ([d.g_k_2_2_medicinal_product_name] if d.g_k_2_2_medicinal_product_name else []))
            suspect_action_taken = d.g_k_8_action_taken
            for m in d.g_k_9_i_drug_reaction_matrix:
                if m.dechallenge_result and "positive" in m.dechallenge_result.lower():
                    has_positive_dechallenge = True

    reactions: list[str] = []
    criteria: list[str] = []
    investigator_who_umc: Optional[str] = None
    investigator_binary: Optional[str] = None
    for rx in case.e2b.reactions:
        term = rx.meddra.selected_pt_name or rx.term_en or rx.e_i_1_1a_verbatim_term
        if term:
            reactions.append(term)
        for lbl in rx.e_i_3_2_seriousness.active_labels():
            if lbl not in criteria:
                criteria.append(lbl)
        if rx.investigator_causality_who_umc and not investigator_who_umc:
            investigator_who_umc = rx.investigator_causality_who_umc
        if rx.investigator_causality_binary and not investigator_binary:
            investigator_binary = rx.investigator_causality_binary

    medical_history = [
        {
            "ko": m.condition_ko or m.condition_verbatim,
            "en": m.condition_en,
            "continuing": m.continuing,
        }
        for m in case.e2b.patient.d_7_1_r_medical_history
    ]

    return {
        "case_id": case.case_id,
        "report_type": case.e2b.safety_report.c_1_3_report_type,
        "patient_age": case.e2b.patient.d_2_2a_age_value,
        "patient_sex": case.e2b.patient.d_5_sex,
        "medical_history": medical_history,
        "suspect_product_names": suspect_product_names,
        "suspect_drugs": list(dict.fromkeys(suspect_drugs)),
        "suspect_action_taken": suspect_action_taken,
        "reactions": list(dict.fromkeys(reactions)),
        "is_serious": bool(criteria),
        "seriousness_criteria": criteria,
        "investigator_causality_who_umc": investigator_who_umc,
        "investigator_causality_binary": investigator_binary,
        "has_positive_dechallenge": has_positive_dechallenge,
        "narrative_en": case.narratives.h_1_case_narrative_en,
    }


def _build_screening_user_prompt(case_summary: dict[str, Any], articles: list[PubMedArticle]) -> str:
    compact_articles = [
        {
            "pmid": a.pmid,
            "title": a.title,
            "journal": a.journal,
            "pub_year": a.pub_year,
            "doi": a.doi,
            "abstract": a.abstract,
        }
        for a in articles
    ]
    return (
        "Screen the following real PubMed articles for Seriousness, Relatedness, and Expectedness assessment.\n\n"
        "Output JSON format:\n"
        "{\n"
        '  "seriousness": {"is_serious": true, "criteria": ["..."], "rationale": "...", "supporting_pmids": ["..."]},\n'
        '  "relatedness": {"primary_scale": "WHO-UMC", "who_umc_category": "Unlikely", "binary_category": "Not Related", "rationale": "...", "supporting_pmids": ["..."]},\n'
        '  "expectedness": {"category": "Expected", "reference_document": "Product Information (최신 허가사항 확인 필요)", "rationale": "...", "supporting_pmids": ["..."]},\n'
        '  "literature_summary_bullets": ["실제 PubMed 문헌(PMID: ...) 기반 한국어 요약 1", "..."],\n'
        '  "screened_articles": [\n'
        '    {"pmid": "...", "relevance_aspects": ["relatedness", "expectedness"], "relevance_summary": "...", "highlighted_sentences": [{"text": "EXACT VERBATIM SENTENCE FROM ABSTRACT", "aspect": "relatedness"}], "selected_for_mrr": true}\n'
        "  ]\n"
        "}\n\n"
        f"CASE SUMMARY:\n{json.dumps(case_summary, ensure_ascii=False, indent=2)}\n\n"
        f"VERIFIED PUBMED ARTICLES:\n{json.dumps(compact_articles, ensure_ascii=False, indent=2)}"
    )


def _normalize_who_umc(val: Any) -> Optional[str]:
    if not val:
        return None
    s = str(val).strip().lower()
    if "certain" in s:
        return "Certain"
    if "probable" in s or "likely" in s:
        if "unlikely" in s:
            return "Unlikely"
        return "Probable / Likely"
    if "possible" in s:
        return "Possible"
    if "unlikely" in s:
        return "Unlikely"
    if "conditional" in s or "unclassified" in s:
        return "Conditional / Unclassified"
    if "unassessable" in s or "unclassifiable" in s:
        return "Unassessable / Unclassifiable"
    return None


def _normalize_binary(val: Any) -> Optional[str]:
    if not val:
        return None
    s = str(val).strip().lower()
    if "not related" in s or "unrelated" in s or "unlikely" in s:
        return "Not Related"
    if "not assessed" in s or "unknown" in s or "unassessable" in s:
        return "Not Assessed"
    if "related" in s:
        return "Related"
    return None


def _normalize_expectedness(val: Any) -> str:
    if not val:
        return "Undetermined"
    s = str(val).strip().lower()
    if "unexpected" in s or "unlisted" in s or "unlabeled" in s:
        return "Unexpected"
    if "expected" in s or "listed" in s or "labeled" in s:
        return "Expected"
    return "Undetermined"


async def run_pubmed_screening(
    case: CaseRecord,
    llm: BaseLLMProvider,
    pubmed_client: Optional[PubMedClient] = None,
    *,
    custom_query: Optional[str] = None,
    max_results: Optional[int] = None,
) -> MedicalAssessment:
    """Query NCBI PubMed API, verify returned articles, and generate 3-element medical assessment."""
    client = pubmed_client or PubMedClient()
    queries = build_pubmed_queries(case.e2b, custom_query=custom_query)
    searched_at = datetime.now(timezone.utc).isoformat()
    existing_ma = case.medical_assessment

    try:
        used_queries, fetched_articles = await client.search_and_fetch(queries, max_results=max_results)
        source_status = "live_pubmed"
        error_message = None
    except Exception as exc:
        return MedicalAssessment(
            seriousness=existing_ma.seriousness,
            relatedness=existing_ma.relatedness,
            expectedness=existing_ma.expectedness,
            reporting_timeline=existing_ma.reporting_timeline,
            section_b_review=existing_ma.section_b_review,
            literature_summary_bullets=existing_ma.literature_summary_bullets,
            pubmed=PubMedSearchResult(
                queries_used=queries,
                searched_at=searched_at,
                source_status="api_error",
                error_message=f"PubMed E-utilities 조회 오류: {exc}",
                articles=[],
            ),
        )

    case_summary = _build_case_summary(case)
    raw: dict[str, Any] = {}
    try:
        raw = await llm.generate_json(
            SCREENING_SYSTEM_PROMPT,
            _build_screening_user_prompt(case_summary, fetched_articles),
            task_name="screen_literature",
            context={
                "case_summary": case_summary,
                "articles": [a.model_dump() for a in fetched_articles],
            },
        )
        if not isinstance(raw, dict):
            raw = {}
    except Exception as exc:
        error_message = f"AI 문헌 요약 중 오류 발생(PubMed 원문은 정상 조회됨): {exc}"
        raw = {}

    fetched_map: dict[str, PubMedArticle] = {a.pmid: a for a in fetched_articles}
    valid_pmids = set(fetched_map.keys())
    valid_aspects: set[str] = {"seriousness", "relatedness", "expectedness"}

    screened_by_pmid: dict[str, dict[str, Any]] = {}
    for item in raw.get("screened_articles") or []:
        if not isinstance(item, dict):
            continue
        pmid = str(item.get("pmid") or "").strip()
        if pmid in valid_pmids:
            screened_by_pmid[pmid] = item

    verified_articles: list[PubMedArticle] = []
    for pmid, art in fetched_map.items():
        meta = screened_by_pmid.get(pmid, {})
        aspects: list[AssessmentAspect] = [
            asp for asp in (meta.get("relevance_aspects") or []) if asp in valid_aspects
        ]
        verified_highlights: list[HighlightedSentence] = []
        for h in meta.get("highlighted_sentences") or []:
            if not isinstance(h, dict):
                continue
            txt = str(h.get("text") or "").strip()
            asp = h.get("aspect") if h.get("aspect") in valid_aspects else (aspects[0] if aspects else "relatedness")
            if verify_sentence_in_abstract(txt, art.abstract):
                verified_highlights.append(
                    HighlightedSentence(text=txt, aspect=asp, verified_in_abstract=True)
                )

        art.relevance_aspects = aspects
        art.relevance_summary = meta.get("relevance_summary") if isinstance(meta.get("relevance_summary"), str) else None
        art.highlighted_sentences = verified_highlights
        art.selected_for_mrr = bool(meta.get("selected_for_mrr", bool(verified_highlights)))
        verified_articles.append(art)

    def _filter_pmids(raw_list: Any) -> list[str]:
        if not isinstance(raw_list, list):
            return []
        return [str(p).strip() for p in raw_list if str(p).strip() in valid_pmids]

    s_raw = raw.get("seriousness") if isinstance(raw.get("seriousness"), dict) else {}
    r_raw = raw.get("relatedness") if isinstance(raw.get("relatedness"), dict) else {}
    e_raw = raw.get("expectedness") if isinstance(raw.get("expectedness"), dict) else {}

    criteria_list = s_raw.get("criteria") if isinstance(s_raw.get("criteria"), list) else None
    seriousness = SeriousnessAssessment(
        is_serious=bool(s_raw.get("is_serious")) if isinstance(s_raw.get("is_serious"), bool) else case_summary["is_serious"],
        criteria=[str(c) for c in criteria_list] if criteria_list else case_summary["seriousness_criteria"],
        rationale=str(s_raw.get("rationale") or existing_ma.seriousness.rationale),
        supporting_pmids=_filter_pmids(s_raw.get("supporting_pmids")),
    )

    who_cat = _normalize_who_umc(r_raw.get("who_umc_category")) or existing_ma.relatedness.who_umc_category
    bin_cat = _normalize_binary(r_raw.get("binary_category")) or existing_ma.relatedness.binary_category
    relatedness = RelatednessAssessment(
        primary_scale=r_raw.get("primary_scale") if r_raw.get("primary_scale") in ("WHO-UMC", "ClinicalTrialBinary") else "WHO-UMC",
        who_umc_category=who_cat,  # type: ignore[arg-type]
        binary_category=bin_cat,  # type: ignore[arg-type]
        rationale=str(r_raw.get("rationale") or existing_ma.relatedness.rationale),
        supporting_pmids=_filter_pmids(r_raw.get("supporting_pmids")),
    )

    exp_cat = _normalize_expectedness(e_raw.get("category")) if e_raw.get("category") else existing_ma.expectedness.category
    expectedness = ExpectednessAssessment(
        category=exp_cat,  # type: ignore[arg-type]
        reference_type=existing_ma.expectedness.reference_type,
        product_info_update_date=existing_ma.expectedness.product_info_update_date,
        other_reference_text=existing_ma.expectedness.other_reference_text,
        reference_document=str(e_raw.get("reference_document") or existing_ma.expectedness.reference_document or "") or None,
        rationale=str(e_raw.get("rationale") or existing_ma.expectedness.rationale),
        supporting_pmids=_filter_pmids(e_raw.get("supporting_pmids")),
    )

    # Pre-fill Section B from Section A / Assessment if reviewer hasn't customized it yet
    sec_b = existing_ma.section_b_review.model_copy()
    if not sec_b.who_umc_category and who_cat:
        sec_b.who_umc_category = who_cat  # type: ignore[assignment]
    if not sec_b.binary_category and bin_cat in ("Related", "Not Related"):
        sec_b.binary_category = bin_cat  # type: ignore[assignment]
    if not sec_b.expectedness and exp_cat in ("Expected", "Unexpected"):
        sec_b.expectedness = exp_cat  # type: ignore[assignment]

    lit_bullets = [
        str(b).strip()
        for b in (raw.get("literature_summary_bullets") or [])
        if str(b).strip()
    ]
    if not lit_bullets:
        for art in verified_articles:
            if art.selected_for_mrr and art.highlighted_sentences:
                lit_bullets.append(
                    f"{art.title} ({art.journal}, {art.pub_year}, PMID: {art.pmid}): \"{art.highlighted_sentences[0].text}\""
                )

    return MedicalAssessment(
        seriousness=seriousness,
        relatedness=relatedness,
        expectedness=expectedness,
        reporting_timeline=existing_ma.reporting_timeline,
        section_b_review=sec_b,
        literature_summary_bullets=lit_bullets[:5],
        pubmed=PubMedSearchResult(
            queries_used=used_queries,
            searched_at=searched_at,
            source_status=source_status,
            error_message=error_message,
            articles=verified_articles,
        ),
    )
