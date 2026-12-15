"""SAE Report extraction service: PDF -> Clean Markdown -> AI + Header-Driven Hybrid E2B(R3) Extraction.

Design for multi-EDC / large-table (88+ concomitant drugs) reliability:
1. `parse_sae_pdf_detailed` converts ANY vendor/protocol SAE PDF into clean GFM
   Markdown while excluding strikethrough/pink-shaded deleted rows into `deleted_rows`.
2. When an LLM (Gemini / ChatGPT / Claude) is active:
   - Extracts canonical ICH E2B(R3) JSON semantically from the Markdown (splitting
     large concomitant-medication sections into compact chunks if needed so 88+
     drugs never hit output token limits).
   - Cross-validates against the header-driven deterministic CDMS parser so that:
     * Large multi-page concomitant drug lists (`[의약품등 정보_병용]`, `H. 병용약물 정보`)
       are NEVER silently dropped due to LLM truncation.
     * Checked seriousness criteria (`입원 또는 입원기간의 연장이 필요한 경우`),
       institution name, investigator/reporter name, and `Subject No.` are always captured.
3. When no API key is configured (Mock mode), uses the header-driven CDMS parser
   directly (works across multiple EDC column layouts without fixed column indices).
"""

from __future__ import annotations

import re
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
from app.schemas.e2b_r3 import DrugDosage, DrugIndication, DrugItem, DrugSubstance, E2BR3Data, MedDRACandidate
from app.services.cdms_parser import (
    clean_substance_name,
    compute_target_date_plus_days,
    format_institution_with_hash,
    is_cdms_9block_saer,
    lookup_known_substances,
    map_route_to_e2b_code,
    parse_cdms_9block_saer,
)
from app.services.label_form_parser import parse_label_form
from app.services.layout_profiles import UnsupportedLayoutError, compute_coverage, detect_profile
from app.services.llm.base import BaseLLMProvider
from app.services.meddra_service import normalize_meddra_coding
from app.services.pdf_parser import parse_sae_pdf_detailed


EXTRACTION_SYSTEM_PROMPT = """You are a senior Pharmacovigilance (PV) Medical Reviewer and ICH E2B(R3) specialist.
You are given an SAE Report PDF converted into clean Markdown (text + GFM tables).
Different EDC vendors and clinical study protocols place columns and labels in different positions — ALWAYS match values strictly by their column header / field label, NEVER by positional guesswork.

CRITICAL KOREAN EDC & DATA INTEGRITY RULES:
1. NEVER fabricate clinical values, dates, ages, or MedDRA numeric codes. Missing/blank fields MUST be `null`.
2. NEVER include rows under `EXCLUDED DELETED ROWS` (strikethrough / pink-shaded deleted rows).
3. Radio/checkbox symbols: `◉`, `☑`, `■`, `✔`, `✓`, `●` mean SELECTED; `○`, `☐`, `□` mean UNSELECTED.
4. STUDY / REPORTER / SUBJECT MAPPING:
   - `기관명` / `기관명/No.` / `실시기관` -> populate BOTH `study.institution_name_no` AND `reporters[0].c_2_r_2_1_organization`.
   - `조사자` / `조사자명` / `연구책임자` / `연구책임자 이름` -> populate BOTH `study.principal_investigator` AND `reporters[0].c_2_r_1_4_family_name`.
   - `Subject No.` / `대상자번호` / `연구대상자 번호` -> populate `study.subject_id` AND `patient.d_1_patient_id`.
5. MEDICAL HISTORY (`patient.d_7_1_r_medical_history`):
   - Extract the actual disease/condition name (`condition_verbatim`, `condition_ko`, `condition_en`) along with start/end dates.
   - Map `현병력` (ongoing) -> `continuing: true`; `과거병력` (past/resolved) -> `continuing: false`.
6. DRUGS (`drugs`) — ZERO COLUMN SHIFTING:
   - Suspect drugs come from `[의약품등 정보_의심]` or `G. 의약품등 정보` (`g_k_1_characterization = "1"`).
   - Concomitant drugs come from `[의약품등 정보_병용]` or `H. 병용약물 정보` (`g_k_1_characterization = "2"`).
   - `g_k_2_2_medicinal_product_name` MUST be the `[제품명]` / `[의약품명]` value (NEVER put `"의심"` or `"병용"` as the product name!).
   - `g_k_2_3_r_substances`: extract active substance name(s). If Korean ingredient name appears inside product name, write it WITHOUT extraneous spaces. Also provide English active substance name(s) when known for PubMed searching.
   - `g_k_4_r_dosage[0].dosage_text`: combine `[1회투여량]` + `[투여횟수 및 빈도]` (NEVER put start date into dosage_text!).
   - `g_k_4_r_dosage[0].start_date` = `[투여시작일]`, `end_date` = `[투여종료일]`, `route` = `[투여 경로]` (with ICH `route_e2b_code`: `048` Oral, `042` IV, `058` SC, `030` IM, `061` Topical).
   - `g_k_7_r_indications`: `[투여목적]` / `[적응증]` (strip prefixes like `병력(4^...`), NEVER put dose into indication!
   - `g_k_8_action_taken`: map `[의약품 등에 대한 조치]` (`1`=중단, `2`=감량, `3`=증량, `4`=투여량 유지, `9`=해당없음, `0`=모름).
7. SERIOUSNESS CRITERIA (`reactions[].e_i_3_2_seriousness`):
   - Check every criterion carefully regardless of spacing (e.g. `입원 또는 입원기간의 연장이 필요한 경우` or `입원 또는 입원 기간의 연장이 필요한 경우` -> `hospitalization: true`).
8. LAB TESTS (`tests_and_procedures`):
   - Match columns strictly by header: `검사일` (`YYYYMMDD`), `검사항목` (`f_r_2_1_test_name`), `검사결과(단위)` (split numeric value into `f_r_3_2_result_value` and unit into `f_r_3_3_result_unit`, or qualitative text into `f_r_3_4_unstructured_result`), `상세내용(정상범위 등)` (`f_r_4_normal_low` / `f_r_5_normal_high` / `f_r_6_comments`).
   - Sort ascending by `f_r_1_test_date`.
9. MEDDRA CANDIDATES & BILINGUAL NARRATIVES:
   - Suggest 1-3 English MedDRA LLT/PT/SOC candidates (keep `llt_code` and `pt_code` as `null`).
   - Write concise, accurate English (`h_1_case_narrative_en`) and Korean (`case_narrative_ko`) narratives strictly reflecting documented facts.
10. Return ONLY a single valid JSON object with keys: `e2b`, `narratives`, and `unclear_or_missing_notes`.
"""


CONCOM_CHUNK_SYSTEM_PROMPT = """You are a Pharmacovigilance data extraction specialist.
Extract ALL concomitant medication rows from the provided Markdown table chunk without skipping any row and without shifting columns.
Rules:
- `product_name`: value from `[제품명]`/`[의약품명]` (NEVER `"병용"`).
- `substance_name`: ingredient name without stray spaces (null if not present).
- `indication_ko` / `indication_en`: cleaned `[투여목적]`/`[적응증]` (strip prefixes like `병력(4^...`).
- `dose_value`, `dose_unit`, `frequency_text`: from `[1회투여량]`, `[단위]`, `[투여횟수 및 빈도]`.
- `start_date`, `end_date`: normalized `YYYYMMDD`/`YYYYMM`/`YYYY` (null if blank).
- `ongoing`: true if checked (`☑`/`■`/`Y`), false if unchecked, null if absent.
- `route`: from `[투여경로]`.
- `action_taken`: ICH code (`1` withdrawn, `2` reduced, `3` increased, `4` not changed, `9` N/A, `0` unknown, or null).
Return ONLY valid JSON: `{"concomitant_drugs": [...]}`.
"""


def _build_extraction_user_prompt(pdf_markdown: str, filename: str, *, skip_large_concom: bool = False) -> str:
    schema_hint = E2BR3Data.model_json_schema()
    extra_note = (
        "\nNOTE: Large concomitant-drug tables are extracted separately in Stage 2; "
        "focus on all core case fields, medical history, adverse events, labs, and SUSPECT drugs.\n"
        if skip_large_concom
        else ""
    )
    return (
        f"Source filename: {filename}\n"
        "Convert the following SAE Report Markdown into canonical ICH E2B(R3) JSON, "
        "MedDRA LLT/PT candidate suggestions, and bilingual (EN/KO) Case Narratives."
        f"{extra_note}\n\n"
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


def _split_concomitant_markdown(markdown_text: str) -> tuple[str, list[str]]:
    """If Markdown contains a huge concomitant-drug section (>20 lines), split it into core + 25-row chunks."""
    m = re.search(
        r"(?=(?:^|\n)(?:#+\s*)?(?:H\.\s*병용약물\s*정보|\[?의약품등\s*정보_병용\]?|병용약물\s*정보))",
        markdown_text,
    )
    if not m:
        return markdown_text, []

    concom_start = m.start()
    concom_part = markdown_text[concom_start:]
    # Preserve investigator signature / excluded deleted rows at the end inside core_md
    tail_match = re.search(r"\n(?:연구책임자\s*서명|조사자\s*서명|##\s*EXCLUDED\s*DELETED\s*ROWS)", concom_part)
    tail_text = ""
    if tail_match:
        tail_text = concom_part[tail_match.start() :]
        concom_only = concom_part[: tail_match.start()]
    else:
        concom_only = concom_part

    table_data_lines = [ln for ln in concom_only.splitlines() if ln.startswith("|") and "| --- |" not in ln]
    if len(table_data_lines) <= 20:
        return markdown_text, []

    core_md = markdown_text[:concom_start] + "\n\n[Concomitant medications omitted here — extracted in Stage 2 chunks]\n" + tail_text

    # Build 25-row Markdown chunks retaining the table header line
    header_line = table_data_lines[0]
    sep_line = "| " + " | ".join(["---"] * max(1, header_line.count("|") - 1)) + " |"
    row_lines = [ln for ln in table_data_lines[1:] if ln != header_line]
    chunks: list[str] = []
    chunk_size = 25
    for i in range(0, len(row_lines), chunk_size):
        batch = row_lines[i : i + chunk_size]
        chunks.append("\n".join([header_line, sep_line, *batch]))
    return core_md, chunks


async def _extract_concomitant_chunks_via_llm(
    chunks: list[str],
    llm: BaseLLMProvider,
    start_index: int = 2,
) -> list[DrugItem]:
    extracted: list[DrugItem] = []
    for chunk in chunks:
        res = await llm.generate_json(
            CONCOM_CHUNK_SYSTEM_PROMPT,
            f"Extract all concomitant drugs from this table chunk:\n\n{chunk}",
            task_name="extract_concom_chunk",
        )
        for raw in res.get("concomitant_drugs") or []:
            if not isinstance(raw, dict):
                continue
            prod = str(raw.get("product_name") or "").strip()
            if not prod or prod in ("병용", "의심"):
                continue
            sub_clean = clean_substance_name(raw.get("substance_name"))
            subs = [DrugSubstance(substance_name=sub_clean)] if sub_clean else lookup_known_substances(prod)
            dose_val = str(raw.get("dose_value") or "").strip() or None
            dose_unit = str(raw.get("dose_unit") or "").strip() or None
            freq = str(raw.get("frequency_text") or "").strip() or None
            dosage_text = " ".join(p for p in [f"{dose_val or ''}{dose_unit or ''}".strip(), freq or ""] if p) or None
            route = str(raw.get("route") or "").strip() or None
            ind_ko = str(raw.get("indication_ko") or "").strip() or None
            ind_en = str(raw.get("indication_en") or "").strip() or None
            act = str(raw.get("action_taken") or "").strip() or None
            if act not in ("0", "1", "2", "3", "4", "9"):
                act = None

            extracted.append(
                DrugItem(
                    id=f"drug-{start_index + len(extracted)}",
                    g_k_1_characterization="2",
                    g_k_2_2_medicinal_product_name=prod,
                    g_k_2_3_r_substances=subs,
                    g_k_4_r_dosage=[
                        DrugDosage(
                            dose_value=dose_val,
                            dose_unit=dose_unit,
                            frequency_text=freq,
                            start_date=str(raw.get("start_date") or "").strip() or None,
                            end_date=str(raw.get("end_date") or "").strip() or None,
                            ongoing=raw.get("ongoing") if isinstance(raw.get("ongoing"), bool) else None,
                            route=route,
                            route_e2b_code=map_route_to_e2b_code(route),
                            dosage_text=dosage_text,
                        )
                    ],
                    g_k_7_r_indications=[
                        DrugIndication(
                            verbatim=ind_ko or ind_en,
                            indication_ko=ind_ko,
                            indication_en=ind_en,
                            meddra_pt_name=ind_en,
                        )
                    ]
                    if (ind_ko or ind_en)
                    else [],
                    g_k_8_action_taken=act,  # type: ignore[arg-type]
                )
            )
    return extracted


def evaluate_icsr_validity(e2b: E2BR3Data) -> ICSRValidityCheck:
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
                "PubMed 검색 및 E2B 보고를 위해 의심약물의 성분명(Active Substance)을 입력해 주세요.",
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


def _merge_header_parsed_safety_net(ai_e2b: E2BR3Data, det_e2b: E2BR3Data) -> None:
    """Fill critical omissions if AI missed fields that the header-driven CDMS parser cleanly found."""
    # Institution & Investigator / Reporter alignment
    if not ai_e2b.study.institution_name_no and det_e2b.study.institution_name_no:
        ai_e2b.study.institution_name_no = det_e2b.study.institution_name_no
    if not ai_e2b.study.principal_investigator and det_e2b.study.principal_investigator:
        ai_e2b.study.principal_investigator = det_e2b.study.principal_investigator
    if not ai_e2b.study.subject_id and det_e2b.study.subject_id:
        ai_e2b.study.subject_id = det_e2b.study.subject_id

    if ai_e2b.reporters and det_e2b.reporters:
        if not ai_e2b.reporters[0].c_2_r_2_1_organization and ai_e2b.study.institution_name_no:
            ai_e2b.reporters[0].c_2_r_2_1_organization = ai_e2b.study.institution_name_no
        if not ai_e2b.reporters[0].c_2_r_1_4_family_name and ai_e2b.study.principal_investigator:
            ai_e2b.reporters[0].c_2_r_1_4_family_name = ai_e2b.study.principal_investigator
    elif not ai_e2b.reporters and det_e2b.reporters:
        ai_e2b.reporters = det_e2b.reporters

    # Preserve checked seriousness checkboxes found deterministically
    if ai_e2b.reactions and det_e2b.reactions:
        ai_s = ai_e2b.reactions[0].e_i_3_2_seriousness
        det_s = det_e2b.reactions[0].e_i_3_2_seriousness
        for field in ("death", "life_threatening", "hospitalization", "disability", "congenital_anomaly", "other_medically_important"):
            if getattr(det_s, field) is True and not getattr(ai_s, field):
                setattr(ai_s, field, True)

    # Preserve concomitant drugs if AI truncated or missed large concomitant lists (e.g., 88 rows)
    ai_concom = [d for d in ai_e2b.drugs if d.g_k_1_characterization == "2"]
    det_concom = [d for d in det_e2b.drugs if d.g_k_1_characterization == "2"]
    if len(det_concom) > len(ai_concom) and (len(ai_concom) == 0 or len(det_concom) >= len(ai_concom) * 2):
        ai_non_concom = [d for d in ai_e2b.drugs if d.g_k_1_characterization != "2"]
        ai_e2b.drugs = ai_non_concom + det_concom
        for idx, d in enumerate(ai_e2b.drugs, start=1):
            d.id = f"drug-{idx}"


def _postprocess_extracted_e2b(e2b: E2BR3Data) -> MedicalAssessment:
    if e2b.study.institution_name_no:
        e2b.study.institution_name_no = format_institution_with_hash(e2b.study.institution_name_no)

    if e2b.reporters:
        if not e2b.reporters[0].c_2_r_2_1_organization and e2b.study.institution_name_no:
            e2b.reporters[0].c_2_r_2_1_organization = e2b.study.institution_name_no
        if not e2b.reporters[0].c_2_r_1_4_family_name and e2b.study.principal_investigator:
            e2b.reporters[0].c_2_r_1_4_family_name = e2b.study.principal_investigator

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

    e2b.tests_and_procedures.sort(
        key=lambda lb: (lb.f_r_1_test_date or "99999999", lb.f_r_2_1_test_name or "")
    )

    for drug in e2b.drugs:
        for sub in drug.g_k_2_3_r_substances:
            if sub.substance_name:
                sub.substance_name = clean_substance_name(sub.substance_name)
        if not drug.g_k_2_3_r_substances and drug.g_k_2_2_medicinal_product_name:
            drug.g_k_2_3_r_substances = lookup_known_substances(drug.g_k_2_2_medicinal_product_name)
        for dos in drug.g_k_4_r_dosage:
            if not dos.route_e2b_code and dos.route:
                dos.route_e2b_code = map_route_to_e2b_code(dos.route)

    for rx in e2b.reactions:
        rx.meddra = normalize_meddra_coding(rx.meddra)

    if not e2b.safety_report.c_1_2_creation_date:
        e2b.safety_report.c_1_2_creation_date = datetime.now(timezone.utc).strftime("%Y%m%d")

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


def _clean_opt(val: str | None) -> Optional[str]:
    s = (val or "").strip()
    if not s or s.lower() in ("not reported", "not reported (ongoing)", "n/a", "na", "none", "-", "unknown"):
        return None
    return s


def _norm_en_date(val: str | None) -> Optional[str]:
    s = _clean_opt(val)
    if not s:
        return None
    m = re.match(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$", s)
    if m:
        return f"{m.group(1)}{m.group(2).zfill(2)}{m.group(3).zfill(2)}"
    m2 = re.match(r"^(\d{4})[-/.](\d{1,2})$", s)
    if m2:
        return f"{m2.group(1)}{m2.group(2).zfill(2)}"
    m3 = re.match(r"^(\d{4})$", s)
    if m3:
        return m3.group(1)
    return None


def _parse_general_sae_pdf_local(
    pages: list[Any],
    filename: str,
) -> tuple[E2BR3Data, MedicalAssessment, CaseNarratives]:
    """100% local pure-Python parser for general/English structured SAE PDFs (Zero-AI & Zero-PII)."""
    from app.schemas.e2b_r3 import (
        DrugDosage,
        DrugIndication,
        DrugReactionAssessment,
        MedDRACoding,
        MedicalHistoryItem,
        PatientInfo,
        ReactionItem,
        ReporterInfo,
        SafetyReportInfo,
        SeriousnessCriteria,
        StudyInfo,
        TestResultItem,
    )
    from app.services.excel_parser import (
        _extract_substances_from_product,
        _map_action_taken,
        _map_causality,
        _map_outcome,
        _parse_seriousness,
        build_deterministic_narratives,
    )

    kv: dict[str, str] = {}
    patient_row: dict[str, str] = {}
    mh_rows: list[dict[str, str]] = []
    drug_rows: list[dict[str, str]] = []
    ae_rows: list[dict[str, str]] = []
    lab_rows: list[dict[str, str]] = []

    for p in pages:
        for tbl in p.tables:
            if not tbl:
                continue
            hdr = [c.strip().lower() for c in tbl[0]]
            # 4-col KV table: Field | Value | Field | Value
            if len(hdr) >= 4 and hdr[0] == "field" and hdr[1] == "value":
                for row in tbl[1:]:
                    for i in range(0, len(row) - 1, 2):
                        k = row[i].strip().lower()
                        v = row[i + 1].strip() if i + 1 < len(row) else ""
                        if k and v:
                            kv[k] = v
                continue
            if any("subject id" in h for h in hdr) and any("sex" in h for h in hdr) and len(tbl) > 1:
                patient_row = {hdr[i]: tbl[1][i].strip() for i in range(min(len(hdr), len(tbl[1])))}
            elif any("medical history" in h for h in hdr):
                for row in tbl[1:]:
                    mh_rows.append({hdr[i]: row[i].strip() for i in range(min(len(hdr), len(row)))})
            elif any("role" == h or "product" in h for h in hdr) and any("route" in h for h in hdr):
                for row in tbl[1:]:
                    drug_rows.append({hdr[i]: row[i].strip() for i in range(min(len(hdr), len(row)))})
            elif any("verbatim" in h for h in hdr) and any("onset" in h for h in hdr):
                for row in tbl[1:]:
                    ae_rows.append({hdr[i]: row[i].strip() for i in range(min(len(hdr), len(row)))})
            elif any("test name" in h for h in hdr):
                for row in tbl[1:]:
                    lab_rows.append({hdr[i]: row[i].strip() for i in range(min(len(hdr), len(row)))})

    full_text = "\n".join(p.text for p in pages)

    # Administrative / Study / Reporter
    rep_name = _clean_opt(kv.get("reporter name"))
    given_name, family_name = None, rep_name
    if rep_name:
        parts = rep_name.replace("Dr.", "").strip().split()
        if len(parts) >= 2:
            given_name, family_name = " ".join(parts[:-1]), parts[-1]
        elif parts:
            family_name = parts[0]

    qual_raw = (kv.get("qualification") or "").lower()
    qual = "1" if "physician" in qual_raw or "oncologist" in qual_raw or "doctor" in qual_raw else (
        "2" if "pharmacist" in qual_raw else ("3" if qual_raw else None)
    )

    safety_report = SafetyReportInfo(
        c_1_1_sender_case_id=_clean_opt(kv.get("sponsor case id")),
        c_1_2_creation_date=datetime.now(timezone.utc).strftime("%Y%m%d"),
        c_1_3_report_type="2" if "study" in (kv.get("report type") or "").lower() else "1",
        c_1_4_first_received_date=_norm_en_date(kv.get("initial receipt date")),
        c_1_5_most_recent_info_date=_norm_en_date(kv.get("most recent info date")),
        report_source="solicited" if _clean_opt(kv.get("study protocol no.")) else "unsolicited",
        investigator_awareness_date=_clean_opt(kv.get("initial receipt date")),
        sponsor_awareness_date=_clean_opt(kv.get("initial receipt date")),
        management_no=_clean_opt(kv.get("sponsor case id")),
    )
    study = StudyInfo(
        c_5_2_study_name=_clean_opt(kv.get("study name")),
        c_5_3_sponsor_study_number=_clean_opt(kv.get("study protocol no.")),
        c_5_4_study_type="3",
        institution_name_no=_clean_opt(kv.get("institution")),
        site_id=_clean_opt(kv.get("site id")),
        subject_id=_clean_opt(kv.get("subject id")),
        principal_investigator=rep_name,
    )
    reporters = [
        ReporterInfo(
            id="rep-1",
            c_2_r_1_2_given_name=given_name,
            c_2_r_1_4_family_name=family_name,
            c_2_r_2_1_organization=_clean_opt(kv.get("institution")),
            c_2_r_3_country_code=_clean_opt(kv.get("country")) or "KR",
            c_2_r_4_qualification=qual,  # type: ignore[arg-type]
            c_2_r_5_primary_source_for_regulatory=True,
        )
    ]

    # Patient & MH
    subj_cell = patient_row.get("subject id / initials") or _clean_opt(kv.get("subject id"))
    age_m = re.search(r"(\d+(?:\.\d+)?)", patient_row.get("age", ""))
    wt_m = re.search(r"(\d+(?:\.\d+)?)", patient_row.get("weight (kg)", ""))
    ht_m = re.search(r"(\d+(?:\.\d+)?)", patient_row.get("height (cm)", ""))
    sex_raw = patient_row.get("sex", "").strip().lower()
    sex_code = "1" if sex_raw in ("male", "m", "1") else ("2" if sex_raw in ("female", "f", "2") else None)

    mh_items: list[MedicalHistoryItem] = []
    for i, r in enumerate(mh_rows, start=1):
        cond = _clean_opt(r.get("medical history condition"))
        if not cond:
            continue
        mh_items.append(
            MedicalHistoryItem(
                id=f"mh-{i}",
                condition_verbatim=cond,
                condition_en=cond,
                start_date=_norm_en_date(r.get("start date")),
                start_date_raw=_clean_opt(r.get("start date")),
                end_date=_norm_en_date(r.get("end date")),
                end_date_raw=_clean_opt(r.get("end date")),
                continuing=True if (r.get("ongoing") or "").lower().startswith("y") else (
                    False if (r.get("ongoing") or "").lower().startswith("n") else None
                ),
                comment=_clean_opt(r.get("notes")),
            )
        )

    patient = PatientInfo(
        d_1_patient_id=subj_cell,
        d_2_1_birth_date=_norm_en_date(patient_row.get("date of birth")),
        d_2_1_birth_date_raw=_clean_opt(patient_row.get("date of birth")),
        d_2_2a_age_value=float(age_m.group(1)) if age_m else None,
        d_2_2b_age_unit="a",
        d_3_body_weight_kg=float(wt_m.group(1)) if wt_m else None,
        d_4_height_cm=float(ht_m.group(1)) if ht_m else None,
        d_5_sex=sex_code,  # type: ignore[arg-type]
        d_7_1_r_medical_history=mh_items,
    )

    # Reactions
    inv_caus_m = re.search(r"Investigator\s+Causality\s*:\s*([^\.\n]+)", full_text, re.IGNORECASE)
    inv_who, inv_bin = _map_causality(inv_caus_m.group(1)) if inv_caus_m else (None, None)
    reactions: list[ReactionItem] = []
    for i, r in enumerate(ae_rows, start=1):
        term = _clean_opt(r.get("verbatim term"))
        if not term:
            continue
        ser = _parse_seriousness(r.get("seriousness criteria", ""), "")
        meddra = MedDRACoding(
            coding_source="reviewer_manual",
            verified_by_reviewer=False,
            candidates=[
                MedDRACandidate(
                    llt_name=term.split("(")[0].strip(),
                    pt_name=term.split("(")[0].strip(),
                    confidence="high",
                    rationale="PDF 원문 영문 이상사례명 (검토자 MedDRA 최종 확인 필요)",
                )
            ],
        )
        reactions.append(
            ReactionItem(
                id=f"ae-{i}",
                e_i_1_1a_verbatim_term=term,
                term_en=term,
                e_i_1_1b_language="en",
                meddra=normalize_meddra_coding(meddra),
                e_i_3_2_seriousness=ser,
                e_i_4_start_date=_norm_en_date(r.get("onset date")),
                e_i_5_end_date=_norm_en_date(r.get("resolution date")),
                e_i_7_outcome=_map_outcome(r.get("outcome", "")),  # type: ignore[arg-type]
                e_i_8_medical_confirmation=True,
                severity_grade=_clean_opt(r.get("severity")),
                investigator_causality_who_umc=inv_who,
                investigator_causality_binary=inv_bin,  # type: ignore[arg-type]
            )
        )

    # Drugs
    drugs: list[DrugItem] = []
    for i, r in enumerate(drug_rows, start=1):
        prod = _clean_opt(r.get("product / substance"))
        if not prod:
            continue
        role_raw = (r.get("role") or "").lower()
        char_code = "1" if "suspect" in role_raw else ("3" if "interact" in role_raw else "2")
        dates_s = r.get("start - end date", "")
        st_s, en_s = (dates_s.split(" to ", 1) + [""])[:2] if " to " in dates_s else (dates_s, "")
        ongoing = "ongoing" in en_s.lower()
        route = _clean_opt(r.get("route"))
        dosage_text = _clean_opt(r.get("dose & regimen"))
        dose_val, dose_unit = None, None
        if dosage_text:
            dm = re.match(r"(\d+(?:\.\d+)?)\s*([A-Za-z/%]+)", dosage_text)
            if dm:
                dose_val, dose_unit = dm.group(1), dm.group(2)
        ind = _clean_opt(r.get("indication"))
        matrix = []
        if char_code == "1" and reactions:
            matrix.append(
                DrugReactionAssessment(
                    reaction_id=reactions[0].id,
                    reporter_causality=inv_who,
                    company_causality_who_umc=inv_who,
                    company_causality_binary=inv_bin,  # type: ignore[arg-type]
                )
            )
        drugs.append(
            DrugItem(
                id=f"drug-{i}",
                g_k_1_characterization=char_code,  # type: ignore[arg-type]
                g_k_2_2_medicinal_product_name=prod,
                g_k_2_3_r_substances=_extract_substances_from_product(prod),
                g_k_4_r_dosage=[
                    DrugDosage(
                        dose_value=dose_val,
                        dose_unit=dose_unit,
                        start_date=_norm_en_date(st_s),
                        end_date=None if ongoing else _norm_en_date(en_s),
                        ongoing=True if ongoing else None,
                        route=route,
                        route_e2b_code=map_route_to_e2b_code(route),
                        dosage_text=dosage_text,
                    )
                ],
                g_k_7_r_indications=[DrugIndication(verbatim=ind, indication_en=ind)] if ind else [],
                g_k_8_action_taken=_map_action_taken(r.get("action taken", "")),  # type: ignore[arg-type]
                g_k_9_i_drug_reaction_matrix=matrix,
            )
        )

    # Labs
    labs: list[TestResultItem] = []
    for i, r in enumerate(lab_rows, start=1):
        tname = _clean_opt(r.get("test name"))
        if not tname:
            continue
        res_s = _clean_opt(r.get("result"))
        is_num = bool(res_s and re.fullmatch(r"[<>≤≥]?\s*-?\d+(?:\.\d+)?", res_s))
        rng = _clean_opt(r.get("normal range"))
        low, high = None, None
        if rng and "-" in rng:
            rm = re.match(r"(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)", rng)
            if rm:
                low, high = rm.group(1), rm.group(2)
        labs.append(
            TestResultItem(
                id=f"lab-{i}",
                f_r_1_test_date=_norm_en_date(r.get("date")),
                f_r_2_1_test_name=tname,
                f_r_3_2_result_value=res_s if is_num else None,
                f_r_3_3_result_unit=_clean_opt(r.get("unit")),
                f_r_3_4_unstructured_result=None if is_num else res_s,
                f_r_4_normal_low=low,
                f_r_5_normal_high=high,
                f_r_6_comments=_clean_opt(r.get("comment")),
            )
        )

    e2b = E2BR3Data(
        safety_report=safety_report,
        study=study,
        reporters=reporters,
        patient=patient,
        reactions=reactions,
        tests_and_procedures=labs,
        drugs=drugs,
    )
    assessment = _postprocess_extracted_e2b(e2b)

    # Extract clinical course paragraph if present
    en_narr = ""
    cm = re.search(r"6\.\s*Clinical Course[^\n]*\n(.*)", full_text, re.DOTALL | re.IGNORECASE)
    if cm:
        en_narr = re.sub(r"\s+", " ", cm.group(1)).strip()
    narratives = build_deterministic_narratives(e2b)
    if en_narr:
        narratives.h_1_case_narrative_en = en_narr
    return e2b, assessment, narratives


async def extract_case_from_pdf(
    pdf_bytes: bytes,
    filename: str,
    llm: BaseLLMProvider | None = None,
    *,
    is_sample_mode: bool = False,
) -> CaseRecord:
    """100% Zero-AI & Zero-PII local PDF -> Pydantic JSON extraction (pdfplumber + Pydantic).

    Notice: `llm` parameter is accepted for backward-compatible signatures only and is NEVER invoked,
    ensuring zero patient PII ever leaves the local machine during PDF parsing.
    """
    _ = llm  # Strictly unused: 100% Zero-AI & Zero-PII local parsing
    pages, deleted_rows, markdown_text = parse_sae_pdf_detailed(pdf_bytes)
    if not pages:
        raise ValueError("PDF에서 텍스트 또는 표를 읽을 수 없습니다.")

    extra_warnings: list[str] = []
    profile = detect_profile(pages)  # 일치하는 양식이 없으면 UnsupportedLayoutError (빈 사례를 만들지 않음)
    if profile.engine == "cdms_9block":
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
    elif profile.engine == "label_form":
        e2b, medical_assessment, narratives = parse_label_form(pages, filename, pdf_bytes, profile.raw, extra_warnings)
    elif profile.engine == "general_english":
        e2b, medical_assessment, narratives = _parse_general_sae_pdf_local(pages, filename)
    else:
        raise UnsupportedLayoutError(f"프로필 '{profile.id}'의 엔진 '{profile.engine}'을 지원하지 않습니다.", code="unknown_engine")

    for rx in e2b.reactions:
        rx.meddra = normalize_meddra_coding(rx.meddra)

    parse_report = compute_coverage(e2b, profile)
    parse_report.warnings = extra_warnings + parse_report.warnings
    required = [i for i in parse_report.coverage if i.required]
    if required and not any(i.filled for i in required):
        raise UnsupportedLayoutError(
            f"양식 '{profile.name}'으로 인식했지만 필수 항목(피험자·이상사례·의심약물·발현일)을 하나도 추출하지 못했습니다. "
            "프로필 라벨이 이 PDF와 다른 것 같습니다. 사례를 만들지 않았습니다.",
            code="nothing_extracted",
        )

    validity = evaluate_icsr_validity(e2b)
    flags = build_field_flags(e2b, validity, [])

    case_id = f"MRR-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid4().hex[:6].upper()}"
    return CaseRecord(
        case_id=case_id,
        status="extracted",
        source_document=SourceDocumentMeta(
            filename=filename,
            source_format="pdf",
            is_sample_mode=is_sample_mode,
            page_count=len(pages),
            extracted_at=datetime.now(timezone.utc).isoformat(),
            llm_provider_used="local_zero_ai",
            llm_model_used="python-pdfplumber-pydantic",
            markdown_text=markdown_text,
            raw_pages=pages,
            deleted_rows=deleted_rows,
        ),
        icsr_validity=validity,
        e2b=e2b,
        medical_assessment=medical_assessment,
        narratives=narratives,
        review_metadata=ReviewMetadata(field_flags=flags),
        parse_report=parse_report,
    )


def refresh_case_checks(case: CaseRecord) -> CaseRecord:
    from app.services.layout_profiles import recompute_report
    recompute_report(case)
    case.icsr_validity = evaluate_icsr_validity(case.e2b)
    case.review_metadata.field_flags = build_field_flags(case.e2b, case.icsr_validity)
    sr = case.e2b.safety_report
    base_aware = sr.sponsor_awareness_date or sr.investigator_awareness_date or sr.c_1_4_first_received_date
    if base_aware and not case.medical_assessment.reporting_timeline.target_date_15d:
        case.medical_assessment.reporting_timeline.target_date_15d = compute_target_date_plus_days(base_aware, 15)
    return case
