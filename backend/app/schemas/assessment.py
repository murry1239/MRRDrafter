"""Medical Assessment (Seriousness / Relatedness / Expectedness) and PubMed evidence schemas."""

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
    """A genuine PubMed article retrieved via NCBI E-utilities API."""

    pmid: str
    title: str
    authors: list[str] = Field(default_factory=list)
    journal: str = ""
    pub_year: str = ""
    doi: Optional[str] = None
    pubmed_url: str = ""
    abstract: str = ""
    relevance_aspects: list[AssessmentAspect] = Field(default_factory=list)
    relevance_summary: Optional[str] = None
    highlighted_sentences: list[HighlightedSentence] = Field(default_factory=list)
    selected_for_mrr: bool = True


class PubMedSearchResult(BaseModel):
    """PubMed literature screening session state."""

    queries_used: list[str] = Field(default_factory=list)
    searched_at: Optional[str] = None
    source_status: Literal["live_pubmed", "not_searched", "api_error"] = "not_searched"
    error_message: Optional[str] = None
    articles: list[PubMedArticle] = Field(default_factory=list)


class SeriousnessAssessment(BaseModel):
    is_serious: Optional[bool] = None
    criteria: list[str] = Field(default_factory=list)
    rationale: str = ""
    supporting_pmids: list[str] = Field(default_factory=list)


class RelatednessAssessment(BaseModel):
    """Supports post-marketing WHO-UMC 6-tier primary scale plus optional clinical-trial binary scale."""

    primary_scale: Literal["WHO-UMC", "ClinicalTrialBinary"] = "WHO-UMC"
    who_umc_category: Optional[WHOUMCCategory] = None
    binary_category: Optional[BinaryCausalityCategory] = None
    rationale: str = ""
    supporting_pmids: list[str] = Field(default_factory=list)


class ExpectednessAssessment(BaseModel):
    category: Optional[ExpectednessCategory] = None
    reference_document: Optional[str] = Field(
        default=None,
        description="Reference Safety Information source (e.g., SmPC, K-Label, CCDS, IB/RSI)",
    )
    rationale: str = ""
    supporting_pmids: list[str] = Field(default_factory=list)


class MedicalAssessment(BaseModel):
    seriousness: SeriousnessAssessment = Field(default_factory=SeriousnessAssessment)
    relatedness: RelatednessAssessment = Field(default_factory=RelatednessAssessment)
    expectedness: ExpectednessAssessment = Field(default_factory=ExpectednessAssessment)
    pubmed: PubMedSearchResult = Field(default_factory=PubMedSearchResult)
