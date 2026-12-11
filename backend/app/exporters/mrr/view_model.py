"""Renderer-agnostic MRR ViewModel separating CaseRecord data from .docx layout/templates."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, Field

from app.schemas.case import CaseRecord


NOT_REPORTED = "미기재 (Not Reported)"

REPORT_TYPE_MAP = {
    "1": "Spontaneous (자발적 보고)",
    "2": "Report from Study (임상시험 / 시판후조사)",
    "3": "Other (기타)",
    "4": "Not Available (정보 없음)",
}

SEX_MAP = {
    "1": "Male (남성)",
    "2": "Female (여성)",
}

QUALIFICATION_MAP = {
    "1": "Physician (의사)",
    "2": "Pharmacist (약사)",
    "3": "Other HCP (기타 보건의료전문가)",
    "4": "Lawyer (법률가)",
    "5": "Consumer / Non-HCP (소비자)",
}

DRUG_ROLE_MAP = {
    "1": "Suspect (의심약물)",
    "2": "Concomitant (병용약물)",
    "3": "Interacting (상호작용약물)",
    "4": "Drug Not Administered (미투여)",
}

ACTION_TAKEN_MAP = {
    "1": "Drug withdrawn (투여 중단)",
    "2": "Dose reduced (감량)",
    "3": "Dose increased (증량)",
    "4": "Dose not changed (용량 유지)",
    "0": "Unknown (알 수 없음)",
    "9": "Not applicable (해당 없음)",
}

OUTCOME_MAP = {
    "1": "Recovered / Resolved (회복됨)",
    "2": "Recovering / Resolving (회복 중)",
    "3": "Not recovered / Not resolved (회복되지 않음)",
    "4": "Recovered with sequelae (후유증 남기고 회복)",
    "5": "Fatal (사망)",
    "0": "Unknown (알 수 없음)",
}


def _v(value: Optional[object], fallback: str = NOT_REPORTED) -> str:
    if value is None:
        return fallback
    s = str(value).strip()
    return s if s else fallback


class MRRDrugRow(BaseModel):
    role: str
    product_name: str
    active_substances: str
    dosage_regimen: str
    route: str
    therapy_dates: str
    indication: str
    action_taken: str


class MRRReactionRow(BaseModel):
    verbatim_term: str
    meddra_llt: str
    meddra_pt: str
    meddra_verified: str
    onset_date: str
    end_date: str
    outcome: str
    severity: str
    seriousness_criteria: str


class MRRLabRow(BaseModel):
    test_date: str
    test_name: str
    result: str
    normal_range: str
    comments: str


class MRRHistoryRow(BaseModel):
    condition: str
    start_date: str
    end_date: str
    continuing: str
    comment: str


class MRRPubMedRow(BaseModel):
    pmid: str
    citation: str
    title: str
    pubmed_url: str
    aspects: str
    highlighted_quotes: list[str] = Field(default_factory=list)


class MRRDocumentData(BaseModel):
    """Template-independent ViewModel passed to any MRR .docx renderer."""

    generated_at: str
    case_id: str
    sender_case_id: str
    report_type: str
    first_received_date: str
    most_recent_info_date: str
    study_name: str
    study_number: str
    site_id: str
    subject_id: str
    icsr_validity_status: str

    # Reporter
    reporter_name: str
    reporter_organization: str
    reporter_country: str
    reporter_qualification: str

    # Patient
    patient_id: str
    patient_age: str
    patient_birth_date: str
    patient_sex: str
    patient_weight: str
    patient_height: str

    # Clinical Tables
    medical_history: list[MRRHistoryRow] = Field(default_factory=list)
    drugs: list[MRRDrugRow] = Field(default_factory=list)
    reactions: list[MRRReactionRow] = Field(default_factory=list)
    labs: list[MRRLabRow] = Field(default_factory=list)

    # 3-Element Medical Assessment
    seriousness_result: str
    seriousness_criteria: str
    seriousness_rationale: str
    seriousness_pmids: str

    relatedness_who_umc: str
    relatedness_binary: str
    relatedness_rationale: str
    relatedness_pmids: str

    expectedness_category: str
    expectedness_rsi_note: str
    expectedness_rationale: str
    expectedness_pmids: str

    pubmed_queries: str
    pubmed_references: list[MRRPubMedRow] = Field(default_factory=list)

    # Narratives & Reviewer Sign-off
    narrative_en: str
    narrative_ko: str
    reporter_comments: str
    sender_comments: str
    reviewer_name: str
    reviewed_at: str
    reviewer_notes: str


def build_mrr_view_model(case: CaseRecord) -> MRRDocumentData:
    e2b = case.e2b
    sr = e2b.safety_report
    st = e2b.study
    pt = e2b.patient
    rep = e2b.reporters[0] if e2b.reporters else None

    rep_name = NOT_REPORTED
    if rep and (rep.c_2_r_1_2_given_name or rep.c_2_r_1_4_family_name):
        rep_name = " ".join(x for x in (rep.c_2_r_1_2_given_name, rep.c_2_r_1_4_family_name) if x)

    age_str = NOT_REPORTED
    if pt.d_2_2a_age_value is not None:
        unit = pt.d_2_2b_age_unit or "a"
        age_val = int(pt.d_2_2a_age_value) if pt.d_2_2a_age_value.is_integer() else pt.d_2_2a_age_value
        age_str = f"{age_val} {unit}"

    history_rows = [
        MRRHistoryRow(
            condition=_v(h.condition_verbatim),
            start_date=_v(h.start_date),
            end_date=_v(h.end_date),
            continuing="Yes" if h.continuing is True else ("No" if h.continuing is False else NOT_REPORTED),
            comment=_v(h.comment, "-"),
        )
        for h in pt.d_7_1_r_medical_history
    ]

    drug_rows: list[MRRDrugRow] = []
    for d in e2b.drugs:
        subs = ", ".join(s.substance_name for s in d.g_k_2_3_r_substances if s.substance_name) or NOT_REPORTED
        dosage = d.g_k_4_r_dosage[0] if d.g_k_4_r_dosage else None
        regimen = NOT_REPORTED
        route = NOT_REPORTED
        dates = NOT_REPORTED
        if dosage:
            if dosage.dosage_text:
                regimen = dosage.dosage_text
            elif dosage.dose_value:
                regimen = f"{dosage.dose_value} {dosage.dose_unit or ''} {dosage.frequency_text or ''}".strip()
            route = _v(dosage.route)
            if dosage.start_date or dosage.end_date:
                dates = f"{_v(dosage.start_date, '미기재')} ~ {_v(dosage.end_date, '진행중/미기재')}"
        ind = ", ".join(i.verbatim or i.meddra_pt_name or "" for i in d.g_k_7_r_indications if (i.verbatim or i.meddra_pt_name)) or NOT_REPORTED
        drug_rows.append(
            MRRDrugRow(
                role=DRUG_ROLE_MAP.get(d.g_k_1_characterization, d.g_k_1_characterization),
                product_name=_v(d.g_k_2_2_medicinal_product_name),
                active_substances=subs,
                dosage_regimen=regimen,
                route=route,
                therapy_dates=dates,
                indication=ind,
                action_taken=ACTION_TAKEN_MAP.get(d.g_k_8_action_taken or "", NOT_REPORTED),
            )
        )

    rx_rows: list[MRRReactionRow] = []
    for r in e2b.reactions:
        llt = _v(r.meddra.selected_llt_name)
        if r.meddra.selected_llt_code:
            llt = f"{llt} ({r.meddra.selected_llt_code})"
        pt_term = _v(r.meddra.selected_pt_name)
        if r.meddra.selected_pt_code:
            pt_term = f"{pt_term} ({r.meddra.selected_pt_code})"
        rx_rows.append(
            MRRReactionRow(
                verbatim_term=_v(r.e_i_1_1a_verbatim_term),
                meddra_llt=llt,
                meddra_pt=pt_term,
                meddra_verified="검토자 확인 완료" if r.meddra.verified_by_reviewer else "검토자 확인 필요 (미확정)",
                onset_date=_v(r.e_i_4_start_date),
                end_date=_v(r.e_i_5_end_date),
                outcome=OUTCOME_MAP.get(r.e_i_7_outcome or "", NOT_REPORTED),
                severity=_v(r.severity_grade),
                seriousness_criteria=", ".join(r.e_i_3_2_seriousness.active_labels()) or "Non-serious / 미기재",
            )
        )

    lab_rows: list[MRRLabRow] = []
    for lb in e2b.tests_and_procedures:
        if lb.f_r_3_2_result_value:
            res = f"{lb.f_r_3_2_result_value} {lb.f_r_3_3_result_unit or ''}".strip()
        else:
            res = _v(lb.f_r_3_4_unstructured_result)
        norm = (
            f"{lb.f_r_4_normal_low or ''} - {lb.f_r_5_normal_high or ''}".strip(" -")
            if (lb.f_r_4_normal_low or lb.f_r_5_normal_high)
            else "-"
        )
        lab_rows.append(
            MRRLabRow(
                test_date=_v(lb.f_r_1_test_date),
                test_name=_v(lb.f_r_2_1_test_name),
                result=res,
                normal_range=norm,
                comments=_v(lb.f_r_6_comments, "-"),
            )
        )

    ma = case.medical_assessment
    pubmed_rows: list[MRRPubMedRow] = []
    for art in ma.pubmed.articles:
        if not art.selected_for_mrr:
            continue
        author_str = ", ".join(art.authors[:3]) + (" et al." if len(art.authors) > 3 else "")
        citation = f"{author_str}. {art.journal} ({art.pub_year}). PMID: {art.pmid}"
        pubmed_rows.append(
            MRRPubMedRow(
                pmid=art.pmid,
                citation=citation,
                title=art.title,
                pubmed_url=art.pubmed_url,
                aspects=", ".join(art.relevance_aspects) or "-",
                highlighted_quotes=[h.text for h in art.highlighted_sentences if h.verified_in_abstract],
            )
        )

    return MRRDocumentData(
        generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        case_id=case.case_id,
        sender_case_id=_v(sr.c_1_1_sender_case_id),
        report_type=REPORT_TYPE_MAP.get(sr.c_1_3_report_type or "", NOT_REPORTED),
        first_received_date=_v(sr.c_1_4_first_received_date),
        most_recent_info_date=_v(sr.c_1_5_most_recent_info_date),
        study_name=_v(st.c_5_2_study_name, "-"),
        study_number=_v(st.c_5_3_sponsor_study_number, "-"),
        site_id=_v(st.site_id, "-"),
        subject_id=_v(st.subject_id, "-"),
        icsr_validity_status="Valid ICSR (4요소 충족)" if case.icsr_validity.is_valid_icsr else f"Incomplete ({', '.join(case.icsr_validity.missing_elements)})",
        reporter_name=rep_name,
        reporter_organization=_v(rep.c_2_r_2_1_organization if rep else None),
        reporter_country=_v(rep.c_2_r_3_country_code if rep else None),
        reporter_qualification=QUALIFICATION_MAP.get((rep.c_2_r_4_qualification if rep else None) or "", NOT_REPORTED),
        patient_id=_v(pt.d_1_patient_id),
        patient_age=age_str,
        patient_birth_date=_v(pt.d_2_1_birth_date),
        patient_sex=SEX_MAP.get(pt.d_5_sex or "", NOT_REPORTED),
        patient_weight=f"{pt.d_3_body_weight_kg} kg" if pt.d_3_body_weight_kg is not None else NOT_REPORTED,
        patient_height=f"{pt.d_4_height_cm} cm" if pt.d_4_height_cm is not None else NOT_REPORTED,
        medical_history=history_rows,
        drugs=drug_rows,
        reactions=rx_rows,
        labs=lab_rows,
        seriousness_result="Serious (중대함)" if ma.seriousness.is_serious else ("Non-serious (비중대)" if ma.seriousness.is_serious is False else NOT_REPORTED),
        seriousness_criteria=", ".join(ma.seriousness.criteria) or NOT_REPORTED,
        seriousness_rationale=_v(ma.seriousness.rationale),
        seriousness_pmids=", ".join(ma.seriousness.supporting_pmids) or "없음",
        relatedness_who_umc=_v(ma.relatedness.who_umc_category),
        relatedness_binary=_v(ma.relatedness.binary_category),
        relatedness_rationale=_v(ma.relatedness.rationale),
        relatedness_pmids=", ".join(ma.relatedness.supporting_pmids) or "없음",
        expectedness_category=_v(ma.expectedness.category),
        expectedness_rsi_note=_v(ma.expectedness.reference_document),
        expectedness_rationale=_v(ma.expectedness.rationale),
        expectedness_pmids=", ".join(ma.expectedness.supporting_pmids) or "없음",
        pubmed_queries=" | ".join(ma.pubmed.queries_used) or "검색 미실행",
        pubmed_references=pubmed_rows,
        narrative_en=_v(case.narratives.h_1_case_narrative_en),
        narrative_ko=_v(case.narratives.case_narrative_ko),
        reporter_comments=_v(case.narratives.h_2_reporter_comments, "-"),
        sender_comments=_v(case.narratives.h_4_sender_comments, "-"),
        reviewer_name=_v(case.review_metadata.reviewer_name),
        reviewed_at=_v(case.review_metadata.reviewed_at),
        reviewer_notes=_v(case.review_metadata.reviewer_notes, "-"),
    )
