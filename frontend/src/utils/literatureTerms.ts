import type { CaseRecord } from '../types/case';

export interface LiteratureSearchTerms {
  drugTerms: string[];
  aeTerms: string[];
}

export type LiteratureTermSource = 'step4_search' | 'extracted_fallback';

export interface ResolvedLiteratureTerms {
  /** Effective drug terms sent to external AI (Step 4 search terms first, extracted fallback if empty) */
  drugTerms: string[];
  /** Effective AE terms sent to external AI (Step 4 search terms first, extracted fallback if empty) */
  aeTerms: string[];
  /** Step 4 actual searched drug terms only (empty if Step 4 was not run) */
  step4DrugTerms: string[];
  /** Step 4 actual searched AE terms only (empty if Step 4 was not run) */
  step4AeTerms: string[];
  drugSource: LiteratureTermSource;
  aeSource: LiteratureTermSource;
}

export function normalizeLiteratureTerms(raw?: string | string[] | null): string[] {
  if (!raw) return [];
  const items = Array.isArray(raw) ? raw : [raw];
  const out: string[] = [];
  for (const item of items) {
    if (!item) continue;
    for (const part of item.split(',')) {
      const cleaned = part.replace(/\s+/g, ' ').trim();
      if (cleaned && !out.includes(cleaned)) {
        out.push(cleaned);
      }
    }
  }
  return out;
}

export function extractFallbackDrugSubstances(caseRecord: CaseRecord): string[] {
  const out: string[] = [];
  for (const d of caseRecord.e2b.drugs) {
    if (d.g_k_1_characterization !== '1' && d.g_k_1_characterization !== '3') continue;
    const subs = d.g_k_2_3_r_substances
      .map((s) => (s.substance_name || '').trim())
      .filter(Boolean);
    const candidates =
      subs.length > 0
        ? subs
        : d.g_k_2_2_medicinal_product_name && d.g_k_2_2_medicinal_product_name.trim()
          ? [d.g_k_2_2_medicinal_product_name.trim()]
          : [];
    for (const name of candidates) {
      if (!out.includes(name)) {
        out.push(name);
      }
    }
  }
  return out;
}

export function extractFallbackEventTerms(caseRecord: CaseRecord): string[] {
  const out: string[] = [];
  for (const rx of caseRecord.e2b.reactions) {
    const term = (rx.e_i_1_1a_verbatim_term || rx.term_en || rx.term_ko || '').trim();
    if (term && !out.includes(term)) {
      out.push(term);
    }
  }
  return out;
}

export function resolveLiteratureSurveyTerms(
  caseRecord: CaseRecord,
  searchedTerms?: LiteratureSearchTerms | null,
): ResolvedLiteratureTerms {
  const stateDrugs = normalizeLiteratureTerms(searchedTerms?.drugTerms);
  const storedDrugs = normalizeLiteratureTerms(caseRecord.medical_assessment.pubmed.drug_terms);
  const step4DrugTerms = stateDrugs.length > 0 ? stateDrugs : storedDrugs;

  const stateAes = normalizeLiteratureTerms(searchedTerms?.aeTerms);
  const storedAes = normalizeLiteratureTerms(caseRecord.medical_assessment.pubmed.ae_terms);
  const step4AeTerms = stateAes.length > 0 ? stateAes : storedAes;

  const fallbackDrugs = extractFallbackDrugSubstances(caseRecord);
  const fallbackAes = extractFallbackEventTerms(caseRecord);

  const hasStep4Drug = step4DrugTerms.length > 0;
  const hasStep4Ae = step4AeTerms.length > 0;

  return {
    drugTerms: hasStep4Drug ? step4DrugTerms : fallbackDrugs,
    aeTerms: hasStep4Ae ? step4AeTerms : fallbackAes,
    step4DrugTerms,
    step4AeTerms,
    drugSource: hasStep4Drug ? 'step4_search' : 'extracted_fallback',
    aeSource: hasStep4Ae ? 'step4_search' : 'extracted_fallback',
  };
}

export function buildLiteratureSummarizePayload(
  caseRecord: CaseRecord,
  searchedTerms?: LiteratureSearchTerms | null,
  options?: { fetchMissingFulltext?: boolean },
): { drug_terms: string[]; ae_terms: string[]; fetch_missing_fulltext?: boolean } {
  const resolved = resolveLiteratureSurveyTerms(caseRecord, searchedTerms);
  const payload: { drug_terms: string[]; ae_terms: string[]; fetch_missing_fulltext?: boolean } = {
    drug_terms: resolved.step4DrugTerms,
    ae_terms: resolved.step4AeTerms,
  };
  if (options) {
    payload.fetch_missing_fulltext = Boolean(options.fetchMissingFulltext);
  }
  return payload;
}
