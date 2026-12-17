"""ICH E2B(R3) internal standard Pydantic v2 schema models (aligned with CDMS SAER & PV08B-V03).

Data integrity rule:
Any clinical value, date, or code not explicitly documented in the source PDF
MUST remain `None` (never guessed or fabricated). Partial dates (e.g. 1950-05-UK,
2013-UK-UK) are preserved in raw form for MRR display and normalized to valid
E2B precision (YYYYMM / YYYY) for XML output.
"""

from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field


class SafetyReportInfo(BaseModel):
    """ICH E2B(R3) Section C.1 + PV08B-V03 administrative metadata."""

    c_1_1_sender_case_id: Optional[str] = Field(
        default=None, description="C.1.1 Sender's Case Safety Report Unique Identifier / Management No."
    )
    c_1_2_creation_date: Optional[str] = Field(
        default=None, description="C.1.2 Date of Creation (YYYYMMDD)"
    )
    c_1_3_report_type: Optional[Literal["1", "2", "3", "4"]] = Field(
        default=None,
        description="C.1.3 Type of Report: 1=Spontaneous, 2=Report from study, 3=Other, 4=Not available",
    )
    c_1_4_first_received_date: Optional[str] = Field(
        default=None, description="C.1.4 Date Report Was First Received from Source (YYYYMMDD)"
    )
    c_1_5_most_recent_info_date: Optional[str] = Field(
        default=None, description="C.1.5 Date of Most Recent Information for This Report (YYYYMMDD)"
    )
    c_1_7_expedited_criteria: Optional[bool] = Field(
        default=None, description="C.1.7 Expedited report criteria"
    )
    c_1_8_1_worldwide_unique_case_id: Optional[str] = Field(
        default=None, description="C.1.8.1 Worldwide Unique Case Identification"
    )

    # PV08B-V03 MRR-specific administrative fields
    report_source: Literal["solicited", "unsolicited"] = Field(
        default="solicited",
        description="Header Source: solicited (Protocol study/PMS) vs unsolicited/spontaneous",
    )
    report_category: Literal["initial", "followup"] = Field(
        default="initial",
        description="Section A: Initial vs Follow up",
    )
    followup_number: Optional[str] = None
    investigator_awareness_date: Optional[str] = Field(
        default=None, description="SAER B. 연구책임자 발생인지일 (YYYY-MM-DD)"
    )
    sponsor_awareness_date: Optional[str] = Field(
        default=None, description="PV08B-V03 의뢰자 인지일 (YYYY-MM-DD, 기본값=연구책임자 인지일)"
    )
    management_no: Optional[str] = Field(
        default=None, description="SAER B. 의뢰자 관리번호"
    )
    ae_sequence_no: Optional[str] = Field(
        default=None, description="이상사례 순번 (출력 파일명 구성용, 예: 00)"
    )
    sender_organization: str = Field(default="ILDONG", description="E2B N.2.r.2 Message Sender Identifier")
    receiver_organization: str = Field(default="MFDS", description="E2B N.2.r.3 Message Receiver Identifier")


class StudyInfo(BaseModel):
    """ICH E2B(R3) Section C.5 + PV08B-V03 Header study metadata."""

    c_5_2_study_name: Optional[str] = None
    c_5_3_sponsor_study_number: Optional[str] = Field(
        default=None, description="과제번호 / Protocol No. (동적 추출)"
    )
    c_5_4_study_type: Optional[Literal["1", "2", "3"]] = Field(
        default=None,
        description="1=Clinical trials, 2=Individual patient use, 3=Other/Observational study",
    )
    institution_name_no: Optional[str] = Field(
        default=None, description="기관명/No. (예: 00대학교 00병원/#016)"
    )
    site_id: Optional[str] = None
    subject_id: Optional[str] = None
    subject_initials: Optional[str] = None
    principal_investigator: Optional[str] = None
    investigational_product: Optional[str] = Field(
        default=None, description="양식 A 섹션의 Investigational Product 표기(있을 때 MRR Header 제품명으로 우선 사용)"
    )
    deidentify_pi_in_mrr: bool = False


class ReporterInfo(BaseModel):
    """ICH E2B(R3) Section C.2.r — Primary Source(s) of Information."""

    id: str = Field(default="rep-1")
    c_2_r_1_2_given_name: Optional[str] = None
    c_2_r_1_4_family_name: Optional[str] = None
    c_2_r_2_1_organization: Optional[str] = None
    c_2_r_2_2_department: Optional[str] = None
    c_2_r_3_country_code: Optional[str] = Field(default="KR")
    c_2_r_4_qualification: Optional[Literal["1", "2", "3", "4", "5"]] = Field(
        default=None,
        description="1=Physician, 2=Pharmacist, 3=Other HCP, 4=Lawyer, 5=Consumer/Non-HCP",
    )
    c_2_r_5_primary_source_for_regulatory: bool = True
    phone: Optional[str] = None
    email: Optional[str] = None


class MedicalHistoryItem(BaseModel):
    """ICH E2B(R3) Section D.7.1.r — Relevant Medical History."""

    id: str = Field(default="mh-1")
    condition_verbatim: Optional[str] = None
    condition_ko: Optional[str] = None
    condition_en: Optional[str] = None
    meddra_version: Optional[str] = None
    meddra_llt_name: Optional[str] = None
    meddra_llt_name_ko: Optional[str] = None
    meddra_llt_code: Optional[str] = None
    meddra_pt_name: Optional[str] = None
    meddra_pt_name_ko: Optional[str] = None
    meddra_pt_code: Optional[str] = None
    meddra_soc_name: Optional[str] = None
    start_date: Optional[str] = Field(default=None, description="Normalized E2B date (YYYYMMDD/YYYYMM/YYYY)")
    start_date_raw: Optional[str] = Field(default=None, description="Original partial date for MRR (e.g., 2013-uk-uk)")
    end_date: Optional[str] = None
    end_date_raw: Optional[str] = None
    continuing: Optional[bool] = None
    comment: Optional[str] = None


class DeathInfo(BaseModel):
    """ICH E2B(R3) Section D.9 — In Case of Death."""

    d_9_1_date_of_death: Optional[str] = None
    d_9_2_r_reported_cause: list[str] = Field(default_factory=list)
    d_9_3_autopsy_done: Optional[bool] = None


class PatientInfo(BaseModel):
    """ICH E2B(R3) Section D — Patient Characteristics."""

    d_1_patient_id: Optional[str] = Field(
        default=None, description="Subject No. / Initials"
    )
    d_2_1_birth_date: Optional[str] = Field(
        default=None, description="Normalized E2B DOB (YYYYMMDD or partial YYYYMM/YYYY)"
    )
    d_2_1_birth_date_raw: Optional[str] = Field(
        default=None, description="Raw DOB preserving partial unknown tokens (e.g., 1950-05-uk)"
    )
    d_2_2a_age_value: Optional[float] = None
    d_2_2b_age_unit: Optional[str] = Field(default="a")
    d_2_3_age_group: Optional[Literal["1", "2", "3", "4", "5", "6"]] = None
    d_3_body_weight_kg: Optional[float] = None
    d_4_height_cm: Optional[float] = None
    d_5_sex: Optional[Literal["1", "2"]] = Field(
        default=None, description="1=Male, 2=Female (ISO 5218)"
    )
    d_7_1_r_medical_history: list[MedicalHistoryItem] = Field(default_factory=list)
    d_9_death: DeathInfo = Field(default_factory=DeathInfo)


class MedDRACandidate(BaseModel):
    """Suggested MedDRA LLT/PT candidate for reviewer evaluation."""

    llt_name: str
    llt_code: Optional[str] = None
    pt_name: str
    pt_code: Optional[str] = None
    soc_name: Optional[str] = None
    confidence: Literal["high", "medium", "low"] = "medium"
    rationale: Optional[str] = None


class MedDRACoding(BaseModel):
    """MedDRA coding block for an adverse event (E.i.2.1a/b)."""

    version: Optional[str] = None
    selected_llt_name: Optional[str] = None
    selected_llt_name_ko: Optional[str] = None
    selected_llt_code: Optional[str] = None
    selected_pt_name: Optional[str] = None
    selected_pt_name_ko: Optional[str] = None
    selected_pt_code: Optional[str] = None
    soc_code: Optional[str] = None
    soc_name: Optional[str] = None
    soc_name_ko: Optional[str] = None
    candidates: list[MedDRACandidate] = Field(default_factory=list)
    coding_source: Literal["llm_suggested", "reviewer_manual", "local_dictionary"] = "llm_suggested"
    verified_by_reviewer: bool = False


class SeriousnessCriteria(BaseModel):
    """ICH E2B(R3) Section E.i.3.2a–f — 6 Seriousness criteria."""

    death: Optional[bool] = None
    life_threatening: Optional[bool] = None
    hospitalization: Optional[bool] = None
    disability: Optional[bool] = None
    congenital_anomaly: Optional[bool] = None
    other_medically_important: Optional[bool] = None

    def active_labels(self) -> list[str]:
        labels = []
        if self.death:
            labels.append("Results in Death")
        if self.life_threatening:
            labels.append("Life-threatening")
        if self.hospitalization:
            labels.append("Required inpatient hospitalization or prolongation of existing hospitalization")
        if self.disability:
            labels.append("Results in persistent or significant disability/incapacity")
        if self.congenital_anomaly:
            labels.append("Congenital anomaly/ Birth defect")
        if self.other_medically_important:
            labels.append("Other medically important condition")
        return labels

    def any_serious(self) -> bool:
        return bool(self.active_labels())


class ReactionItem(BaseModel):
    """ICH E2B(R3) Section E.i — Reaction(s) / Event(s)."""

    id: str = Field(default="ae-1")
    e_i_1_1a_verbatim_term: Optional[str] = None
    term_ko: Optional[str] = None
    term_en: Optional[str] = None
    e_i_1_1b_language: Optional[str] = Field(default="ko")
    meddra: MedDRACoding = Field(default_factory=MedDRACoding)
    e_i_3_2_seriousness: SeriousnessCriteria = Field(default_factory=SeriousnessCriteria)
    e_i_4_start_date: Optional[str] = None
    e_i_5_end_date: Optional[str] = None
    e_i_7_outcome: Optional[Literal["0", "1", "2", "3", "4", "5"]] = Field(
        default=None,
        description="1=회복됨, 2=회복중, 3=회복되지 않음, 4=후유증, 5=사망, 0=알 수 없음",
    )
    e_i_8_medical_confirmation: Optional[bool] = None
    severity_grade: Optional[str] = None
    investigator_causality_who_umc: Optional[str] = Field(
        default=None,
        description="SAER E. 본제와의 인과관계 (Certain / Probable / Likely / Possible / Unlikely / Conditional / Unclassified / Unassessable / Unclassifiable)",
    )
    investigator_causality_binary: Optional[Literal["Related", "Not Related", "NA"]] = None
    clinical_course_timeline: list[str] = Field(default_factory=list)
    investigator_opinion: Optional[str] = None


class TestResultItem(BaseModel):
    """ICH E2B(R3) Section F.r — Results of Tests and Procedures."""

    id: str = Field(default="lab-1")
    f_r_1_test_date: Optional[str] = None
    f_r_2_1_test_name: Optional[str] = None
    meddra_version: Optional[str] = None
    meddra_llt_name: Optional[str] = None
    meddra_llt_name_ko: Optional[str] = None
    meddra_llt_code: Optional[str] = None
    meddra_pt_name: Optional[str] = None
    meddra_pt_name_ko: Optional[str] = None
    meddra_pt_code: Optional[str] = None
    meddra_soc_name: Optional[str] = None
    f_r_3_2_result_value: Optional[str] = None
    f_r_3_3_result_unit: Optional[str] = None
    f_r_3_4_unstructured_result: Optional[str] = None
    f_r_4_normal_low: Optional[str] = None
    f_r_5_normal_high: Optional[str] = None
    f_r_6_comments: Optional[str] = None


class DrugSubstance(BaseModel):
    """ICH E2B(R3) Section G.k.2.3.r — Active Substance."""

    substance_name: Optional[str] = None
    strength_value: Optional[str] = None
    strength_unit: Optional[str] = None


class DrugDosage(BaseModel):
    """ICH E2B(R3) Section G.k.4.r — Dosage and Relevant Information."""

    dose_value: Optional[str] = None
    dose_unit: Optional[str] = None
    frequency_text: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    ongoing: Optional[bool] = None
    route: Optional[str] = None
    route_e2b_code: Optional[str] = Field(
        default=None, description="ICH E2B(R3) Route of Administration code (e.g., 048=Oral, 042=IV)"
    )
    dosage_text: Optional[str] = None


class DrugIndication(BaseModel):
    """ICH E2B(R3) Section G.k.7.r — Cleaned Indication for Use."""

    verbatim: Optional[str] = None
    indication_ko: Optional[str] = None
    indication_en: Optional[str] = None
    meddra_version: Optional[str] = None
    meddra_llt_name: Optional[str] = None
    meddra_llt_name_ko: Optional[str] = None
    meddra_llt_code: Optional[str] = None
    meddra_pt_name: Optional[str] = None
    meddra_pt_name_ko: Optional[str] = None
    meddra_pt_code: Optional[str] = None
    meddra_soc_name: Optional[str] = None


class DrugReactionAssessment(BaseModel):
    """ICH E2B(R3) Section G.k.9.i — Drug-Reaction Matrix."""

    reaction_id: str = Field(default="ae-1")
    source_of_assessment: Optional[str] = Field(
        default="연구자(Investigator)", description="G.k.9.i.2.r.1 평가자 (Source of Assessment)"
    )
    method_of_assessment: Optional[str] = Field(
        default=None, description="G.k.9.i.2.r.2 평가방법 (Method of Assessment)"
    )
    result_of_assessment: Optional[str] = Field(
        default=None, description="G.k.9.i.2.r.3 평가결과 (Result of Assessment)"
    )
    time_to_onset_text: Optional[str] = None
    dechallenge_result: Optional[str] = None
    rechallenge_result: Optional[str] = None
    reporter_causality: Optional[str] = None
    company_causality_who_umc: Optional[str] = None
    company_causality_binary: Optional[Literal["Related", "Not Related", "Not Assessed"]] = None


class DrugItem(BaseModel):
    """ICH E2B(R3) Section G.k — Drug(s) Information (active rows only)."""

    id: str = Field(default="drug-1")
    g_k_1_characterization: Literal["1", "2", "3", "4"] = Field(
        default="1",
        description="1=Suspect, 2=Concomitant, 3=Interacting, 4=Drug Not Administered",
    )
    g_k_2_2_medicinal_product_name: Optional[str] = None
    g_k_2_3_r_substances: list[DrugSubstance] = Field(default_factory=list)
    g_k_4_r_dosage: list[DrugDosage] = Field(default_factory=list)
    g_k_7_r_indications: list[DrugIndication] = Field(default_factory=list)
    g_k_8_action_taken: Optional[Literal["0", "1", "2", "3", "4", "9"]] = Field(
        default=None,
        description="1=Drug withdrawn, 2=Dose reduced, 3=Dose increased, 4=Dose not changed, 0=Unknown, 9=Not applicable",
    )
    rechallenge_result: Optional[str] = None
    g_k_9_i_drug_reaction_matrix: list[DrugReactionAssessment] = Field(default_factory=list)


class E2BR3Data(BaseModel):
    """Complete structured ICH E2B(R3) data container."""

    safety_report: SafetyReportInfo = Field(default_factory=SafetyReportInfo)
    study: StudyInfo = Field(default_factory=StudyInfo)
    reporters: list[ReporterInfo] = Field(default_factory=list)
    patient: PatientInfo = Field(default_factory=PatientInfo)
    reactions: list[ReactionItem] = Field(default_factory=list)
    tests_and_procedures: list[TestResultItem] = Field(default_factory=list)
    drugs: list[DrugItem] = Field(default_factory=list)
