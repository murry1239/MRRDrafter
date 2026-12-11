"""SAE Report extraction service: PDF -> Clean Markdown -> AI E2B(R3) Extraction -> Validated CaseRecord.

Architecture (3rd-spec EDC-agnostic design):
1. `parse_sae_pdf_detailed` converts ANY vendor/protocol SAE Report PDF into clean
   GitHub-Flavored Markdown while automatically excluding strikethrough/pink-shaded
   deleted rows and logging them in `deleted_rows`.
2. When an LLM API key (e.g. GEMINI_API_KEY) is active, the AI reads the clean
   Markdown directly and extracts the canonical ICH E2B(R3) JSON regardless of
   where each EDC vendor/protocol places columns or fields — especially accurately
   distinguishing Suspect (G.k.1='1') vs Concomitant (G.k.1='2') drugs and active
   substances.
3. When running in zero-key Mock mode, falls back cleanly to the deterministic
   CDMS parser (`cdms_parser.py`) or `MockLLMProvider`.
4. Both ICH E2B(R3) XML and PV08B-V03 MRR (.docx) are generated from this single
   canonical E2B(R3) + Medical Assessment model.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app.schemas.assessment import (
    ExpectednessAssessment,
    MedicalAssessment,
    RelatednessAssessment,
    ReportingTimeline,
    SectionBMedicalReview,
    SeriousnessAssessment,
)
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
    format_institution_with_hash,
    is_cdms_9block_saer,
    lookup_known_substances,
    map_route_to_e2b_code,
    parse_cdms_9block_saer,
)
from app.services.llm.base import BaseLLMProvider
from app.services.meddra_service import normalize_meddra_coding
from app.services.pdf_parser import parse_sae_pdf_detailed


EXTRACTION_SYSTEM_PROMPT = """You are a senior Pharmacovigilance (PV) Medical Reviewer and ICH E2B(R3) specialist.
You are given an SAE Report PDF that has been converted into clean Markdown (text + GFM tables).
Different EDC vendors and clinical study protocols place tables, headers, and columns in different positions — read the table headers and labels semantically rather than assuming fixed positions.

CRITICAL EXTRACTION & DATA INTEGRITY RULES:
1. NEVER guess, infer, or fabricate any clinical lab value, date, age, dose, or MedDRA numeric code not explicitly present in the Markdown. If missing or blank, output `null`.
2. NEVER include rows listed under `EXCLUDED DELETED ROWS` (strikethrough / pink-shaded deleted rows).
3. Radio/checkbox symbols: `◉` and `☑` (or `■`) mean SELECTED; `○` and `☐` (or `□`) mean UNSELECTED.
4. DRUG ROLE CLASSIFICATION (`g_k_1_characterization`) — VERY IMPORTANT:
   - Read both the section title (e.g. `의약품등 정보` / `Suspect Drug` / `연구 의약품` vs `병용약물 정보` / `Concomitant Medication`) AND any role column (`의심`/`Suspect` vs `병용`/`Concomitant` vs `상호작용`/`Interacting`).
   - Output `"1"` for Suspect drugs, `"2"` for Concomitant drugs, `"3"` for Interacting drugs, `"4"` for Not Administered.
   - Always extract the clean product name (`g_k_2_2_medicinal_product_name`) without narrow-column line-break artifacts, AND provide English active ingredient(s) in `g_k_2_3_r_substances` (e.g. `아토미브정 10/10mg` -> `Atorvastatin`, `Ezetimibe`) so PubMed literature search works accurately.
   - Map administration route to standard ICH E2B(R3) `route_e2b_code` (`048` for Oral/PO/경구, `042` for Intravenous/IV/정맥, `058` for Subcutaneous/SC/피하, `030` for Intramuscular/IM/근육, `061` for Topical/외용).
   - Clean concomitant indication prefixes like `병력(4^협심증[[Angina pectoris]])` into `indication_ko="협심증"`, `indication_en="Angina pectoris"`.
5. BILINGUAL TERMS & PARTIAL DATES:
   - Split `국문[[English]]` into `term_ko`/`term_en` (or `condition_ko`/`condition_en`).
   - Preserve partial unknown dates (`1950-05-UK`, `2013-UK-UK`) in `*_raw` (lowercase `uk`) and normalize E2B date fields to valid precision (`195005`, `2013`) WITHOUT inventing missing days/months.
6. INVESTIGATOR CAUSALITY (`investigator_causality_who_umc` & `investigator_causality_binary`):
   - `확실함` -> `"Certain"` / `"Related"`
   - `상당히 확실함` -> `"Probable / Likely"` / `"Related"`
   - `가능함` -> `"Possible"` / `"Related"`
   - `평가 곤란` -> `"Conditional / Unclassified"` / `"Related"`
   - `평가 불가` -> `"Unassessable / Unclassifiable"` / `"Related"`
   - `가능성 적음` -> `"Unlikely"` / `"Not Related"`
7. LAB TESTS (`tests_and_procedures`):
   - Sort ascending by `f_r_1_test_date`. Split numeric value & unit (`17.3(ng/mL)` -> value `"17.3"`, unit `"ng/mL"`), normal low/high (`0-3.61` -> `"0"`, `"3.61"`), and place qualitative results (e.g. `Insignificant stenosis`) in `f_r_3_4_unstructured_result`.
8. MEDDRA CANDIDATES: Suggest 1-3 English LLT/PT/SOC candidates as non-binding reference for the reviewer; keep `llt_code` and `pt_code` as `null`.
9. NARRATIVES & TIMELINE:
   - Extract chronological `clinical_course_timeline` bullets (e.g. `YYYY-MM-DD: ...`) and `investigator_opinion` from the SAE clinical course description.
   - Write concise, accurate English (`h_1_case_narrative_en`) and Korean (`case_narrative_ko`) Case Narratives strictly from documented facts.
10. Return ONLY a single valid JSON object with keys: `e2b`, `narratives`, and `unclear_or_missing_notes`.
"""


def _build_extraction_user_prompt(pdf_markdown: str, filename: str) -> str:
    schema_hint = E2BR3Data.model_json_schema()
    return (
        f"Source filename: {filename}\n"
        "Convert the following SAE Report Markdown into canonical ICH E2B(R3) JSON, "
        "MedDRA LLT/PT candidate suggestions, and bilingual (EN/KO) Case Narratives.\n\n"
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
        f"E2BR3Data JSON Schema:\n{schema_hint}\n\n"
        f"--- SAE REPORT MARKDOWN ---\n{pdf_markdown}\n--- END OF MARKDOWN ---"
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
    if not (sr.management_no or sr.c_1_1_sender_case_id):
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


def _postprocess_extracted_e2b(e2b: E2BR3Data) -> MedicalAssessment:
    """Normalize extracted E2B fields (route codes, institution #, sorted labs, 15d target date) and seed MedicalAssessment."""
    if e2b.study.institution_name_no:
        e2b.study.institution_name_no = format_institution_with_hash(e2b.study.institution_name_no)

    if e2b.study.c_5_3_sponsor_study_number:
        e2b.safety_report.report_source = "solicited"
        if not e2b.safety_report.c_1_3_report_type:
            e2b.safety_report.c_1_3_report_type = "2"

    if e2b.safety_report.management_no and not e2b.safety_report.c_1_1_sender_case_id:
        e2b.safety_report.c_1_1_sender_case_id = e2b.safety_report.management_no
    elif e2b.safety_report.c_1_1_sender_case_id and not e2b.safety_report.management_no:
        e2b.safety_report.management_no = e2b.safety_report.c_1_1_sender_case_id

    if e2b.safety_report.investigator_awareness_date and not e2b.safety_report.sponsor_awareness_date:
        e2b.safety_report.sponsor_awareness_date = e2b.safety_report.investigator_awareness_date

    # Sort labs ascending by test date
    e2b.tests_and_procedures.sort(
        key=lambda lb: (lb.f_r_1_test_date or "99999999", lb.f_r_2_1_test_name or "")
    )

    # Enrich missing route codes & known substances
    for drug in e2b.drugs:
        if not drug.g_k_2_3_r_substances and drug.g_k_2_2_medicinal_product_name:
            drug.g_k_2_3_r_substances = lookup_known_substances(drug.g_k_2_2_medicinal_product_name)
        for dos in drug.g_k_4_r_dosage:
            if not dos.route_e2b_code and dos.route:
                dos.route_e2b_code = map_route_to_e2b_code(dos.route)

    # Normalize MedDRA suggestions
    for rx in e2b.reactions:
        rx.meddra = normalize_meddra_coding(rx.meddra)

    if not e2b.safety_report.c_1_2_creation_date:
        e2b.safety_report.c_1_2_creation_date = datetime.now(timezone.utc).strftime("%Y%m%d")

    # Seed MedicalAssessment & Section B prefill from extracted E2B
    rx0 = e2b.reactions[0] if e2b.reactions else None
    criteria: list[str] = []
    for rx in e2b.reactions:
        for lbl in rx.e_i_3_2_seriousness.active_labels():
            if lbl not in criteria:
                criteria.append(lbl)

    inv_who = rx0.investigator_causality_who_umc if rx0 else None
    inv_bin = rx0.investigator_causality_binary if rx0 else None
    aware = (
        e2b.safety_report.sponsor_awareness_date
        or e2b.safety_report.investigator_awareness_date
        or e2b.safety_report.c_1_4_first_received_date
    )
    target_15d = compute_target_date_plus_days(aware, 15)
    suspect = next((d for d in e2b.drugs if d.g_k_1_characterization in ("1", "3")), None)
    suspect_name = (suspect.g_k_2_2_medicinal_product_name if suspect else None) or "의심약물"

    return MedicalAssessment(
        seriousness=SeriousnessAssessment(
            is_serious=bool(criteria),
            criteria=criteria,
            rationale=(
                f"{(rx0.term_en or rx0.e_i_1_1a_verbatim_term) if rx0 else '이상사례'}은(는) "
                f"{', '.join(criteria)} 기준에 해당하여 중대한 이상사례(SAE)로 평가됨."
                if criteria
                else ""
            ),
        ),
        relatedness=RelatednessAssessment(
            primary_scale="WHO-UMC",
            who_umc_category=inv_who,  # type: ignore[arg-type]
            binary_category=(inv_bin if inv_bin in ("Related", "Not Related") else None),
            rationale="",
        ),
        expectedness=ExpectednessAssessment(
            category="Undetermined",
            reference_type="Product Information",
            reference_document=f"{suspect_name} 최신 허가사항 (Product Information) 확인 필요",
            rationale=f"본 SAE의 예측성(Expectedness)은 {suspect_name} 최신 허가사항을 참고하여 검토자가 최종 판단함.",
        ),
        reporting_timeline=ReportingTimeline(
            regulatory_applicable=True,
            regulatory_agency="MFDS",
            timeline_type="15_days",
            target_date_15d=target_15d,
        ),
        section_b_review=SectionBMedicalReview(
            who_umc_category=inv_who,  # type: ignore[arg-type]
            binary_category=(inv_bin if inv_bin in ("Related", "Not Related") else None),
            expectedness=None,
            followup_required=False,
            comments="",
        ),
    )


async def extract_case_from_pdf(
    pdf_bytes: bytes,
    filename: str,
    llm: BaseLLMProvider,
    *,
    is_sample_mode: bool = False,
) -> CaseRecord:
    """Convert SAE PDF -> Clean Markdown -> AI E2B(R3) JSON extraction (with zero-key fallback)."""
    pages, deleted_rows, markdown_text = parse_sae_pdf_detailed(pdf_bytes)

    llm_notes: list[dict[str, Any]] = []
    used_ai_primary = False

    # 1. AI-FIRST PIPELINE: When a real LLM (Gemini/OpenAI/Anthropic) is configured,
    #    ALWAYS extract E2B(R3) semantically from the clean Markdown so ANY EDC/protocol layout works!
    if llm.provider_name != "mock":
        try:
            raw_result = await llm.generate_json(
                EXTRACTION_SYSTEM_PROMPT,
                _build_extraction_user_prompt(markdown_text, filename),
                task_name="extract_case",
                context={"pdf_text": markdown_text, "filename": filename},
            )
            e2b = E2BR3Data.model_validate(raw_result.get("e2b") or {})
            narratives = CaseNarratives.model_validate(raw_result.get("narratives") or {})
            llm_notes = raw_result.get("unclear_or_missing_notes") or []
            medical_assessment = _postprocess_extracted_e2b(e2b)
            used_ai_primary = True
        except Exception as exc:
            llm_notes.append(
                {
                    "path": "llm.extraction",
                    "label": "AI 추출 폴백 알림",
                    "reason": "verification_required",
                    "message": f"AI({llm.provider_name}) 호출 중 오류가 발생하여 로컬 파서로 폴백했습니다: {exc}",
                }
            )

    # 2. Zero-key Mock / Fallback path
    if not used_ai_primary:
        if is_cdms_9block_saer(pages):
            e2b, medical_assessment, narratives = parse_cdms_9block_saer(pages, filename=filename)
            if e2b.reactions and e2b.reactions[0].term_en:
                ae_en = e2b.reactions[0].term_en
                e2b.reactions[0].meddra.candidates = [
                    MedDRACandidate(
                        llt_name=ae_en,
                        llt_code=None,
                        pt_name=ae_en,
                        pt_code=None,
                        soc_name="General disorders and administration site conditions"
                        if ae_en.lower() == "chest pain"
                        else None,
                        confidence="high",
                        rationale=f"CDMS 원문 영문 표기([[{ae_en}]])와 직접 일치하는 후보 용어 (검토자 최종 확인 필요)",
                    )
                ]
        else:
            raw_result = await llm.generate_json(
                EXTRACTION_SYSTEM_PROMPT,
                _build_extraction_user_prompt(markdown_text, filename),
                task_name="extract_case",
                context={"pdf_text": markdown_text, "filename": filename},
            )
            e2b = E2BR3Data.model_validate(raw_result.get("e2b") or {})
            narratives = CaseNarratives.model_validate(raw_result.get("narratives") or {})
            llm_notes.extend(raw_result.get("unclear_or_missing_notes") or [])
            medical_assessment = _postprocess_extracted_e2b(e2b)

    for rx in e2b.reactions:
        rx.meddra = normalize_meddra_coding(rx.meddra)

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
            markdown_text=markdown_text,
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
    sr = case.e2b.safety_report
    base_aware = sr.sponsor_awareness_date or sr.investigator_awareness_date or sr.c_1_4_first_received_date
    if base_aware and not case.medical_assessment.reporting_timeline.target_date_15d:
        case.medical_assessment.reporting_timeline.target_date_15d = compute_target_date_plus_days(base_aware, 15)
    return case
