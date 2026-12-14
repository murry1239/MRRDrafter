import React from 'react';
import { Plus, Trash2, Pill } from 'lucide-react';
import type { CaseRecord, DrugItem } from '../../types/case';

interface DrugsTabProps {
  caseRecord: CaseRecord;
  onChange: (updated: CaseRecord) => void;
}

const inputCls =
  'w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-[16px] leading-snug text-slate-900 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500';
const labelCls = 'block text-[14.5px] font-semibold text-slate-700 mb-1.5';

export const DrugsTab: React.FC<DrugsTabProps> = ({ caseRecord, onChange }) => {
  const drugs = caseRecord.e2b.drugs;

  const setDrugs = (next: DrugItem[]) => {
    onChange({ ...caseRecord, e2b: { ...caseRecord.e2b, drugs: next } });
  };

  const updateDrug = (idx: number, patch: Partial<DrugItem>) => {
    const next = [...drugs];
    next[idx] = { ...next[idx], ...patch };
    setDrugs(next);
  };

  const addDrug = () => {
    setDrugs([
      ...drugs,
      {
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
      },
    ]);
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-sm font-bold text-slate-900">의심약물 및 병용약물 (Drugs — G.k)</h3>
          <p className="text-xs text-slate-500">
            의심약물의 성분명(Active Substance)은 PubMed 문헌 검색 쿼리에 자동 반영됩니다. 취소선/삭제 행은 자동 제외되었습니다.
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
                  onChange={(e) =>
                    updateDrug(idx, {
                      g_k_1_characterization: e.target.value as DrugItem['g_k_1_characterization'],
                    })
                  }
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
                  placeholder="영문 성분명 (PubMed 검색용)"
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
                <label className={labelCls}>적응증 (Indication, G.k.7.r)</label>
                <input
                  className={inputCls}
                  value={ind.verbatim ?? ''}
                  placeholder="미기재"
                  onChange={(e) =>
                    updateDrug(idx, {
                      g_k_7_r_indications: [{ ...ind, verbatim: e.target.value || null }],
                    })
                  }
                />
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
            </div>
          </div>
        );
      })}
    </div>
  );
};
