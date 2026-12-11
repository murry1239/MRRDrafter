"""Pre-export ICH E2B(R3) validator producing structured errors, warnings, and info logs."""

from __future__ import annotations

import re

from app.schemas.case import CaseRecord, ExportValidationResult, ValidationIssue
from app.services.extractor import evaluate_icsr_validity


DATE_PATTERN = re.compile(r"^\d{4}(\d{2}(\d{2})?)?$")


def validate_case_for_e2b_r3(case: CaseRecord) -> ExportValidationResult:
    """Validate mandatory and conditional ICH E2B(R3) fields before XML generation."""
    issues: list[ValidationIssue] = []
    e2b = case.e2b
    validity = evaluate_icsr_validity(e2b)

    def add(code: str, path: str, severity: str, message: str) -> None:
        issues.append(
            ValidationIssue(
                code=code,
                path=path,
                severity=severity,  # type: ignore[arg-type]
                message=message,
            )
        )

    # 1. Valid ICSR 4-element mandatory checks
    if not validity.has_identifiable_patient:
        add("E2B-ICSR-001", "e2b.patient", "error", "필수 4요소 누락: 식별 가능한 환자 정보(D)가 없습니다.")
    if not validity.has_suspect_drug:
        add("E2B-ICSR-002", "e2b.drugs", "error", "필수 4요소 누락: 의심약물(G.k, role=Suspect)이 최소 1건 필요합니다.")
    if not validity.has_adverse_event:
        add("E2B-ICSR-003", "e2b.reactions", "error", "필수 4요소 누락: 이상사례(E.i)가 최소 1건 필요합니다.")
    if not validity.has_identifiable_reporter:
        add("E2B-ICSR-004", "e2b.reporters", "error", "필수 4요소 누락: 식별 가능한 보고자(C.2.r) 정보가 없습니다.")

    # 2. Mandatory administrative fields (C.1)
    sr = e2b.safety_report
    if not sr.c_1_1_sender_case_id or not sr.c_1_1_sender_case_id.strip():
        add("E2B-C.1.1", "e2b.safety_report.c_1_1_sender_case_id", "error", "C.1.1 Sender's Case Safety Report Unique Identifier가 누락되었습니다.")
    if not sr.c_1_2_creation_date or not DATE_PATTERN.match(sr.c_1_2_creation_date):
        add("E2B-C.1.2", "e2b.safety_report.c_1_2_creation_date", "error", "C.1.2 Date of Creation (YYYYMMDD)이 누락되었거나 형식이 올바르지 않습니다.")
    if not sr.c_1_3_report_type:
        add("E2B-C.1.3", "e2b.safety_report.c_1_3_report_type", "error", "C.1.3 Type of Report가 누락되었습니다.")

    if not sr.c_1_4_first_received_date:
        add("E2B-C.1.4", "e2b.safety_report.c_1_4_first_received_date", "warning", "C.1.4 최초 입수일(YYYYMMDD)이 미기재되어 XML에 nullFlavor='NI'로 기록됩니다.")
    if not sr.c_1_5_most_recent_info_date:
        add("E2B-C.1.5", "e2b.safety_report.c_1_5_most_recent_info_date", "warning", "C.1.5 최신 정보 입수일(YYYYMMDD)이 미기재되어 XML에 nullFlavor='NI'로 기록됩니다.")

    # 3. Reporter checks (C.2.r)
    for idx, rep in enumerate(e2b.reporters):
        if not rep.c_2_r_3_country_code:
            add("E2B-C.2.r.3", f"e2b.reporters[{idx}].c_2_r_3_country_code", "warning", f"보고자 #{idx+1} 국가 코드(ISO 3166-1 alpha-2, 예: KR)가 미기재되었습니다.")
        if not rep.c_2_r_4_qualification:
            add("E2B-C.2.r.4", f"e2b.reporters[{idx}].c_2_r_4_qualification", "warning", f"보고자 #{idx+1} 자격(Qualification)이 미기재되었습니다.")

    # 4. Patient checks (D)
    pt = e2b.patient
    if pt.d_5_sex is None:
        add("E2B-D.5", "e2b.patient.d_5_sex", "warning", "D.5 환자 성별이 미기재되어 XML에 nullFlavor='UNK'로 기록됩니다.")
    if not pt.d_2_1_birth_date and pt.d_2_2a_age_value is None and pt.d_2_3_age_group is None:
        add("E2B-D.2", "e2b.patient.d_2_2a_age_value", "warning", "환자 생년월일/연령/연령군이 모두 미기재되었습니다.")

    # 5. Reactions checks (E.i)
    for idx, rx in enumerate(e2b.reactions):
        if not rx.meddra.selected_llt_code and not rx.meddra.selected_pt_code:
            add(
                "E2B-E.i.2.1",
                f"e2b.reactions[{idx}].meddra",
                "warning",
                f"이상사례 #{idx+1}의 MedDRA 숫자 코드(LLT/PT code)가 미기재되어 XML에 nullFlavor='NI' 및 originalText로 출력됩니다. SafetyDB 임포트 전 MedDRA 코딩을 확정하세요.",
            )
        elif not rx.meddra.verified_by_reviewer:
            add(
                "E2B-E.i.2.1-VER",
                f"e2b.reactions[{idx}].meddra.verified_by_reviewer",
                "warning",
                f"이상사례 #{idx+1}의 MedDRA 코딩이 아직 '검토자 확인 완료'로 체크되지 않았습니다.",
            )
        if not rx.e_i_4_start_date:
            add("E2B-E.i.4", f"e2b.reactions[{idx}].e_i_4_start_date", "warning", f"이상사례 #{idx+1} 발현일(E.i.4)이 미기재되었습니다.")
        if not rx.e_i_7_outcome:
            add("E2B-E.i.7", f"e2b.reactions[{idx}].e_i_7_outcome", "warning", f"이상사례 #{idx+1} 결과(Outcome, E.i.7)가 미기재되었습니다.")

    # 6. Drugs checks (G.k)
    for idx, drug in enumerate(e2b.drugs):
        if not drug.g_k_2_2_medicinal_product_name and not any(s.substance_name for s in drug.g_k_2_3_r_substances):
            add("E2B-G.k.2", f"e2b.drugs[{idx}]", "error", f"약물 #{idx+1}의 제품명과 성분명이 모두 비어 있습니다.")
        if drug.g_k_1_characterization == "1" and not any(s.substance_name for s in drug.g_k_2_3_r_substances):
            add("E2B-G.k.2.3.r", f"e2b.drugs[{idx}].g_k_2_3_r_substances", "warning", f"의심약물 #{idx+1}의 성분명(G.k.2.3.r)이 미기재되었습니다.")

    # 7. Narrative check (H.1)
    if not case.narratives.h_1_case_narrative_en.strip():
        add("E2B-H.1", "narratives.h_1_case_narrative_en", "warning", "H.1 영문 Case Narrative가 비어 있습니다.")

    error_count = sum(1 for i in issues if i.severity == "error")
    warning_count = sum(1 for i in issues if i.severity == "warning")

    return ExportValidationResult(
        is_valid_for_e2b=(error_count == 0),
        error_count=error_count,
        warning_count=warning_count,
        issues=issues,
    )
