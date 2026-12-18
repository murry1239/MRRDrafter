export interface DeletedRowLog {
  page_number: number;
  section: string;
  row_no: string;
  raw_cells: string[];
  reason: string;
}

export interface ExtractedPage {
  page_number: number;
  text: string;
  tables: string[][][];
}

export interface SourceDocumentMeta {
  filename: string;
  source_format?: 'pdf' | 'excel';
  batch_label?: string | null;
  is_sample_mode: boolean;
  page_count: number;
  extracted_at: string;
  llm_provider_used: string;
  llm_model_used: string;
  markdown_text?: string;
  raw_pages: ExtractedPage[];
  deleted_rows: DeletedRowLog[];
}

export interface ICSRValidityCheck {
  has_identifiable_patient: boolean;
  has_suspect_drug: boolean;
  has_adverse_event: boolean;
  has_identifiable_reporter: boolean;
  is_valid_icsr: boolean;
  missing_elements: string[];
  summary_note: string;
}

export interface FieldFlag {
  path: string;
  label: string;
  severity: 'error' | 'warning' | 'info';
  reason: 'missing' | 'unclear' | 'verification_required';
  message: string;
}

export interface SafetyReportInfo {
  c_1_1_sender_case_id: string | null;
  c_1_2_creation_date: string | null;
  c_1_3_report_type: '1' | '2' | '3' | '4' | null;
  c_1_4_first_received_date: string | null;
  c_1_5_most_recent_info_date: string | null;
  c_1_7_expedited_criteria: boolean | null;
  c_1_8_1_worldwide_unique_case_id: string | null;
  report_source: 'solicited' | 'unsolicited';
  report_category: 'initial' | 'followup';
  followup_number: string | null;
  investigator_awareness_date: string | null;
  sponsor_awareness_date: string | null;
  management_no: string | null;
  ae_sequence_no: string | null;
  sender_organization: string;
  receiver_organization: string;
}

export interface StudyInfo {
  c_5_2_study_name: string | null;
  c_5_3_sponsor_study_number: string | null;
  c_5_4_study_type: '1' | '2' | '3' | null;
  institution_name_no: string | null;
  site_id: string | null;
  subject_id: string | null;
  subject_initials: string | null;
  principal_investigator: string | null;
  deidentify_pi_in_mrr: boolean;
}

export interface ReporterInfo {
  id: string;
  c_2_r_1_2_given_name: string | null;
  c_2_r_1_4_family_name: string | null;
  c_2_r_2_1_organization: string | null;
  c_2_r_2_2_department: string | null;
  c_2_r_3_country_code: string | null;
  c_2_r_4_qualification: '1' | '2' | '3' | '4' | '5' | null;
  c_2_r_5_primary_source_for_regulatory: boolean;
  phone: string | null;
  email: string | null;
}

export interface MedicalHistoryItem {
  id: string;
  condition_verbatim: string | null;
  condition_ko: string | null;
  condition_en: string | null;
  meddra_version?: string | null;
  meddra_llt_name: string | null;
  meddra_llt_name_ko?: string | null;
  meddra_llt_code: string | null;
  meddra_pt_name: string | null;
  meddra_pt_name_ko?: string | null;
  meddra_pt_code: string | null;
  meddra_soc_name?: string | null;
  start_date: string | null;
  start_date_raw: string | null;
  end_date: string | null;
  end_date_raw: string | null;
  continuing: boolean | null;
  comment: string | null;
}

export interface DeathInfo {
  d_9_1_date_of_death: string | null;
  d_9_2_r_reported_cause: string[];
  d_9_3_autopsy_done: boolean | null;
}

export interface PatientInfo {
  d_1_patient_id: string | null;
  d_2_1_birth_date: string | null;
  d_2_1_birth_date_raw: string | null;
  d_2_2a_age_value: number | null;
  d_2_2b_age_unit: string | null;
  d_2_3_age_group: '1' | '2' | '3' | '4' | '5' | '6' | null;
  d_3_body_weight_kg: number | null;
  d_4_height_cm: number | null;
  d_5_sex: '1' | '2' | null;
  d_7_1_r_medical_history: MedicalHistoryItem[];
  d_9_death: DeathInfo;
}

export interface MedDRACandidate {
  llt_name: string;
  llt_code: string | null;
  pt_name: string;
  pt_code: string | null;
  soc_name: string | null;
  confidence: 'high' | 'medium' | 'low';
  rationale: string | null;
}

export interface MedDRACoding {
  version: string | null;
  selected_llt_name: string | null;
  selected_llt_name_ko?: string | null;
  selected_llt_code: string | null;
  selected_pt_name: string | null;
  selected_pt_name_ko?: string | null;
  selected_pt_code: string | null;
  soc_code?: string | null;
  soc_name: string | null;
  soc_name_ko?: string | null;
  candidates: MedDRACandidate[];
  coding_source: 'llm_suggested' | 'reviewer_manual' | 'local_dictionary';
  verified_by_reviewer: boolean;
}

export interface SeriousnessCriteria {
  death: boolean | null;
  life_threatening: boolean | null;
  hospitalization: boolean | null;
  disability: boolean | null;
  congenital_anomaly: boolean | null;
  other_medically_important: boolean | null;
}

export interface ReactionItem {
  id: string;
  e_i_1_1a_verbatim_term: string | null;
  term_ko: string | null;
  term_en: string | null;
  e_i_1_1b_language: string | null;
  meddra: MedDRACoding;
  e_i_3_2_seriousness: SeriousnessCriteria;
  e_i_4_start_date: string | null;
  e_i_5_end_date: string | null;
  e_i_7_outcome: '0' | '1' | '2' | '3' | '4' | '5' | null;
  e_i_8_medical_confirmation: boolean | null;
  severity_grade: string | null;
  investigator_causality_who_umc: string | null;
  investigator_causality_binary: 'Related' | 'Not Related' | 'NA' | null;
  clinical_course_timeline: string[];
  investigator_opinion: string | null;
}

export interface TestResultItem {
  id: string;
  f_r_1_test_date: string | null;
  f_r_2_1_test_name: string | null;
  meddra_version?: string | null;
  meddra_llt_name?: string | null;
  meddra_llt_name_ko?: string | null;
  meddra_llt_code?: string | null;
  meddra_pt_name?: string | null;
  meddra_pt_name_ko?: string | null;
  meddra_pt_code?: string | null;
  meddra_soc_name?: string | null;
  f_r_3_2_result_value: string | null;
  f_r_3_3_result_unit: string | null;
  f_r_3_4_unstructured_result: string | null;
  f_r_4_normal_low: string | null;
  f_r_5_normal_high: string | null;
  f_r_6_comments: string | null;
}

export interface DrugSubstance {
  substance_name: string | null;
  strength_value: string | null;
  strength_unit: string | null;
}

export interface DrugDosage {
  dose_value: string | null;
  dose_unit: string | null;
  frequency_text: string | null;
  start_date: string | null;
  end_date: string | null;
  ongoing: boolean | null;
  route: string | null;
  route_e2b_code: string | null;
  dosage_text: string | null;
}

export interface DrugIndication {
  verbatim: string | null;
  indication_ko: string | null;
  indication_en: string | null;
  meddra_version?: string | null;
  meddra_llt_name?: string | null;
  meddra_llt_name_ko?: string | null;
  meddra_llt_code?: string | null;
  meddra_pt_name: string | null;
  meddra_pt_name_ko?: string | null;
  meddra_pt_code: string | null;
  meddra_soc_name?: string | null;
}

export interface DrugReactionAssessment {
  reaction_id: string;
  /** G.k.9.i.2.r.1 평가자 (기본 '연구자(Investigator)') */
  source_of_assessment?: string | null;
  /** G.k.9.i.2.r.2 평가방법 */
  method_of_assessment?: string | null;
  /** G.k.9.i.2.r.3 평가결과 */
  result_of_assessment?: string | null;
  time_to_onset_text: string | null;
  dechallenge_result: string | null;
  rechallenge_result: string | null;
  reporter_causality: string | null;
  company_causality_who_umc: string | null;
  company_causality_binary: 'Related' | 'Not Related' | 'Not Assessed' | null;
}

export interface DrugItem {
  id: string;
  g_k_1_characterization: '1' | '2' | '3' | '4';
  g_k_2_2_medicinal_product_name: string | null;
  g_k_2_3_r_substances: DrugSubstance[];
  g_k_4_r_dosage: DrugDosage[];
  g_k_7_r_indications: DrugIndication[];
  g_k_8_action_taken: '0' | '1' | '2' | '3' | '4' | '9' | null;
  rechallenge_result: string | null;
  g_k_9_i_drug_reaction_matrix: DrugReactionAssessment[];
}

export interface E2BR3Data {
  safety_report: SafetyReportInfo;
  study: StudyInfo;
  reporters: ReporterInfo[];
  patient: PatientInfo;
  reactions: ReactionItem[];
  tests_and_procedures: TestResultItem[];
  drugs: DrugItem[];
}

export type AssessmentAspect = 'seriousness' | 'relatedness' | 'expectedness';

export interface HighlightedSentence {
  text: string;
  aspect: AssessmentAspect;
  verified_in_abstract: boolean;
}

export interface PubMedArticle {
  number?: number | null;
  source?: string;
  pmid: string;
  title: string;
  title_ko?: string | null;
  authors: string[];
  journal: string;
  pub_year: string;
  pub_month?: number | null;
  bib?: string;
  citation?: string | null;
  doi: string | null;
  pubmed_url: string;
  abstract: string;
  abstract_ko?: string | null;
  study_type?: string | null;
  keywords?: string;
  remark?: string;
  relevance_aspects: AssessmentAspect[];
  relevance_summary: string | null;
  highlighted_sentences: HighlightedSentence[];
  selected_for_mrr: boolean;
  fulltext_status?: 'pdf' | 'xml' | 'abstract_only' | null;
  fulltext_source?: string | null;
  fulltext_files?: string[];
  fulltext_note?: string | null;
  extraction?: Record<string, string>;
  extraction_basis?: string | null;
  extraction_warnings?: string[];
}

export type LiteratureSearchSource = 'pubmed' | 'consensus';

export interface PubMedSearchResult {
  search_source?: LiteratureSearchSource;
  site?: string;
  drug_terms?: string[];
  ae_terms?: string[];
  date_from?: string | null;
  date_to?: string | null;
  ai_mode?: string | null;
  ai_model_used?: string | null;
  selected_numbers?: number[];
  queries_used: string[];
  searched_at: string | null;
  source_status: 'live_pubmed' | 'live_consensus' | 'not_searched' | 'api_error';
  error_message: string | null;
  articles: PubMedArticle[];
}

export interface ReportingTimeline {
  regulatory_applicable: boolean;
  regulatory_agency: string;
  timeline_type: '15_days' | 'quarterly' | 'none';
  target_date_15d: string | null;
  target_date_quarterly: string | null;
}

export interface SectionBMedicalReview {
  who_umc_category: string | null;
  binary_category: 'Related' | 'Not Related' | null;
  expectedness: 'Expected' | 'Unexpected' | null;
  followup_required: boolean;
  followup_specify: string | null;
  comments: string;
  prepared_by_name: string;
  reviewed_by_csm: string;
  approved_by_head: string;
}

export interface MedicalAssessment {
  seriousness: {
    is_serious: boolean | null;
    criteria: string[];
    rationale: string;
    supporting_pmids: string[];
  };
  relatedness: {
    primary_scale: 'WHO-UMC' | 'ClinicalTrialBinary';
    who_umc_category: string | null;
    binary_category: 'Related' | 'Not Related' | 'Not Assessed' | null;
    rationale: string;
    supporting_pmids: string[];
  };
  expectedness: {
    category: 'Expected' | 'Unexpected' | 'Undetermined' | null;
    reference_type: 'IB' | 'Product Information' | 'Other';
    product_info_update_date: string | null;
    other_reference_text: string | null;
    reference_document: string | null;
    rationale: string;
    supporting_pmids: string[];
  };
  reporting_timeline: ReportingTimeline;
  section_b_review: SectionBMedicalReview;
  literature_summary_bullets: string[];
  literature_survey_text?: string;
  literature_survey_model?: string | null;
  literature_survey_warnings?: string[];
  pubmed: PubMedSearchResult;
}

export interface CaseNarratives {
  h_1_case_narrative_en: string;
  case_narrative_ko: string;
  h_2_reporter_comments: string | null;
  h_4_sender_comments: string | null;
  case_narrative_ko_ai?: string;
  case_narrative_en_ai?: string;
  narrative_mode?: 'ai' | 'manual' | null;
  ai_narrative_model?: string | null;
  ai_narrative_warnings?: string[];
}

export interface NarrativeReadinessResponse {
  ready: boolean;
  missing: string[];
  mode: 'ai' | 'manual' | null;
  model: string;
}

export interface ReviewMetadata {
  field_flags: FieldFlag[];
  reviewer_name: string | null;
  reviewed_at: string | null;
  approved_for_export: boolean;
  reviewer_notes: string | null;
}

export interface CaseRecord {
  case_id: string;
  status: 'extracted' | 'screened' | 'in_review' | 'approved';
  source_document: SourceDocumentMeta;
  icsr_validity: ICSRValidityCheck;
  e2b: E2BR3Data;
  medical_assessment: MedicalAssessment;
  narratives: CaseNarratives;
  review_metadata: ReviewMetadata;
}

export interface ValidationIssue {
  code: string;
  path: string;
  severity: 'error' | 'warning' | 'info';
  message: string;
}

export interface ExportValidationResult {
  is_valid_for_e2b: boolean;
  error_count: number;
  warning_count: number;
  issues: ValidationIssue[];
}

export interface SystemStatus {
  app: string;
  configured_llm_provider: string;
  configured_llm_model: string;
  has_active_api_key: boolean;
  key_source?: 'ui' | 'env' | 'none';
  effective_mode: string;
  pubmed_email_configured: boolean;
  consensus_api_key_configured?: boolean;
  custom_mrr_template_active: boolean;
  meddra_available?: boolean;
  meddra_active_version?: string | null;
  meddra_llt_count?: number;
  meddra_message?: string;
}

export interface MedDRAVersionInfo {
  version: string;
  languages: string;
  loaded_at: string;
  llt_count: number;
  pt_count: number;
  soc_count: number;
  is_active: boolean;
}

export interface MedDRAStatusResponse {
  available: boolean;
  db_path: string;
  active_version: string | null;
  languages: string | null;
  llt_count: number;
  pt_count: number;
  soc_count: number;
  versions: MedDRAVersionInfo[];
  message: string;
}

export interface MedDRASearchItem {
  version: string;
  llt_code: string;
  llt_name_en: string;
  llt_name_ko: string;
  llt_currency: 'Y' | 'N' | string;
  pt_code: string;
  pt_name_en: string;
  pt_name_ko: string;
  primary_soc_code: string;
  primary_soc_name_en: string;
  primary_soc_name_ko: string;
}

export interface MedDRASearchResponse {
  available: boolean;
  version: string | null;
  query: string;
  current_only: boolean;
  total: number;
  items: MedDRASearchItem[];
  message: string | null;
}

export interface MedDRAHierarchyPath {
  pt_code: string;
  pt_name_en: string;
  pt_name_ko: string;
  hlt_code: string;
  hlt_name_en: string;
  hlt_name_ko: string;
  hlgt_code: string;
  hlgt_name_en: string;
  hlgt_name_ko: string;
  soc_code: string;
  soc_name_en: string;
  soc_name_ko: string;
  soc_abbrev: string;
  primary_soc_fg: 'Y' | 'N' | string;
}

export interface MedDRAHierarchyResponse {
  available: boolean;
  version: string;
  pt_code: string;
  pt_name_en: string;
  pt_name_ko: string;
  paths: MedDRAHierarchyPath[];
  llts: Array<{
    llt_code: string;
    llt_name_en: string;
    llt_name_ko: string;
    llt_currency: string;
  }>;
}

export type AIProviderId = 'gemini' | 'openai' | 'anthropic' | 'mock';

export interface AIProviderOption {
  id: AIProviderId;
  name: string;
  label: string;
  badge: string;
  key_url: string;
  key_url_label: string;
  default_model: string;
  selected_model: string;
  suggested_models: string[];
  help_text: string;
  has_key: boolean;
  key_source: 'ui' | 'env' | 'none';
  key_preview: string;
}

export interface AISettingsResponse {
  active_provider: AIProviderId;
  active_model: string;
  has_active_key: boolean;
  active_key_source: 'ui' | 'env' | 'none';
  providers: AIProviderOption[];
}

export interface AIConnectionTestResponse {
  ok: boolean;
  provider: AIProviderId;
  model: string;
  message: string;
}

export interface MrrTemplateStatus {
  configured: boolean;
  filename: string | null;
  source: string;
  path: string | null;
}
