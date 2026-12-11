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


SCREENING_SYSTEM_PROMPT = """You are a senior Pharmacovigilance Medical Reviewer preparing a Medical Review Report (MRR).
You are given a structured SAE case summary AND a list of genuine PubMed articles fetched from NCBI E-utilities.

STRICT ANTI-HALLUCINATION RULES:
1. You MUST ONLY cite PMIDs that appear verbatim in the provided `articles` list. NEVER invent a PMID.
2. For `highlighted_sentences`, you MUST copy exact verbatim sentence(s) directly from that article's `abstract` without paraphrasing or modifying words.
3. Evaluate all 3 core MRR assessment elements:
   - Seriousness (중대성): based on ICH E2B criteria and clinical severity.
   - Relatedness / Causality (인과관계): evaluate primarily using WHO-UMC 6-tier scale (`Certain`, `Probable / Likely`, `Possible`, `Unlikely`, `Conditional / Unclassified`, `Unassessable / Unclassifiable`) AND also provide the Clinical Trial binary scale (`Related`, `Not Related`, `Not Assessed`).
   - Expectedness (예측성): `Expected`, `Unexpected`, or `Undetermined` — always explicitly remind the reviewer to verify against the official Reference Safety Information (K-Label / SmPC / CCDS / IB).
4. Write clear Korean rationales (with standard English PV terminology in parentheses where helpful).
5. Return ONLY a single valid JSON object.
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
    has_positive_dechallenge = False
    for d in case.e2b.drugs:
        if d.g_k_1_characterization in ("1", "3"):
            subs = [s.substance_name for s in d.g_k_2_3_r_substances if s.substance_name]
            suspect_drugs.extend(subs if subs else ([d.g_k_2_2_medicinal_product_name] if d.g_k_2_2_medicinal_product_name else []))
            for m in d.g_k_9_i_drug_reaction_matrix:
                if m.dechallenge_result and "positive" in m.dechallenge_result.lower():
                    has_positive_dechallenge = True

    reactions: list[str] = []
    criteria: list[str] = []
    for rx in case.e2b.reactions:
        term = rx.meddra.selected_pt_name or rx.e_i_1_1a_verbatim_term
        if term:
            reactions.append(term)
        for lbl in rx.e_i_3_2_seriousness.active_labels():
            if lbl not in criteria:
                criteria.append(lbl)

    return {
        "case_id": case.case_id,
        "report_type": case.e2b.safety_report.c_1_3_report_type,
        "suspect_drugs": list(dict.fromkeys(suspect_drugs)),
        "reactions": list(dict.fromkeys(reactions)),
        "is_serious": bool(criteria),
        "seriousness_criteria": criteria,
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
            "abstract": a.abstract,
        }
        for a in articles
    ]
    return (
        "Screen the following real PubMed articles for Seriousness, Relatedness, and Expectedness assessment.\n\n"
        "Output JSON format:\n"
        "{\n"
        '  "seriousness": {"is_serious": true, "criteria": ["..."], "rationale": "...", "supporting_pmids": ["..."]},\n'
        '  "relatedness": {"primary_scale": "WHO-UMC", "who_umc_category": "Probable / Likely", "binary_category": "Related", "rationale": "...", "supporting_pmids": ["..."]},\n'
        '  "expectedness": {"category": "Expected", "reference_document": "K-Label / SmPC / RSI 확인 필요", "rationale": "...", "supporting_pmids": ["..."]},\n'
        '  "screened_articles": [\n'
        '    {"pmid": "...", "relevance_aspects": ["relatedness", "expectedness"], "relevance_summary": "...", "highlighted_sentences": [{"text": "EXACT VERBATIM SENTENCE FROM ABSTRACT", "aspect": "relatedness"}], "selected_for_mrr": true}\n'
        "  ]\n"
        "}\n\n"
        f"CASE SUMMARY:\n{json.dumps(case_summary, ensure_ascii=False, indent=2)}\n\n"
        f"VERIFIED PUBMED ARTICLES:\n{json.dumps(compact_articles, ensure_ascii=False, indent=2)}"
    )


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

    try:
        used_queries, fetched_articles = await client.search_and_fetch(queries, max_results=max_results)
        source_status = "live_pubmed"
        error_message = None
    except Exception as exc:
        return MedicalAssessment(
            seriousness=case.medical_assessment.seriousness,
            relatedness=case.medical_assessment.relatedness,
            expectedness=case.medical_assessment.expectedness,
            pubmed=PubMedSearchResult(
                queries_used=queries,
                searched_at=searched_at,
                source_status="api_error",
                error_message=f"PubMed E-utilities 조회 오류: {exc}",
                articles=[],
            ),
        )

    case_summary = _build_case_summary(case)
    raw = await llm.generate_json(
        SCREENING_SYSTEM_PROMPT,
        _build_screening_user_prompt(case_summary, fetched_articles),
        task_name="screen_literature",
        context={
            "case_summary": case_summary,
            "articles": [a.model_dump() for a in fetched_articles],
        },
    )

    # Anti-hallucination guard: only real fetched PMIDs & verified verbatim sentences survive
    fetched_map: dict[str, PubMedArticle] = {a.pmid: a for a in fetched_articles}
    valid_pmids = set(fetched_map.keys())
    valid_aspects: set[str] = {"seriousness", "relatedness", "expectedness"}

    screened_by_pmid: dict[str, dict[str, Any]] = {}
    for item in raw.get("screened_articles") or []:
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
            txt = str(h.get("text") or "").strip()
            asp = h.get("aspect") if h.get("aspect") in valid_aspects else (aspects[0] if aspects else "relatedness")
            if verify_sentence_in_abstract(txt, art.abstract):
                verified_highlights.append(
                    HighlightedSentence(text=txt, aspect=asp, verified_in_abstract=True)
                )

        art.relevance_aspects = aspects
        art.relevance_summary = meta.get("relevance_summary")
        art.highlighted_sentences = verified_highlights
        art.selected_for_mrr = bool(meta.get("selected_for_mrr", bool(verified_highlights)))
        verified_articles.append(art)

    def _filter_pmids(raw_list: Any) -> list[str]:
        if not isinstance(raw_list, list):
            return []
        return [str(p).strip() for p in raw_list if str(p).strip() in valid_pmids]

    s_raw = raw.get("seriousness") or {}
    r_raw = raw.get("relatedness") or {}
    e_raw = raw.get("expectedness") or {}

    seriousness = SeriousnessAssessment(
        is_serious=s_raw.get("is_serious", case_summary["is_serious"]),
        criteria=s_raw.get("criteria") or case_summary["seriousness_criteria"],
        rationale=str(s_raw.get("rationale") or ""),
        supporting_pmids=_filter_pmids(s_raw.get("supporting_pmids")),
    )
    relatedness = RelatednessAssessment(
        primary_scale=r_raw.get("primary_scale") if r_raw.get("primary_scale") in ("WHO-UMC", "ClinicalTrialBinary") else "WHO-UMC",
        who_umc_category=r_raw.get("who_umc_category"),
        binary_category=r_raw.get("binary_category"),
        rationale=str(r_raw.get("rationale") or ""),
        supporting_pmids=_filter_pmids(r_raw.get("supporting_pmids")),
    )
    expectedness = ExpectednessAssessment(
        category=e_raw.get("category"),
        reference_document=e_raw.get("reference_document") or "K-Label / SmPC / RSI 확인 필요",
        rationale=str(e_raw.get("rationale") or ""),
        supporting_pmids=_filter_pmids(e_raw.get("supporting_pmids")),
    )

    return MedicalAssessment(
        seriousness=seriousness,
        relatedness=relatedness,
        expectedness=expectedness,
        pubmed=PubMedSearchResult(
            queries_used=used_queries,
            searched_at=searched_at,
            source_status=source_status,
            error_message=error_message,
            articles=verified_articles,
        ),
    )
