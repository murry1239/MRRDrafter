"""ICH E2B(R3) internal standard Pydantic v2 schema models.

Data integrity rule:
Any clinical value, date, or code not explicitly documented in the source PDF
MUST remain `None` (never guessed or fabricated) so that the reviewer can inspect
and populate missing values in the HITL UI.
"""

from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field


class SafetyReportInfo(BaseModel):
    """ICH E2B(R3) Section C.1 — Identification of the Case Safety Report."""

    c_1_1_sender_case_id: Optional[str] = Field(
        default=None, description="C.1.1 Sender's (case) Safety Report Unique Identifier"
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
        default=None, description="C.1.7 Does This Case Fulfil the Local Criteria for an Expedited Report?"
    )
    c_1_8_1_worldwide_unique_case_id: Optional[str] = Field(
        default=None, description="C.1.8.1 Worldwide Unique Case Identification"
    )


class StudyInfo(BaseModel):
    """ICH E2B(R3) Section C.5 — Study Identification (populated for clinical/PMS studies)."""

    c_5_2_study_name: Optional[str] = None
    c_5_3_sponsor_study_number: Optional[str] = None
    c_5_4_study_type: Optional[Literal["1", "2", "3"]] = Field(
        default=None,
        description="1=Clinical trials, 2=Individual patient use, 3=Other studies (e.g., PMS/NIS)",
    )
    site_id: Optional[str] = None
    subject_id: Optional[str] = None


class ReporterInfo(BaseModel):
    """ICH E2B(R3) Section C.2.r — Primary Source(s) of Information."""

    id: str = Field(default="rep-1")
    c_2_r_1_2_given_name: Optional[str] = None
    c_2_r_1_4_family_name: Optional[str] = None
    c_2_r_2_1_organization: Optional[str] = None
    c_2_r_2_2_department: Optional[str] = None
    c_2_r_3_country_code: Optional[str] = Field(
        default=None, description="ISO 3166-1 alpha-2 country code, e.g., KR, US"
    )
    c_2_r_4_qualification: Optional[Literal["1", "2", "3", "4", "5"]] = Field(
        default=None,
        description="1=Physician, 2=Pharmacist, 3=Other HCP, 4=Lawyer, 5=Consumer/Non-HCP",
    )
    c_2_r_5_primary_source_for_regulatory: bool = True


class MedicalHistoryItem(BaseModel):
    """ICH E2B(R3) Section D.7.1.r — Structured Information on Relevant Medical History."""

    id: str = Field(default="mh-1")
    condition_verbatim: Optional[str] = None
    meddra_llt_name: Optional[str] = None
    meddra_llt_code: Optional[str] = None
    meddra_pt_name: Optional[str] = None
    meddra_pt_code: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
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
        default=None, description="Patient initials or subject ID (no direct PII)"
    )
    d_2_1_birth_date: Optional[str] = None
    d_2_2a_age_value: Optional[float] = None
    d_2_2b_age_unit: Optional[str] = Field(
        default=None, description="UCUM unit: a (year), mo (month), wk (week), d (day)"
    )
    d_2_3_age_group: Optional[Literal["1", "2", "3", "4", "5", "6"]] = Field(
        default=None,
        description="1=Foetus, 2=Neonate, 3=Infant, 4=Child, 5=Adolescent, 6=Adult (or Elderly mapping per E2B)",
    )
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
    """MedDRA coding block for an adverse event.

    In v0.1 without a licensed local MedDRA dictionary, suggestions are marked as
    `llm_suggested` / `reviewer_manual` and require reviewer confirmation.
    """

    version: Optional[str] = Field(default=None, description="MedDRA version (e.g., 27.1) if confirmed")
    selected_llt_name: Optional[str] = None
    selected_llt_code: Optional[str] = None
    selected_pt_name: Optional[str] = None
    selected_pt_code: Optional[str] = None
    soc_name: Optional[str] = None
    candidates: list[MedDRACandidate] = Field(default_factory=list)
    coding_source: Literal["llm_suggested", "reviewer_manual", "local_dictionary"] = "llm_suggested"
    verified_by_reviewer: bool = False


class SeriousnessCriteria(BaseModel):
    """ICH E2B(R3) Section E.i.3.2a–f — Results in Death / Life Threatening / etc."""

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
            labels.append("Life Threatening")
        if self.hospitalization:
            labels.append("Caused / Prolonged Hospitalization")
        if self.disability:
            labels.append("Disabling / Incapacitating")
        if self.congenital_anomaly:
            labels.append("Congenital Anomaly / Birth Defect")
        if self.other_medically_important:
            labels.append("Other Medically Important Condition")
        return labels

    def any_serious(self) -> bool:
        return bool(self.active_labels())


class ReactionItem(BaseModel):
    """ICH E2B(R3) Section E.i — Reaction(s) / Event(s)."""

    id: str = Field(default="ae-1")
    e_i_1_1a_verbatim_term: Optional[str] = None
    e_i_1_1b_language: Optional[str] = Field(default="en", description="ISO 639-1 language code")
    meddra: MedDRACoding = Field(default_factory=MedDRACoding)
    e_i_3_2_seriousness: SeriousnessCriteria = Field(default_factory=SeriousnessCriteria)
    e_i_4_start_date: Optional[str] = None
    e_i_5_end_date: Optional[str] = None
    e_i_7_outcome: Optional[Literal["0", "1", "2", "3", "4", "5"]] = Field(
        default=None,
        description="1=Recovered/resolved, 2=Recovering/resolving, 3=Not recovered/not resolved, 4=Recovered with sequelae, 5=Fatal, 0=Unknown",
    )
    e_i_8_medical_confirmation: Optional[bool] = None
    severity_grade: Optional[str] = None


class TestResultItem(BaseModel):
    """ICH E2B(R3) Section F.r — Results of Tests and Procedures."""

    id: str = Field(default="lab-1")
    f_r_1_test_date: Optional[str] = None
    f_r_2_1_test_name: Optional[str] = None
    f_r_3_2_result_value: Optional[str] = None
    f_r_3_3_result_unit: Optional[str] = None
    f_r_3_4_unstructured_result: Optional[str] = None
    f_r_4_normal_low: Optional[str] = None
    f_r_5_normal_high: Optional[str] = None
    f_r_6_comments: Optional[str] = None


class DrugSubstance(BaseModel):
    """ICH E2B(R3) Section G.k.2.3.r — Substance / Specified Substance Identifier."""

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
    route: Optional[str] = None
    dosage_text: Optional[str] = None


class DrugIndication(BaseModel):
    """ICH E2B(R3) Section G.k.7.r — Indication for Use in Case."""

    verbatim: Optional[str] = None
    meddra_pt_name: Optional[str] = None
    meddra_pt_code: Optional[str] = None


class DrugReactionAssessment(BaseModel):
    """ICH E2B(R3) Section G.k.9.i — Drug-Reaction Matrix."""

    reaction_id: str
    time_to_onset_text: Optional[str] = None
    dechallenge_result: Optional[str] = None
    rechallenge_result: Optional[str] = None
    reporter_causality: Optional[str] = None
    company_causality_who_umc: Optional[str] = None
    company_causality_binary: Optional[Literal["Related", "Not Related", "Not Assessed"]] = None


class DrugItem(BaseModel):
    """ICH E2B(R3) Section G.k — Drug(s) Information."""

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
