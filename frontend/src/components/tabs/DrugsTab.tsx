import React, { useState } from 'react';
import { Plus, Trash2, Pill, Search } from 'lucide-react';
import type { CaseRecord, DrugItem, MedDRASearchItem } from '../../types/case';
import { MedDRABrowserModal } from '../MedDRABrowserModal';
import {
  DEFAULT_SOURCE_OF_ASSESSMENT,
  WHO_UMC_CATEGORIES,
  ensureSuspectAssessment,
  patchAssessment,
  resolveAssessmentView,
} from '../../utils/drugCausality';

interface DrugsTabProps {
  caseRecord: CaseRecord;
  onChange: (updated: CaseRecord) => void;
}

const inputCls =
  'w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-[16px] leading-snug text-slate-900 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500';
const labelCls = 'block text-[14.5px] font-semibold text-slate-700 mb-1.5';

export const DrugsTab: React.FC<DrugsTabProps> = ({ caseRecord, onChange }) => {
  const [meddraDrugIdx, setMeddraDrugIdx] = useState<number | null>(null);
  const drugs = caseRecord.e2b.drugs;

  const setDrugs = (next: DrugItem[]) => {
    onChange({ ...caseRecord, e2b: { ...caseRecord.e2b, drugs: next } });
  };

  const updateDrug = (idx: number, patch: Partial<DrugItem>) => {
    const next = [...drugs];
    next[idx] = { ...next[idx], ...patch };
    setDrugs(next);
  };

  const changeRole = (idx: number, role: DrugItem['g_k_1_characterization']) => {
    const current = drugs[idx];
    const changed: DrugItem = { ...current, g_k_1_characterization: role };
    // Concomitant(2) -> Suspect(1): 인과관계 평가(G.k.9.i.2.r) 행 초기화(기존 값 보존)
    const next = role === '1' && current.g_k_1_characterization !== '1' ? ensureSuspectAssessment(changed, caseRecord) : changed;
    const all = [...drugs];
    all[idx] = next;
    setDrugs(all);
  };

  const editAssessment = (idx: number, patch: { source?: string; method?: string; result?: string }) => {
    const all = [...drugs];
    all[idx] = patchAssessment(drugs[idx], caseRecord, patch);
    setDrugs(all);
  };

  const applyIndicationMedDRA = (idx: number, item: MedDRASearchItem) => {
    const drug = drugs[idx];
    const ind = drug.g_k_7_r_indications[0] || {
      verbatim: null,
      indication_ko: null,
      indication_en: null,
      meddra_pt_name: null,
      meddra_pt_code: null,
    };
    updateDrug(idx, {
      g_k_7_r_indications: [
        {
          ...ind,
          verbatim: ind.verbatim || item.llt_name_en || item.llt_name_ko,
          meddra_version: item.version,
          meddra_llt_code: item.llt_code,
          meddra_llt_name: item.llt_name_en,
          meddra_llt_name_ko: item.llt_name_ko || null,
          meddra_pt_code: item.pt_code,
          meddra_pt_name: item.pt_name_en,
          meddra_pt_name_ko: item.pt_name_ko || null,
          meddra_soc_name: item.primary_soc_name_en || null,
        },
      ],
    });
  };

  const addDrug = () => {
    const newDrug: DrugItem = {
      id: `drug-${drugs.length + 1}`,
      g_k_1_characterization: '1',
      g_k_2_2_medicinal_product_name: null,
      g_k_2_3_r_substances: [{ substance_name: null, strength_value: null, strength_unit: null }],
      g_k_4_r_dosage: [
        {
          dose_value: null,
          dose_unit: null,
          frequency_text: null,
          start_date: null,
          end_date: null,
          ongoing: null,
          route: null,
          route_e2b_code: null,
          dosage_text: null,
        },
      ],
      g_k_7_r_indications: [
        { verbatim: null, indication_ko: null, indication_en: null, meddra_pt_name: null, meddra_pt_code: null },
      ],
      g_k_8_action_taken: null,
      rechallenge_result: null,
      g_k_9_i_drug_reaction_matrix: [],
    };
    // 새 의심약물('1')은 인과관계 평가(G.k.9.i.2.r) 행을 기본값으로 초기화
    setDrugs([...drugs, ensureSuspectAssessment(newDrug, caseRecord)]);
  };

  const activeInd =
    meddraDrugIdx !== null && drugs[meddraDrugIdx]
      ? drugs[meddraDrugIdx].g_k_7_r_indications[0]
      : null;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-sm font-bold text-slate-900">의심약물 및 병용약물 (Drugs — G.k)</h3>
          <p className="text-xs text-slate-500">
            의심약물의 성분명(Active Substance)은 문헌검색기4MRR 키워드에 자동 반영되며, 적응증(G.k.7.r)에 오프라인 MedDRA 코딩을 적용할 수 있습니다.
          </p>
        </div>
        <button
          type="button"
          onClick={addDrug}
          className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-700"
        >
          <Plus className="h-3.5 w-3.5" /> 약물 추가
        </button>
      </div>

      {drugs.map((drug, idx) => {
        const sub = drug.g_k_2_3_r_substances[0] || { substance_name: null, strength_value: null, strength_unit: null };
        const dos = drug.g_k_4_r_dosage[0] || {
          dose_value: null,
          dose_unit: null,
          frequency_text: null,
          start_date: null,
          end_date: null,
          ongoing: null,
          route: null,
          route_e2b_code: null,
          dosage_text: null,
        };
        const ind = drug.g_k_7_r_indications[0] || {
          verbatim: null,
          indication_ko: null,
          indication_en: null,
          meddra_pt_name: null,
          meddra_pt_code: null,
        };
        const isSuspect = drug.g_k_1_characterization === '1';
        const assessment = resolveAssessmentView(drug, caseRecord);

        return (
          <div
            key={drug.id || idx}
            className={`rounded-xl border p-5 shadow-xs ${
              isSuspect ? 'border-blue-200 bg-blue-50/20' : 'border-slate-200 bg-white'
            }`}
          >
            <div className="flex items-center justify-between mb-3">
              <div className="flex items-center gap-2">
                <Pill className={`h-4 w-4 ${isSuspect ? 'text-blue-600' : 'text-slate-400'}`} />
                <span className="text-sm font-bold text-slate-900">
                  #{idx + 1} {drug.g_k_2_2_medicinal_product_name || '제품명 미기재'}
                </span>
                <span
                  className={`rounded-full px-2 py-0.5 text-[14px] font-bold ${
                    isSuspect ? 'bg-blue-100 text-blue-800' : 'bg-slate-100 text-slate-600'
                  }`}
                >
                  {isSuspect ? 'SUSPECT (의심약물)' : drug.g_k_1_characterization === '2' ? 'CONCOMITANT (병용약물)' : 'OTHER'}
                </span>
              </div>
              <button
                type="button"
                onClick={() => setDrugs(drugs.filter((_, i) => i !== idx))}
                className="rounded-lg p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
              >
                <Trash2 className="h-4 w-4" />
              </button>
            </div>

            <div className="grid gap-3 sm:grid-cols-4">
              <div>
                <label className={labelCls}>역할 (Role, G.k.1)</label>
                <select
                  className={inputCls}
                  value={drug.g_k_1_characterization}
                  onChange={(e) => changeRole(idx, e.target.value as DrugItem['g_k_1_characterization'])}
                >
                  <option value="1">1 - Suspect (의심약물)</option>
                  <option value="2">2 - Concomitant (병용약물)</option>
                  <option value="3">3 - Interacting (상호작용)</option>
                  <option value="4">4 - Drug Not Administered</option>
                </select>
              </div>
              <div>
                <label className={labelCls}>제품명 (Product Name, G.k.2.2)</label>
                <input
                  className={inputCls}
                  value={drug.g_k_2_2_medicinal_product_name ?? ''}
                  placeholder="미기재"
                  onChange={(e) =>
                    updateDrug(idx, { g_k_2_2_medicinal_product_name: e.target.value || null })
                  }
                />
              </div>
              <div>
                <label className={labelCls}>성분명 (Active Substance, G.k.2.3.r)</label>
                <input
                  className={inputCls}
                  value={sub.substance_name ?? ''}
                  placeholder="영문 성분명 (문헌 검색용)"
                  onChange={(e) =>
                    updateDrug(idx, {
                      g_k_2_3_r_substances: [{ ...sub, substance_name: e.target.value || null }],
                    })
                  }
                />
              </div>
              <div>
                <label className={labelCls}>조치 (Action Taken, G.k.8)</label>
                <select
                  className={inputCls}
                  value={drug.g_k_8_action_taken ?? ''}
                  onChange={(e) =>
                    updateDrug(idx, {
                      g_k_8_action_taken: (e.target.value || null) as DrugItem['g_k_8_action_taken'],
                    })
                  }
                >
                  <option value="">미기재</option>
                  <option value="1">1 - Drug withdrawn (투여 중단)</option>
                  <option value="2">2 - Dose reduced (감량)</option>
                  <option value="3">3 - Dose increased (증량)</option>
                  <option value="4">4 - Dose not changed (유지)</option>
                  <option value="0">0 - Unknown</option>
                  <option value="9">9 - Not applicable</option>
                </select>
              </div>

              <div className="sm:col-span-2">
                <label className={labelCls}>용법·용량 요약 (Dosage Text, G.k.4.r)</label>
                <input
                  className={inputCls}
                  value={dos.dosage_text ?? ''}
                  placeholder="예: 200 mg IV every 3 weeks"
                  onChange={(e) =>
                    updateDrug(idx, {
                      g_k_4_r_dosage: [{ ...dos, dosage_text: e.target.value || null }],
                    })
                  }
                />
              </div>
              <div>
                <label className={labelCls}>투여 경로 (Route)</label>
                <input
                  className={inputCls}
                  value={dos.route ?? ''}
                  placeholder="예: Intravenous / Oral"
                  onChange={(e) =>
                    updateDrug(idx, { g_k_4_r_dosage: [{ ...dos, route: e.target.value || null }] })
                  }
                />
              </div>
              <div>
                <label className={labelCls}>적응증 / 투여목적 (Indication, G.k.7.r)</label>
                <div className="flex gap-1.5">
                  <input
                    className={inputCls}
                    value={ind.verbatim ?? ind.indication_ko ?? ind.indication_en ?? ''}
                    placeholder="미기재"
                    onChange={(e) =>
                      updateDrug(idx, {
                        g_k_7_r_indications: [{ ...ind, verbatim: e.target.value || null }],
                      })
                    }
                  />
                  <button
                    type="button"
                    onClick={() => setMeddraDrugIdx(idx)}
                    title="적응증 MedDRA 검색 (G.k.7.r.2)"
                    className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-indigo-300 bg-indigo-50 px-2.5 py-2 text-[14px] font-bold text-indigo-800 hover:bg-indigo-100 cursor-pointer"
                  >
                    <Search className="h-4 w-4" />
                    MedDRA
                  </button>
                </div>
                {ind.meddra_llt_code && (
                  <div className="mt-1.5 inline-flex flex-wrap items-center gap-1.5 rounded-lg bg-indigo-50 px-2.5 py-1 text-[13.5px] font-semibold text-indigo-900 ring-1 ring-indigo-200">
                    <span className="font-mono font-bold text-indigo-700">{ind.meddra_llt_code}</span>
                    <span>|</span>
                    <span>
                      {ind.meddra_llt_name || ind.meddra_llt_name_ko} →{' '}
                      <strong>{ind.meddra_pt_name || ind.meddra_pt_name_ko}</strong>
                    </span>
                    {ind.meddra_version && (
                      <span className="text-[12.5px] text-indigo-600">(v{ind.meddra_version})</span>
                    )}
                  </div>
                )}
              </div>

              <div>
                <label className={labelCls}>투여 시작일 (YYYYMMDD)</label>
                <input
                  className={inputCls}
                  value={dos.start_date ?? ''}
                  placeholder="미기재"
                  onChange={(e) =>
                    updateDrug(idx, { g_k_4_r_dosage: [{ ...dos, start_date: e.target.value || null }] })
                  }
                />
              </div>
              <div>
                <label className={labelCls}>투여 종료일 (YYYYMMDD)</label>
                <input
                  className={inputCls}
                  value={dos.end_date ?? ''}
                  placeholder="진행중 / 미기재"
                  onChange={(e) =>
                    updateDrug(idx, { g_k_4_r_dosage: [{ ...dos, end_date: e.target.value || null }] })
                  }
                />
              </div>

              {isSuspect && (
                <div className="sm:col-span-4 rounded-lg border border-blue-200 bg-white p-3.5">
                  <div className="mb-2 text-[14.5px] font-bold text-blue-900">
                    인과관계 평가 (SAE Report 기준 · G.k.9.i.2.r)
                  </div>
                  <div className="grid gap-3 sm:grid-cols-3">
                    <div>
                      <label className={labelCls}>평가자 (G.k.9.i.2.r.1)</label>
                      <input
                        className={inputCls}
                        value={assessment.source}
                        placeholder={DEFAULT_SOURCE_OF_ASSESSMENT}
                        onChange={(e) => editAssessment(idx, { source: e.target.value })}
                      />
                    </div>
                    <div>
                      <label className={labelCls}>평가방법 (G.k.9.i.2.r.2)</label>
                      <input
                        className={inputCls}
                        value={assessment.method}
                        placeholder="예: WHO-UMC, Naranjo"
                        onChange={(e) => editAssessment(idx, { method: e.target.value })}
                      />
                    </div>
                    <div>
                      <label className={labelCls}>평가결과 (G.k.9.i.2.r.3)</label>
                      <input
                        className={inputCls}
                        list={`who-umc-options-${idx}`}
                        value={assessment.result}
                        placeholder="예: Possible (가능함)"
                        onChange={(e) => editAssessment(idx, { result: e.target.value })}
                      />
                      <datalist id={`who-umc-options-${idx}`}>
                        {WHO_UMC_CATEGORIES.map((c) => (
                          <option key={c} value={c} />
                        ))}
                      </datalist>
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        );
      })}

      <MedDRABrowserModal
        open={meddraDrugIdx !== null}
        targetLabel={
          meddraDrugIdx !== null
            ? `투여목적 / 적응증 (G.k.7.r) — #${meddraDrugIdx + 1} ${drugs[meddraDrugIdx]?.g_k_2_2_medicinal_product_name || ''}`
            : undefined
        }
        initialQuery={
          activeInd?.indication_en ||
          activeInd?.indication_ko ||
          activeInd?.verbatim ||
          activeInd?.meddra_pt_name ||
          ''
        }
        onSelect={(item) => {
          if (meddraDrugIdx !== null) {
            applyIndicationMedDRA(meddraDrugIdx, item);
          }
        }}
        onClose={() => setMeddraDrugIdx(null)}
      />
    </div>
  );
};
