"""Medical Assessment (3 elements + Reporting Timeline + Section B Medical Review) & PubMed schemas."""

from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field


WHOUMCCategory = Literal[
    "Certain",
    "Probable / Likely",
    "Possible",
    "Unlikely",
    "Conditional / Unclassified",
    "Unassessable / Unclassifiable",
]

BinaryCausalityCategory = Literal["Related", "Not Related", "Not Assessed"]

ExpectednessCategory = Literal["Expected", "Unexpected", "Undetermined"]

AssessmentAspect = Literal["seriousness", "relatedness", "expectedness"]


class HighlightedSentence(BaseModel):
    """A verbatim excerpt sentence extracted from a verified PubMed abstract."""

    text: str
    aspect: AssessmentAspect
    verified_in_abstract: bool = True


class PubMedArticle(BaseModel):
    """A genuine literature article retrieved via 문헌검색기4MRR (PubMed, KoreaMed, RISS, 국회도서관)."""

    number: Optional[int] = None
    source: str = "PubMed"
    pmid: str
    title: str
    title_ko: Optional[str] = None
    authors: list[str] = Field(default_factory=list)
    journal: str = ""
    pub_year: str = ""
    pub_month: Optional[int] = None
    bib: str = ""
    citation: Optional[str] = None
    doi: Optional[str] = None
    pubmed_url: str = ""
    abstract: str = ""
    abstract_ko: Optional[str] = None
    study_type: Optional[str] = None
    keywords: str = ""
    remark: str = ""
    relevance_aspects: list[AssessmentAspect] = Field(default_factory=list)
    relevance_summary: Optional[str] = None
    highlighted_sentences: list[HighlightedSentence] = Field(default_factory=list)
    selected_for_mrr: bool = False
    # 선택 문헌 원문 로컬 저장 상태 (data/cases/{case_id}/references/)
    fulltext_status: Optional[Literal["pdf", "xml", "abstract_only"]] = None
    fulltext_source: Optional[str] = None  # "Europe PMC" | "Unpaywall" | "수동 첨부"
    fulltext_files: list[str] = Field(default_factory=list)  # references 폴더 내 파일명
    fulltext_note: Optional[str] = None
    # 로컬 Ollama가 (전문 발췌 또는 초록)에서 구조화 추출한 4개 항목
    extraction: dict[str, str] = Field(default_factory=dict)
    extraction_basis: Optional[str] = None  # "전문 발췌" | "초록"
    extraction_warnings: list[str] = Field(default_factory=list)


class PubMedSearchResult(BaseModel):
    """Literature search session state for 문헌검색기4MRR (PubMed or Consensus)."""

    search_source: Literal["pubmed", "consensus"] = "pubmed"
    site: str = "PubMed"
    drug_terms: list[str] = Field(default_factory=list)
    ae_terms: list[str] = Field(default_factory=list)
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    ai_mode: Optional[str] = None
    ai_model_used: Optional[str] = None
    selected_numbers: list[int] = Field(default_factory=list)
    queries_used: list[str] = Field(default_factory=list)
    searched_at: Optional[str] = None
    source_status: Literal["live_pubmed", "live_consensus", "not_searched", "api_error"] = "not_searched"
    error_message: Optional[str] = None
    articles: list[PubMedArticle] = Field(default_factory=list)


class SeriousnessAssessment(BaseModel):
    is_serious: Optional[bool] = None
    criteria: list[str] = Field(default_factory=list)
    rationale: str = ""
    supporting_pmids: list[str] = Field(default_factory=list)


class RelatednessAssessment(BaseModel):
    """Supports WHO-UMC 6-tier scale + Clinical Trial binary scale."""

    primary_scale: Literal["WHO-UMC", "ClinicalTrialBinary"] = "WHO-UMC"
    who_umc_category: Optional[WHOUMCCategory] = None
    binary_category: Optional[BinaryCausalityCategory] = None
    rationale: str = ""
    supporting_pmids: list[str] = Field(default_factory=list)


class ExpectednessAssessment(BaseModel):
    category: Optional[ExpectednessCategory] = None
    reference_type: Literal["IB", "Product Information", "Other"] = "Product Information"
    product_info_update_date: Optional[str] = Field(
        default=None, description="Product Information 최종업데이트 날짜 (예: 2026-01-15)"
    )
    other_reference_text: Optional[str] = None
    reference_document: Optional[str] = Field(
        default="Product Information (최신 허가사항 확인 필요)",
        description="Reference Safety Information display text",
    )
    rationale: str = ""
    supporting_pmids: list[str] = Field(default_factory=list)


class ReportingTimeline(BaseModel):
    """PV08B-V03 Reporting Timeline (MFDS / 15 days / Quarterly)."""

    regulatory_applicable: bool = True
    regulatory_agency: str = "MFDS"
    timeline_type: Literal["15_days", "quarterly", "none"] = "15_days"
    target_date_15d: Optional[str] = Field(
        default=None, description="의뢰자 인지일 + 15일 (YYYY/MM/DD)"
    )
    target_date_quarterly: Optional[str] = None


class SectionBMedicalReview(BaseModel):
    """PV08B-V03 Body Table 2 — Section B. Medical Review (independently editable in HITL)."""

    who_umc_category: Optional[WHOUMCCategory] = None
    binary_category: Optional[Literal["Related", "Not Related"]] = None
    expectedness: Optional[Literal["Expected", "Unexpected"]] = None
    followup_required: bool = False
    followup_specify: Optional[str] = None
    comments: str = ""
    prepared_by_name: str = "OOO / CSA"
    reviewed_by_csm: str = "OOO / CSM"
    approved_by_head: str = "OOO / Head of CDG"


class MedicalAssessment(BaseModel):
    seriousness: SeriousnessAssessment = Field(default_factory=SeriousnessAssessment)
    relatedness: RelatednessAssessment = Field(default_factory=RelatednessAssessment)
    expectedness: ExpectednessAssessment = Field(default_factory=ExpectednessAssessment)
    reporting_timeline: ReportingTimeline = Field(default_factory=ReportingTimeline)
    section_b_review: SectionBMedicalReview = Field(default_factory=SectionBMedicalReview)
    literature_summary_bullets: list[str] = Field(default_factory=list)
    # 로컬 Ollama(127.0.0.1)로 작성/사용자가 수정한 [문헌조사] 본문. 비어 있으면 기존 bullet 방식으로 출력.
    literature_survey_text: str = ""
    literature_survey_model: Optional[str] = None
    literature_survey_warnings: list[str] = Field(default_factory=list)
    pubmed: PubMedSearchResult = Field(default_factory=PubMedSearchResult)
