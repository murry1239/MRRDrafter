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


async def extract_case_from_pdf(
    pdf_bytes: bytes,
    filename: str,
    llm: BaseLLMProvider,
    *,
    is_sample_mode: bool = False,
) -> CaseRecord:
    """Convert SAE PDF -> Clean Markdown -> Hybrid AI + Header-Driven E2B(R3) extraction."""
    pages, deleted_rows, markdown_text = parse_sae_pdf_detailed(pdf_bytes)
    is_cdms = is_cdms_9block_saer(pages)
    det_e2b: E2BR3Data | None = None
    det_assessment: MedicalAssessment | None = None
    det_narratives: CaseNarratives | None = None
    if is_cdms:
        det_e2b, det_assessment, det_narratives = parse_cdms_9block_saer(pages, filename=filename)

    llm_notes: list[dict[str, Any]] = []
    used_ai_primary = False

    if llm.provider_name != "mock":
        try:
            core_md, concom_chunks = _split_concomitant_markdown(markdown_text)
            raw_result = await llm.generate_json(
                EXTRACTION_SYSTEM_PROMPT,
                _build_extraction_user_prompt(core_md, filename, skip_large_concom=bool(concom_chunks)),
                task_name="extract_case",
                context={"pdf_text": core_md, "filename": filename},
            )
            e2b = E2BR3Data.model_validate(raw_result.get("e2b") or {})
            narratives = CaseNarratives.model_validate(raw_result.get("narratives") or {})
            llm_notes = raw_result.get("unclear_or_missing_notes") or []

            # Stage 2: Extract large concomitant-drug tables in 25-row chunks without truncation
            if concom_chunks:
                # Prefer deterministic header-parsed concomitant drugs if clean; otherwise chunk via LLM
                det_concom = [d for d in (det_e2b.drugs if det_e2b else []) if d.g_k_1_characterization == "2"]
                if det_concom:
                    non_concom = [d for d in e2b.drugs if d.g_k_1_characterization != "2"]
                    e2b.drugs = non_concom + det_concom
                else:
                    chunk_drugs = await _extract_concomitant_chunks_via_llm(
                        concom_chunks, llm, start_index=len(e2b.drugs) + 1
                    )
                    non_concom = [d for d in e2b.drugs if d.g_k_1_characterization != "2"]
                    e2b.drugs = non_concom + chunk_drugs
                for idx, d in enumerate(e2b.drugs, start=1):
                    d.id = f"drug-{idx}"

            if det_e2b is not None:
                _merge_header_parsed_safety_net(e2b, det_e2b)

            medical_assessment = _postprocess_extracted_e2b(e2b)
            used_ai_primary = True
        except Exception as exc:
            llm_notes.append(
                {
                    "path": "llm.extraction",
                    "label": "AI 추출 폴백 알림",
                    "reason": "verification_required",
                    "message": f"AI({llm.provider_name}) 호출 중 오류가 발생하여 헤더 기반 로컬 파서로 폴백했습니다: {exc}",
                }
            )

    if not used_ai_primary:
        if det_e2b is not None and det_assessment is not None and det_narratives is not None:
            e2b, medical_assessment, narratives = det_e2b, det_assessment, det_narratives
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
            llm_provider_used=llm.provider_name if used_ai_primary else f"{llm.provider_name} (local-header-parser)",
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
    case.icsr_validity = evaluate_icsr_validity(case.e2b)
    case.review_metadata.field_flags = build_field_flags(case.e2b, case.icsr_validity)
    sr = case.e2b.safety_report
    base_aware = sr.sponsor_awareness_date or sr.investigator_awareness_date or sr.c_1_4_first_received_date
    if base_aware and not case.medical_assessment.reporting_timeline.target_date_15d:
        case.medical_assessment.reporting_timeline.target_date_15d = compute_target_date_plus_days(base_aware, 15)
    return case
