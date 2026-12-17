import type { DrugItem } from '../types/case';
import {
  DEFAULT_SOURCE_OF_ASSESSMENT,
  ensureSuspectAssessment,
  patchAssessment,
  resolveAssessmentView,
  type CaseLike,
} from './drugCausality';

function assertEq(actual: unknown, expected: unknown, label: string): void {
  const a = JSON.stringify(actual);
  const e = JSON.stringify(expected);
  if (a !== e) {
    throw new Error(`[${label}] expected ${e}, got ${a}`);
  }
}

function makeCase(parsed: string | null): CaseLike {
  return { e2b: { reactions: [{ id: 'ae-7', investigator_causality_who_umc: parsed }] } };
}

function makeDrug(role: DrugItem['g_k_1_characterization']): DrugItem {
  return {
    id: 'd-1',
    g_k_1_characterization: role,
    g_k_2_2_medicinal_product_name: 'P',
    g_k_2_3_r_substances: [],
    g_k_4_r_dosage: [],
    g_k_7_r_indications: [],
    g_k_8_action_taken: null,
    rechallenge_result: null,
    g_k_9_i_drug_reaction_matrix: [],
  };
}

export function runDrugCausalityTests(): void {
  const c = makeCase('Possible');

  // 1. Concomitant -> Suspect initializes matrix[0] with default assessor and parsed result
  const init = ensureSuspectAssessment(makeDrug('1'), c).g_k_9_i_drug_reaction_matrix[0];
  assertEq(init.reaction_id, 'ae-7', 'reaction id');
  assertEq(init.source_of_assessment, DEFAULT_SOURCE_OF_ASSESSMENT, 'default source');
  assertEq(init.result_of_assessment, 'Possible', 'prefilled result');
  assertEq(init.reporter_causality, 'Possible', 'reporter causality synced');

  // 2. Existing values preserved; blank result pre-filled from parsed reaction
  const withExisting: DrugItem = {
    ...makeDrug('1'),
    g_k_9_i_drug_reaction_matrix: [
      { ...init, source_of_assessment: 'Custom', method_of_assessment: 'Naranjo', result_of_assessment: null, reporter_causality: null },
    ],
  };
  const kept = ensureSuspectAssessment(withExisting, makeCase('Unlikely')).g_k_9_i_drug_reaction_matrix[0];
  assertEq(kept.source_of_assessment, 'Custom', 'existing source preserved');
  assertEq(kept.method_of_assessment, 'Naranjo', 'existing method preserved');
  assertEq(kept.result_of_assessment, 'Unlikely', 'blank result prefilled');

  // 3. No reactions parsed -> fallback reaction id, null result
  const noRx = ensureSuspectAssessment(makeDrug('1'), { e2b: { reactions: [] } }).g_k_9_i_drug_reaction_matrix[0];
  assertEq([noRx.reaction_id, noRx.result_of_assessment], ['ae-1', null], 'no reaction fallback');

  // 4. Editing result updates both result_of_assessment and reporter_causality
  const edited = patchAssessment(ensureSuspectAssessment(makeDrug('1'), c), c, { result: 'Certain' });
  const m = edited.g_k_9_i_drug_reaction_matrix[0];
  assertEq([m.result_of_assessment, m.reporter_causality], ['Certain', 'Certain'], 'result edit sync');
  assertEq(resolveAssessmentView(edited, c).result, 'Certain', 'view shows edit');

  // 5. User can clear the result (empty string is not replaced by parsed fallback)
  const cleared = patchAssessment(edited, c, { result: '' });
  assertEq(resolveAssessmentView(cleared, c).result, '', 'cleared result stays empty');

  // 6. View falls back to parsed reaction causality when matrix is empty; defaults for source/method
  assertEq(resolveAssessmentView(makeDrug('1'), c), { source: DEFAULT_SOURCE_OF_ASSESSMENT, method: '', result: 'Possible' }, 'view fallback');

  // 7. Patching method/source on an empty matrix creates the row without touching the result
  const p = patchAssessment(makeDrug('1'), c, { method: 'WHO-UMC', source: 'Sub-I' }).g_k_9_i_drug_reaction_matrix[0];
  assertEq([p.method_of_assessment, p.source_of_assessment, p.result_of_assessment], ['WHO-UMC', 'Sub-I', null], 'patch on empty');
}
