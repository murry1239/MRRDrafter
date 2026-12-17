"""Aggregate CaseRecord schema combining source PDF, deleted-row log, E2B(R3), Assessment, Narratives, and HITL Review."""

from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field

from app.schemas.assessment import MedicalAssessment
from app.schemas.e2b_r3 import E2BR3Data


class DeletedRowLog(BaseModel):
    """Audit log of rows automatically excluded because of pink shading / strikethrough in CDMS PDF."""

    page_number: int
    section: str = ""
    row_no: str = ""
    raw_cells: list[str] = Field(default_factory=list)
    reason: str = "취소선/적색 음영(삭제 처리된 데이터)"


class ExtractedPage(BaseModel):
    page_number: int
    text: str
    tables: list[list[list[str]]] = Field(default_factory=list)


class SourceDocumentMeta(BaseModel):
    filename: str
    source_format: Literal["pdf", "excel"] = "pdf"
    batch_label: Optional[str] = None
    stored_upload_file: Optional[str] = None
    is_sample_mode: bool = False
    page_count: int = 0
    extracted_at: str = ""
    llm_provider_used: str = ""
    llm_model_used: str = ""
    markdown_text: str = ""
    raw_pages: list[ExtractedPage] = Field(default_factory=list)
    deleted_rows: list[DeletedRowLog] = Field(default_factory=list)


class ICSRValidityCheck(BaseModel):
    """Automated check for the 4 minimum criteria of a valid ICSR."""

    has_identifiable_patient: bool = False
    has_suspect_drug: bool = False
    has_adverse_event: bool = False
    has_identifiable_reporter: bool = False
    is_valid_icsr: bool = False
    missing_elements: list[str] = Field(default_factory=list)
    summary_note: str = ""


class FieldFlag(BaseModel):
    """Flags missing, unclear, or verification-required fields for HITL review."""

    path: str
    label: str
    severity: Literal["error", "warning", "info"] = "warning"
    reason: Literal["missing", "unclear", "verification_required"] = "missing"
    message: str


class CaseNarratives(BaseModel):
    """ICH Section H narratives plus Korean MRR narrative."""

    h_1_case_narrative_en: str = ""
    case_narrative_ko: str = ""
    # True when case_narrative_ko/h_1 were machine-built boilerplate (no genuine source narrative)
    auto_generated: bool = False
    h_2_reporter_comments: Optional[str] = None
    h_4_sender_comments: Optional[str] = None
    # 로컬 AI(Ollama)가 작성한 서술문 초안 — 사용자가 확인 후 채택해야 case_narrative_ko 에 반영됨
    case_narrative_ko_ai: str = ""
    case_narrative_en_ai: str = ""
    narrative_mode: Optional[Literal["ai", "manual"]] = None  # 사용자가 선택한 작성 방식(로컬 AI 사용/미사용)
    ai_narrative_model: Optional[str] = None
    ai_narrative_warnings: list[str] = Field(default_factory=list)


class ReviewMetadata(BaseModel):
    field_flags: list[FieldFlag] = Field(default_factory=list)
    reviewer_name: Optional[str] = None
    reviewed_at: Optional[str] = None
    approved_for_export: bool = False
    reviewer_notes: Optional[str] = None


class CoverageItem(BaseModel):
    key: str
    label: str
    filled: bool = False
    count: int = 0
    required: bool = False


class ParseReport(BaseModel):
    """1단계 파싱 채움 현황 (사용된 양식 프로필 + 필수 항목 채움 여부)."""

    profile_id: str = ""
    profile_name: str = ""
    coverage: list[CoverageItem] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class CaseRecord(BaseModel):
    case_id: str
    status: Literal["extracted", "screened", "in_review", "approved"] = "extracted"
    source_document: SourceDocumentMeta
    icsr_validity: ICSRValidityCheck = Field(default_factory=ICSRValidityCheck)
    e2b: E2BR3Data = Field(default_factory=E2BR3Data)
    medical_assessment: MedicalAssessment = Field(default_factory=MedicalAssessment)
    narratives: CaseNarratives = Field(default_factory=CaseNarratives)
    review_metadata: ReviewMetadata = Field(default_factory=ReviewMetadata)
    parse_report: Optional[ParseReport] = None


class ValidationIssue(BaseModel):
    code: str
    path: str
    severity: Literal["error", "warning", "info"]
    message: str


class ExportValidationResult(BaseModel):
    is_valid_for_e2b: bool
    error_count: int
    warning_count: int
    issues: list[ValidationIssue] = Field(default_factory=list)
