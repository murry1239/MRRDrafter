import type { DrugItem, DrugReactionAssessment } from '../types/case';

/** 평가 초기화에 필요한 최소 구조(CaseRecord 가 구조적으로 호환) */
export interface CaseLike {
  e2b: { reactions: ReadonlyArray<{ id: string; investigator_causality_who_umc: string | null }> };
}

/** G.k.9.i.2.r.1 기본 평가자 */
export const DEFAULT_SOURCE_OF_ASSESSMENT = '연구자(Investigator)';

/** G.k.9.i.2.r.3 평가결과 자동완성 후보(WHO-UMC 범주). 자유 입력도 허용한다. */
export const WHO_UMC_CATEGORIES: readonly string[] = [
  'Certain',
  'Probable / Likely',
  'Possible',
  'Unlikely',
  'Conditional / Unclassified',
  'Unassessable / Unclassifiable',
];

export interface AssessmentView {
  source: string;
  method: string;
  result: string;
}

export interface AssessmentPatch {
  source?: string;
  method?: string;
  result?: string;
}

export function primaryReactionId(c: CaseLike): string {
  return c.e2b.reactions[0]?.id ?? 'ae-1';
}

/** SAE 보고서 [본제와의 인과관계]에서 파싱된 이상사례 기준 인과성(없으면 빈 문자열) */
export function parsedReactionCausality(c: CaseLike): string {
  return c.e2b.reactions[0]?.investigator_causality_who_umc ?? '';
}

export function createAssessment(reactionId: string, result: string | null): DrugReactionAssessment {
  return {
    reaction_id: reactionId,
    source_of_assessment: DEFAULT_SOURCE_OF_ASSESSMENT,
    method_of_assessment: null,
    result_of_assessment: result,
    time_to_onset_text: null,
    dechallenge_result: null,
    rechallenge_result: null,
    reporter_causality: result,
    company_causality_who_umc: null,
    company_causality_binary: null,
  };
}

/**
 * 의심약물(G.k.1 = '1')이 될 때 g_k_9_i_drug_reaction_matrix[0] 를 초기화한다.
 * 기존 값은 보존하고, 평가자/평가결과가 비어 있을 때만 기본값을 채운다.
 */
export function ensureSuspectAssessment(drug: DrugItem, c: CaseLike): DrugItem {
  const parsed = parsedReactionCausality(c);
  const existing = drug.g_k_9_i_drug_reaction_matrix[0];
  if (!existing) {
    return {
      ...drug,
      g_k_9_i_drug_reaction_matrix: [createAssessment(primaryReactionId(c), parsed || null)],
    };
  }
  const hasResult = Boolean(existing.result_of_assessment ?? existing.reporter_causality);
  const filled: DrugReactionAssessment = {
    ...existing,
    source_of_assessment: existing.source_of_assessment || DEFAULT_SOURCE_OF_ASSESSMENT,
    result_of_assessment: hasResult ? existing.result_of_assessment ?? existing.reporter_causality : parsed || null,
    reporter_causality: hasResult ? existing.reporter_causality ?? existing.result_of_assessment ?? null : parsed || null,
  };
  return { ...drug, g_k_9_i_drug_reaction_matrix: [filled, ...drug.g_k_9_i_drug_reaction_matrix.slice(1)] };
}

/** 화면 표시값: result_of_assessment ?? reporter_causality ?? reactions[0].investigator_causality_who_umc ?? '' */
export function resolveAssessmentView(drug: DrugItem, c: CaseLike): AssessmentView {
  const m = drug.g_k_9_i_drug_reaction_matrix[0];
  return {
    source: m?.source_of_assessment ?? DEFAULT_SOURCE_OF_ASSESSMENT,
    method: m?.method_of_assessment ?? '',
    result: m?.result_of_assessment ?? m?.reporter_causality ?? parsedReactionCausality(c),
  };
}

/** 평가자/방법/결과 편집 반영. 평가결과는 result_of_assessment 와 reporter_causality 를 함께 갱신한다. */
export function patchAssessment(drug: DrugItem, c: CaseLike, patch: AssessmentPatch): DrugItem {
  const base = drug.g_k_9_i_drug_reaction_matrix[0] ?? createAssessment(primaryReactionId(c), null);
  const next: DrugReactionAssessment = { ...base };
  if (patch.source !== undefined) next.source_of_assessment = patch.source;
  if (patch.method !== undefined) next.method_of_assessment = patch.method;
  if (patch.result !== undefined) {
    next.result_of_assessment = patch.result;
    next.reporter_causality = patch.result;
  }
  return { ...drug, g_k_9_i_drug_reaction_matrix: [next, ...drug.g_k_9_i_drug_reaction_matrix.slice(1)] };
}
