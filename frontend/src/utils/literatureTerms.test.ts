import type { CaseRecord } from '../types/case';
import {
  buildLiteratureSummarizePayload,
  normalizeLiteratureTerms,
  resolveLiteratureSurveyTerms,
} from './literatureTerms';

function assertDeepEqual(actual: unknown, expected: unknown, label: string): void {
  const a = JSON.stringify(actual);
  const e = JSON.stringify(expected);
  if (a !== e) {
    throw new Error(`[${label}] expected ${e}, got ${a}`);
  }
}

function makeCase(overrides?: {
  pubmedDrugTerms?: string[];
  pubmedAeTerms?: string[];
}): CaseRecord {
  return {
    case_id: 'TEST-1',
    e2b: {
      drugs: [
        {
          id: 'd-1',
          g_k_1_characterization: '1',
          g_k_2_2_medicinal_product_name: 'ExtractedProduct',
          g_k_2_3_r_substances: [{ substance_name: 'ExtractedSubstance', strength_value: null, strength_unit: null }],
          g_k_4_r_dosage: [],
          g_k_7_r_indications: [],
          g_k_8_action_taken: null,
          rechallenge_result: null,
          g_k_9_i_drug_reaction_matrix: [],
        },
      ],
      reactions: [
        {
          id: 'ae-1',
          e_i_1_1a_verbatim_term: 'Extracted AE',
          term_ko: null,
          term_en: 'Extracted AE',
          e_i_1_1b_language: 'en',
          meddra: {
            version: null,
            selected_llt_name: null,
            selected_llt_code: null,
            selected_pt_name: null,
            selected_pt_code: null,
            soc_name: null,
            candidates: [],
            coding_source: 'reviewer_manual',
            verified_by_reviewer: false,
          },
          e_i_3_2_seriousness: {
            death: false,
            life_threatening: false,
            hospitalization: true,
            disability: false,
            congenital_anomaly: false,
            other_medically_important: false,
          },
          e_i_4_start_date: null,
          e_i_5_end_date: null,
          e_i_7_outcome: null,
          e_i_8_medical_confirmation: true,
          severity_grade: null,
          investigator_causality_who_umc: null,
          investigator_causality_binary: null,
          clinical_course_timeline: [],
          investigator_opinion: null,
        },
      ],
    },
    medical_assessment: {
      pubmed: {
        drug_terms: overrides?.pubmedDrugTerms ?? [],
        ae_terms: overrides?.pubmedAeTerms ?? [],
        queries_used: [],
        searched_at: null,
        source_status: 'not_searched',
        error_message: null,
        articles: [],
      },
    },
  } as unknown as CaseRecord;
}

export function runLiteratureTermsTests(): void {
  // 1. Normalize deduplicates & splits CSV cleanly
  assertDeepEqual(
    normalizeLiteratureTerms(['Atorvastatin, Ezetimibe', 'Atorvastatin', '  ']),
    ['Atorvastatin', 'Ezetimibe'],
    'normalizeLiteratureTerms',
  );

  // 2. Step 4 state terms take highest priority over stored & extracted
  const cWithStored = makeCase({
    pubmedDrugTerms: ['StoredDrug'],
    pubmedAeTerms: ['StoredAE'],
  });
  const fromState = resolveLiteratureSurveyTerms(cWithStored, {
    drugTerms: ['Step4Drug'],
    aeTerms: ['Step4AE'],
  });
  assertDeepEqual(fromState.drugTerms, ['Step4Drug'], 'state drug priority');
  assertDeepEqual(fromState.aeTerms, ['Step4AE'], 'state ae priority');
  assertDeepEqual(fromState.drugSource, 'step4_search', 'state drug source');
  assertDeepEqual(fromState.aeSource, 'step4_search', 'state ae source');
  assertDeepEqual(
    buildLiteratureSummarizePayload(cWithStored, { drugTerms: ['Step4Drug'], aeTerms: ['Step4AE'] }),
    { drug_terms: ['Step4Drug'], ae_terms: ['Step4AE'] },
    'payload carries Step 4 terms',
  );
  assertDeepEqual(
    buildLiteratureSummarizePayload(cWithStored, { drugTerms: ['Step4Drug'], aeTerms: ['Step4AE'] }, { fetchMissingFulltext: true }),
    { drug_terms: ['Step4Drug'], ae_terms: ['Step4AE'], fetch_missing_fulltext: true },
    'payload carries fetch_missing_fulltext when option given',
  );
  assertDeepEqual(
    buildLiteratureSummarizePayload(cWithStored, null, {}).fetch_missing_fulltext,
    false,
    'fetch_missing_fulltext defaults to false when options object has no flag',
  );

  // 3. Stored Step 4 pubmed terms used if local state is empty (e.g., after reload)
  const fromStored = resolveLiteratureSurveyTerms(cWithStored, null);
  assertDeepEqual(fromStored.drugTerms, ['StoredDrug'], 'stored drug priority');
  assertDeepEqual(fromStored.aeTerms, ['StoredAE'], 'stored ae priority');
  assertDeepEqual(fromStored.drugSource, 'step4_search', 'stored drug source');

  // 4. Fallback to extracted values when Step 4 was not searched
  const cUnsearched = makeCase();
  const fallback = resolveLiteratureSurveyTerms(cUnsearched, null);
  assertDeepEqual(fallback.drugTerms, ['ExtractedSubstance'], 'fallback drug');
  assertDeepEqual(fallback.aeTerms, ['Extracted AE'], 'fallback ae');
  assertDeepEqual(fallback.drugSource, 'extracted_fallback', 'fallback drug source');
  assertDeepEqual(fallback.aeSource, 'extracted_fallback', 'fallback ae source');
  assertDeepEqual(
    buildLiteratureSummarizePayload(cUnsearched, null),
    { drug_terms: [], ae_terms: [] },
    'unsearched payload sends empty Step 4 arrays so backend falls back',
  );

  // 5. Partial Step 4 search (drug only) falls back only AE to extracted
  const partial = resolveLiteratureSurveyTerms(cUnsearched, {
    drugTerms: ['OnlyStep4Drug'],
    aeTerms: [],
  });
  assertDeepEqual(partial.drugTerms, ['OnlyStep4Drug'], 'partial step4 drug');
  assertDeepEqual(partial.drugSource, 'step4_search', 'partial drug source');
  assertDeepEqual(partial.aeTerms, ['Extracted AE'], 'partial ae fallback');
  assertDeepEqual(partial.aeSource, 'extracted_fallback', 'partial ae source');
}
