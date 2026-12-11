"""SAE Report extraction service: PDF -> E2B(R3) JSON + 4-element validity + field flags + narratives."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app.schemas.case import (
    CaseNarratives,
    CaseRecord,
    FieldFlag,
    ICSRValidityCheck,
    ReviewMetadata,
    SourceDocumentMeta,
)
from app.schemas.e2b_r3 import E2BR3Data
from app.services.llm.base import BaseLLMProvider
from app.services.meddra_service import normalize_meddra_coding
from app.services.pdf_parser import parse_sae_pdf


EXTRACTION_SYSTEM_PROMPT = """You are a senior Pharmacovigilance (PV) Medical Reviewer and ICH E2B(R3) specialist.
Your task is to extract structured ICH E2B(R3) safety data from a CDMS SAE Report PDF text and tables.

CRITICAL DATA INTEGRITY RULES:
1. NEVER guess, infer, or fabricate any clinical lab value, date, age, dose, or MedDRA numeric code not explicitly present in the source text.
2. If a field is missing, marked "Not Reported", "Unknown", or blank, output `null` (JSON null).
3. Dates must be formatted as YYYYMMDD, YYYYMM, or YYYY matching the precision explicitly present in the source. Do NOT invent missing days or months.
4. For MedDRA LLT/PT recommendations: suggest 1-3 clinically accurate English LLT/PT/SOC candidate terms as non-binding suggestions for the reviewer, and keep `llt_code` / `pt_code` as `null` (since no local MedDRA dictionary is connected yet).
5. Support both WHO-UMC 6-tier causality (`Certain`, `Probable / Likely`, `Possible`, `Unlikely`, `Conditional / Unclassified`, `Unassessable / Unclassifiable`) and Clinical Trial Binary causality (`Related`, `Not Related`, `Not Assessed`).
6. Write concise, medically accurate Case Narratives in both English (`h_1_case_narrative_en`) and Korean (`case_narrative_ko`) strictly reflecting only documented facts; explicitly state when a key date or detail is not reported.
7. Return a single JSON object with keys: `e2b`, `narratives`, and `unclear_or_missing_notes`.
"""


def _build_extraction_user_prompt(pdf_markdown: str) -> str:
    schema_hint = E2BR3Data.model_json_schema()
    return (
        "Extract structured ICH E2B(R3) data, MedDRA LLT/PT candidate suggestions, "
        "and bilingual (EN/KO) Case Narratives from the following CDMS SAE Report.\n\n"
        "Output JSON structure:\n"
        "{\n"
        '  "e2b": <object matching E2BR3Data schema>,\n'
        '  "narratives": {\n'
        '    "h_1_case_narrative_en": "<English medical narrative>",\n'
        '    "case_narrative_ko": "<Korean medical narrative>",\n'
        '    "h_2_reporter_comments": "<string or null>",\n'
        '    "h_4_sender_comments": null\n'
        "  },\n"
        '  "unclear_or_missing_notes": [\n'
        '    {"path": "e2b.patient.d_2_1_birth_date", "label": "환자 생년월일 (D.2.1)", "reason": "missing", "message": "..."}\n'
        "  ]\n"
        "}\n\n"
        f"E2BR3Data JSON Schema reference:\n{schema_hint}\n\n"
        f"--- SOURCE CDMS SAE REPORT ---\n{pdf_markdown}\n--- END OF REPORT ---"
    )


def evaluate_icsr_validity(e2b: E2BR3Data) -> ICSRValidityCheck:
    """Check the 4 minimum valid ICSR criteria: Patient, Suspect Drug, Adverse Event, Reporter."""
    p = e2b.patient
    has_patient = any(
        [
            bool(p.d_1_patient_id and p.d_1_patient_id.strip()),
            p.d_2_1_birth_date is not None,
            p.d_2_2a_age_value is not None,
            p.d_2_3_age_group is not None,
            p.d_5_sex is not None,
        ]
    )

    has_suspect_drug = any(
        d.g_k_1_characterization in ("1", "3")
        and (
            bool(d.g_k_2_2_medicinal_product_name and d.g_k_2_2_medicinal_product_name.strip())
            or any(s.substance_name for s in d.g_k_2_3_r_substances)
        )
        for d in e2b.drugs
    )

    has_adverse_event = any(
        bool(r.e_i_1_1a_verbatim_term and r.e_i_1_1a_verbatim_term.strip())
        or bool(r.meddra.selected_pt_name)
        for r in e2b.reactions
    )

    has_reporter = any(
        any(
            [
                bool(rep.c_2_r_1_2_given_name),
                bool(rep.c_2_r_1_4_family_name),
                bool(rep.c_2_r_2_1_organization),
                bool(rep.c_2_r_4_qualification),
            ]
        )
        for rep in e2b.reporters
    )

    missing: list[str] = []
    if not has_patient:
        missing.append("식별 가능한 환자 (Identifiable Patient)")
    if not has_suspect_drug:
        missing.append("의심약물 (Suspect Medicinal Product)")
    if not has_adverse_event:
        missing.append("이상사례 (Adverse Event / Reaction)")
    if not has_reporter:
        missing.append("식별 가능한 보고자 (Identifiable Reporter)")

    is_valid = len(missing) == 0
    note = (
        "유효 ICSR 4요소(환자, 의심약물, 이상사례, 보고자)를 모두 충족합니다."
        if is_valid
        else f"유효 ICSR 필수 요소 누락: {', '.join(missing)}"
    )

    return ICSRValidityCheck(
        has_identifiable_patient=has_patient,
        has_suspect_drug=has_suspect_drug,
        has_adverse_event=has_adverse_event,
        has_identifiable_reporter=has_reporter,
        is_valid_icsr=is_valid,
        missing_elements=missing,
        summary_note=note,
    )


def build_field_flags(
    e2b: E2BR3Data,
    validity: ICSRValidityCheck,
    llm_notes: list[dict[str, Any]] | None = None,
) -> list[FieldFlag]:
    """Compile deterministic missing/unclear/verification-required flags for HITL review."""
    flags: list[FieldFlag] = []
    seen_paths: set[str] = set()

    def add_flag(
        path: str,
        label: str,
        severity: str,
        reason: str,
        message: str,
    ) -> None:
        if path in seen_paths:
            return
        seen_paths.add(path)
        flags.append(
            FieldFlag(
                path=path,
                label=label,
                severity=severity,  # type: ignore[arg-type]
                reason=reason,  # type: ignore[arg-type]
                message=message,
            )
        )

    # 1. Valid ICSR 4-element errors
    if not validity.has_identifiable_patient:
        add_flag("e2b.patient", "환자 정보 (D)", "error", "missing", "식별 가능한 환자 정보가 누락되었습니다.")
    if not validity.has_suspect_drug:
        add_flag("e2b.drugs", "의심약물 (G.k)", "error", "missing", "최소 1개 이상의 의심약물이 필요합니다.")
    if not validity.has_adverse_event:
        add_flag("e2b.reactions", "이상사례 (E.i)", "error", "missing", "최소 1개 이상의 이상사례가 필요합니다.")
    if not validity.has_identifiable_reporter:
        add_flag("e2b.reporters", "보고자 정보 (C.2.r)", "error", "missing", "식별 가능한 보고자 정보가 누락되었습니다.")

    # 2. Administrative & key clinical field checks
    sr = e2b.safety_report
    if not sr.c_1_1_sender_case_id:
        add_flag("e2b.safety_report.c_1_1_sender_case_id", "보고자 케이스 ID (C.1.1)", "warning", "missing", "E2B(R3) XML 생성을 위해 C.1.1 케이스 고유 ID 입력이 필요합니다.")
    if not sr.c_1_4_first_received_date:
        add_flag("e2b.safety_report.c_1_4_first_received_date", "최초 입수일 (C.1.4)", "warning", "missing", "최초 보고 입수일(YYYYMMDD)이 미기재되었습니다.")
    if not sr.c_1_5_most_recent_info_date:
        add_flag("e2b.safety_report.c_1_5_most_recent_info_date", "최신 정보일 (C.1.5)", "warning", "missing", "최신 정보 입수일(YYYYMMDD)이 미기재되었습니다.")

    p = e2b.patient
    if not p.d_2_1_birth_date:
        add_flag("e2b.patient.d_2_1_birth_date", "환자 생년월일 (D.2.1)", "info", "missing", "원문에 생년월일이 미기재됨 (연령으로 대체 가능).")
    if p.d_5_sex is None:
        add_flag("e2b.patient.d_5_sex", "환자 성별 (D.5)", "warning", "missing", "환자 성별이 미기재되었습니다.")

    for idx, rx in enumerate(e2b.reactions):
        if not rx.e_i_4_start_date:
            add_flag(f"e2b.reactions[{idx}].e_i_4_start_date", f"이상사례 #{idx+1} 발현일 (E.i.4)", "warning", "missing", "이상사례 발현일이 미기재되었습니다.")
        if not rx.e_i_5_end_date:
            add_flag(f"e2b.reactions[{idx}].e_i_5_end_date", f"이상사례 #{idx+1} 종료일 (E.i.5)", "info", "missing", "이상사례 종료일이 미기재됨 (진행 중/회복 중인 경우 확인).")
        if not rx.meddra.verified_by_reviewer:
            add_flag(
                f"e2b.reactions[{idx}].meddra",
                f"이상사례 #{idx+1} MedDRA 코딩 (E.i.2.1)",
                "warning",
                "verification_required",
                "로컬 MedDRA 사전 미연동 상태입니다. 검토자가 LLT/PT 용어 및 코드(선택)를 확인·확정해 주세요.",
            )

    for idx, drug in enumerate(e2b.drugs):
        if drug.g_k_1_characterization == "1" and not any(s.substance_name for s in drug.g_k_2_3_r_substances):
            add_flag(
                f"e2b.drugs[{idx}].g_k_2_3_r_substances",
                f"의심약물 #{idx+1} 성분명 (G.k.2.3.r)",
                "warning",
                "missing",
                "PubMed 검색 및 E2B 보고를 위해 의심약물의 성분명(Active Substance)을 입력해 주세요.",
            )

    # 3. Merge LLM-detected unclear/missing notes
    for note in llm_notes or []:
        path = str(note.get("path") or "").strip()
        if not path:
            continue
        reason = note.get("reason") if note.get("reason") in ("missing", "unclear", "verification_required") else "unclear"
        add_flag(
            path=path,
            label=str(note.get("label") or path),
            severity="warning" if reason != "missing" else "info",
            reason=reason,
            message=str(note.get("message") or "원문 확인 필요"),
        )

    return flags


async def extract_case_from_pdf(
    pdf_bytes: bytes,
    filename: str,
    llm: BaseLLMProvider,
    *,
    is_sample_mode: bool = False,
) -> CaseRecord:
    """Parse SAE PDF and extract structured CaseRecord via the configured LLM provider."""
    pages, combined_text = parse_sae_pdf(pdf_bytes)

    raw_result = await llm.generate_json(
        EXTRACTION_SYSTEM_PROMPT,
        _build_extraction_user_prompt(combined_text),
        task_name="extract_case",
        context={"pdf_text": combined_text, "filename": filename},
    )

    e2b_payload = raw_result.get("e2b") or {}
    e2b = E2BR3Data.model_validate(e2b_payload)

    # Normalize MedDRA suggestions so unverified LLM outputs are explicitly flagged
    for rx in e2b.reactions:
        rx.meddra = normalize_meddra_coding(rx.meddra)

    # Default creation date if absent
    if not e2b.safety_report.c_1_2_creation_date:
        e2b.safety_report.c_1_2_creation_date = datetime.now(timezone.utc).strftime("%Y%m%d")

    narratives = CaseNarratives.model_validate(raw_result.get("narratives") or {})
    validity = evaluate_icsr_validity(e2b)
    flags = build_field_flags(e2b, validity, raw_result.get("unclear_or_missing_notes"))

    # Pre-populate seriousness criteria from extracted reactions
    serious_criteria: list[str] = []
    for rx in e2b.reactions:
        for label in rx.e_i_3_2_seriousness.active_labels():
            if label not in serious_criteria:
                serious_criteria.append(label)

    case_id = f"MRR-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid4().hex[:6].upper()}"
    record = CaseRecord(
        case_id=case_id,
        status="extracted",
        source_document=SourceDocumentMeta(
            filename=filename,
            is_sample_mode=is_sample_mode,
            page_count=len(pages),
            extracted_at=datetime.now(timezone.utc).isoformat(),
            llm_provider_used=llm.provider_name,
            llm_model_used=llm.model_name,
            raw_pages=pages,
        ),
        icsr_validity=validity,
        e2b=e2b,
        narratives=narratives,
        review_metadata=ReviewMetadata(field_flags=flags),
    )

    record.medical_assessment.seriousness.is_serious = bool(serious_criteria)
    record.medical_assessment.seriousness.criteria = serious_criteria
    return record


def refresh_case_checks(case: CaseRecord) -> CaseRecord:
    """Re-evaluate Valid ICSR 4-element status and field flags after HITL edits."""
    case.icsr_validity = evaluate_icsr_validity(case.e2b)
    case.review_metadata.field_flags = build_field_flags(case.e2b, case.icsr_validity)
    return case
