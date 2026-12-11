"""SAE Report extraction service: PDF -> E2B(R3) JSON + 4-element validity + deleted-row log + narratives."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app.schemas.assessment import MedicalAssessment
from app.schemas.case import (
    CaseNarratives,
    CaseRecord,
    FieldFlag,
    ICSRValidityCheck,
    ReviewMetadata,
    SourceDocumentMeta,
)
from app.schemas.e2b_r3 import E2BR3Data, MedDRACandidate
from app.services.cdms_parser import (
    compute_target_date_plus_days,
    is_cdms_9block_saer,
    parse_cdms_9block_saer,
)
from app.services.llm.base import BaseLLMProvider
from app.services.meddra_service import normalize_meddra_coding
from app.services.pdf_parser import parse_sae_pdf_detailed


EXTRACTION_SYSTEM_PROMPT = """You are a senior Pharmacovigilance (PV) Medical Reviewer and ICH E2B(R3) specialist.
Your task is to extract structured ICH E2B(R3) safety data from a CDMS SAE Report PDF text and tables.

CRITICAL DATA INTEGRITY RULES:
1. NEVER guess, infer, or fabricate any clinical lab value, date, age, dose, or MedDRA numeric code not explicitly present in the source text.
2. NEVER include rows listed under `EXCLUDED DELETED ROWS` (strikethrough / pink shaded deleted rows).
3. Radio/checkbox convention in Korean CDMS PDFs: `◉` and `☑` mean SELECTED; `○` and `☐` mean UNSELECTED.
4. Preserve partial unknown dates (`1950-05-UK`, `2013-UK-UK`) as YYYYMM or YYYY in E2B fields without fabricating missing days/months.
5. Split bilingual `국문[[English]]` terms cleanly into Korean and English fields.
6. For MedDRA LLT/PT recommendations: suggest 1-3 clinically accurate English LLT/PT/SOC candidates as non-binding suggestions for the reviewer, and keep `llt_code` / `pt_code` as `null`.
7. Write concise, medically accurate Case Narratives in both English (`h_1_case_narrative_en`) and Korean (`case_narrative_ko`) strictly reflecting documented facts.
8. Return a single JSON object with keys: `e2b`, `narratives`, and `unclear_or_missing_notes`.
"""


CDMS_ENRICHMENT_PROMPT = """You are a Pharmacovigilance Medical Writer & Coding Specialist.
A Korean CDMS SAE Report has already been deterministically parsed into structured JSON.
Enrich ONLY the following non-clinical-fact helper fields without altering any parsed clinical numbers, dates, or active drug lists:
1. `suspect_substances`: map each suspect product name to its English active ingredient(s) (e.g. `아토미브®정 10/10mg` -> `["Atorvastatin", "Ezetimibe"]`).
2. `meddra_candidates`: 1-3 English MedDRA LLT/PT/SOC candidate suggestions for the adverse event (keep codes `null`).
3. `h_1_case_narrative_en` and `case_narrative_ko`: polished medical narratives strictly adhering to the parsed facts.

Return ONLY valid JSON:
{
  "suspect_substances": {"<product_name>": ["<substance1>", ...]},
  "meddra_candidates": [{"llt_name": "...", "llt_code": null, "pt_name": "...", "pt_code": null, "soc_name": "...", "confidence": "high", "rationale": "..."}],
  "h_1_case_narrative_en": "...",
  "case_narrative_ko": "..."
}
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
        or bool(r.term_en)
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

    def add_flag(path: str, label: str, severity: str, reason: str, message: str) -> None:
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

    if not validity.has_identifiable_patient:
        add_flag("e2b.patient", "환자 정보 (D)", "error", "missing", "식별 가능한 환자 정보가 누락되었습니다.")
    if not validity.has_suspect_drug:
        add_flag("e2b.drugs", "의심약물 (G.k)", "error", "missing", "최소 1개 이상의 의심약물이 필요합니다.")
    if not validity.has_adverse_event:
        add_flag("e2b.reactions", "이상사례 (E.i)", "error", "missing", "최소 1개 이상의 이상사례가 필요합니다.")
    if not validity.has_identifiable_reporter:
        add_flag("e2b.reporters", "보고자 정보 (C.2.r)", "error", "missing", "식별 가능한 보고자 정보가 누락되었습니다.")

    sr = e2b.safety_report
    if not sr.c_1_1_sender_case_id:
        add_flag("e2b.safety_report.c_1_1_sender_case_id", "의뢰자 관리번호 / Case ID (C.1.1)", "warning", "missing", "E2B(R3) XML 생성을 위해 C.1.1 케이스 고유 ID 입력이 필요합니다.")
    if not sr.c_1_4_first_received_date:
        add_flag("e2b.safety_report.c_1_4_first_received_date", "최초 입수일 (C.1.4)", "warning", "missing", "최초 보고 입수일(YYYYMMDD)이 미기재되었습니다.")

    p = e2b.patient
    if p.d_2_1_birth_date_raw and "uk" in p.d_2_1_birth_date_raw.lower():
        add_flag("e2b.patient.d_2_1_birth_date", "환자 생년월일 부분 미상 (D.2.1)", "info", "unclear", f"원문 부분 날짜 '{p.d_2_1_birth_date_raw}' 보존됨 (E2B XML에는 '{p.d_2_1_birth_date}'로 출력).")
    elif not p.d_2_1_birth_date:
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
                "PubMed 검색 및 E2B 보고를 위해 의심약물의 영문 성분명(Active Substance)을 입력해 주세요.",
            )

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
    """Parse SAE PDF (with CDMS 9-block deterministic parser + LLM enrichment) into CaseRecord."""
    pages, deleted_rows, combined_text = parse_sae_pdf_detailed(pdf_bytes)

    llm_notes: list[dict[str, Any]] = []
    if is_cdms_9block_saer(pages):
        # 1. Deterministic high-precision extraction of all 9 Korean CDMS SAER blocks
        e2b, medical_assessment, narratives = parse_cdms_9block_saer(pages, filename=filename)

        # 2. Enrich MedDRA candidates, active substances (if missing), and narratives via LLM
        if llm.provider_name != "mock":
            try:
                enriched = await llm.generate_json(
                    CDMS_ENRICHMENT_PROMPT,
                    e2b.model_dump_json(indent=2),
                    task_name="enrich_cdms_case",
                    context={"e2b": e2b.model_dump()},
                )
                sub_map = enriched.get("suspect_substances") or {}
                for drug in e2b.drugs:
                    if drug.g_k_1_characterization == "1" and not drug.g_k_2_3_r_substances:
                        prod = drug.g_k_2_2_medicinal_product_name or ""
                        if prod in sub_map and isinstance(sub_map[prod], list):
                            from app.schemas.e2b_r3 import DrugSubstance
                            drug.g_k_2_3_r_substances = [
                                DrugSubstance(substance_name=str(s).strip())
                                for s in sub_map[prod]
                                if str(s).strip()
                            ]
                cands = enriched.get("meddra_candidates") or []
                if e2b.reactions and isinstance(cands, list) and cands:
                    e2b.reactions[0].meddra.candidates = [
                        MedDRACandidate.model_validate(c) for c in cands[:3] if isinstance(c, dict) and c.get("pt_name")
                    ]
                if enriched.get("h_1_case_narrative_en"):
                    narratives.h_1_case_narrative_en = str(enriched["h_1_case_narrative_en"])
                if enriched.get("case_narrative_ko"):
                    narratives.case_narrative_ko = str(enriched["case_narrative_ko"])
            except Exception:
                # Keep deterministic parse intact if LLM enrichment encounters transient quota/API issue
                pass
        else:
            # Populate clean non-binding MedDRA candidate suggestion for reviewer reference
            if e2b.reactions and e2b.reactions[0].term_en:
                ae_en = e2b.reactions[0].term_en
                e2b.reactions[0].meddra.candidates = [
                    MedDRACandidate(
                        llt_name=ae_en,
                        llt_code=None,
                        pt_name=ae_en,
                        pt_code=None,
                        soc_name="General disorders and administration site conditions" if ae_en.lower() == "chest pain" else None,
                        confidence="high",
                        rationale=f"CDMS 원문 영문 표기([[{ae_en}]])와 직접 일치하는 후보 용어 (검토자 최종 확인 필요)",
                    )
                ]
    else:
        # Generic non-CDMS SAE PDF -> full LLM structured extraction
        raw_result = await llm.generate_json(
            EXTRACTION_SYSTEM_PROMPT,
            _build_extraction_user_prompt(combined_text),
            task_name="extract_case",
            context={"pdf_text": combined_text, "filename": filename},
        )
        e2b = E2BR3Data.model_validate(raw_result.get("e2b") or {})
        narratives = CaseNarratives.model_validate(raw_result.get("narratives") or {})
        llm_notes = raw_result.get("unclear_or_missing_notes") or []
        medical_assessment = MedicalAssessment()

        serious_criteria: list[str] = []
        for rx in e2b.reactions:
            for label in rx.e_i_3_2_seriousness.active_labels():
                if label not in serious_criteria:
                    serious_criteria.append(label)
        medical_assessment.seriousness.is_serious = bool(serious_criteria)
        medical_assessment.seriousness.criteria = serious_criteria

    for rx in e2b.reactions:
        rx.meddra = normalize_meddra_coding(rx.meddra)

    if not e2b.safety_report.c_1_2_creation_date:
        e2b.safety_report.c_1_2_creation_date = datetime.now(timezone.utc).strftime("%Y%m%d")

    validity = evaluate_icsr_validity(e2b)
    flags = build_field_flags(e2b, validity, llm_notes)

    case_id = f"MRR-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid4().hex[:6].upper()}"
    return CaseRecord(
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
            deleted_rows=deleted_rows,
        ),
        icsr_validity=validity,
        e2b=e2b,
        medical_assessment=medical_assessment,
        narratives=narratives,
        review_metadata=ReviewMetadata(field_flags=flags),
    )


def refresh_case_checks(case: CaseRecord) -> CaseRecord:
    """Re-evaluate Valid ICSR 4-element status, field flags, and auto-calculated 15d target date after HITL edits."""
    case.icsr_validity = evaluate_icsr_validity(case.e2b)
    case.review_metadata.field_flags = build_field_flags(case.e2b, case.icsr_validity)
    # Keep 15-day target date synced if sponsor awareness date is set and target date is blank
    sr = case.e2b.safety_report
    base_aware = sr.sponsor_awareness_date or sr.investigator_awareness_date or sr.c_1_4_first_received_date
    if base_aware and not case.medical_assessment.reporting_timeline.target_date_15d:
        case.medical_assessment.reporting_timeline.target_date_15d = compute_target_date_plus_days(base_aware, 15)
    return case
