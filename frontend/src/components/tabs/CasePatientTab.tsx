import React from 'react';
import { Plus, Trash2 } from 'lucide-react';
import type { CaseRecord, MedicalHistoryItem, ReporterInfo } from '../../types/case';

interface CasePatientTabProps {
  caseRecord: CaseRecord;
  onChange: (updated: CaseRecord) => void;
}

const inputCls =
  'w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500';
const labelCls = 'block text-[11px] font-semibold text-slate-600 mb-1';

export const CasePatientTab: React.FC<CasePatientTabProps> = ({ caseRecord, onChange }) => {
  const { e2b } = caseRecord;
  const sr = e2b.safety_report;
  const st = e2b.study;
  const pt = e2b.patient;

  const updateE2B = (patch: Partial<CaseRecord['e2b']>) => {
    onChange({ ...caseRecord, e2b: { ...e2b, ...patch } });
  };

  const updateReporter = (index: number, patch: Partial<ReporterInfo>) => {
    const next = [...e2b.reporters];
    next[index] = { ...next[index], ...patch };
    updateE2B({ reporters: next });
  };

  const addReporter = () => {
    updateE2B({
      reporters: [
        ...e2b.reporters,
        {
          id: `rep-${e2b.reporters.length + 1}`,
          c_2_r_1_2_given_name: null,
          c_2_r_1_4_family_name: null,
          c_2_r_2_1_organization: null,
          c_2_r_2_2_department: null,
          c_2_r_3_country_code: 'KR',
          c_2_r_4_qualification: '1',
          c_2_r_5_primary_source_for_regulatory: e2b.reporters.length === 0,
        },
      ],
    });
  };

  const updateHistory = (index: number, patch: Partial<MedicalHistoryItem>) => {
    const next = [...pt.d_7_1_r_medical_history];
    next[index] = { ...next[index], ...patch };
    updateE2B({ patient: { ...pt, d_7_1_r_medical_history: next } });
  };

  const addHistory = () => {
    updateE2B({
      patient: {
        ...pt,
        d_7_1_r_medical_history: [
          ...pt.d_7_1_r_medical_history,
          {
            id: `mh-${pt.d_7_1_r_medical_history.length + 1}`,
            condition_verbatim: null,
            meddra_llt_name: null,
            meddra_llt_code: null,
            meddra_pt_name: null,
            meddra_pt_code: null,
            start_date: null,
            end_date: null,
            continuing: null,
            comment: null,
          },
        ],
      },
    });
  };

  return (
    <div className="space-y-6">
      {/* C.1 Safety Report & C.5 Study */}
      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
          <h3 className="text-sm font-bold text-slate-900 mb-3">
            보고 기본 정보 (Safety Report — C.1)
          </h3>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className={labelCls}>Sender Case ID (C.1.1) *</label>
              <input
                className={inputCls}
                value={sr.c_1_1_sender_case_id ?? ''}
                placeholder="미기재 (예: KR-SPONSOR-2026-0001)"
                onChange={(e) =>
                  updateE2B({
                    safety_report: { ...sr, c_1_1_sender_case_id: e.target.value || null },
                  })
                }
              />
            </div>
            <div>
              <label className={labelCls}>보고 유형 (Report Type, C.1.3) *</label>
              <select
                className={inputCls}
                value={sr.c_1_3_report_type ?? ''}
                onChange={(e) =>
                  updateE2B({
                    safety_report: {
                      ...sr,
                      c_1_3_report_type: (e.target.value || null) as typeof sr.c_1_3_report_type,
                    },
                  })
                }
              >
                <option value="">미기재 (선택 필요)</option>
                <option value="1">1 - Spontaneous (자발적 보고 / 시판후)</option>
                <option value="2">2 - Report from Study (임상시험 / PMS)</option>
                <option value="3">3 - Other (기타)</option>
                <option value="4">4 - Not available</option>
              </select>
            </div>
            <div>
              <label className={labelCls}>최초 입수일 (C.1.4, YYYYMMDD)</label>
              <input
                className={inputCls}
                value={sr.c_1_4_first_received_date ?? ''}
                placeholder="미기재"
                onChange={(e) =>
                  updateE2B({
                    safety_report: { ...sr, c_1_4_first_received_date: e.target.value || null },
                  })
                }
              />
            </div>
            <div>
              <label className={labelCls}>최신 정보일 (C.1.5, YYYYMMDD)</label>
              <input
                className={inputCls}
                value={sr.c_1_5_most_recent_info_date ?? ''}
                placeholder="미기재"
                onChange={(e) =>
                  updateE2B({
                    safety_report: { ...sr, c_1_5_most_recent_info_date: e.target.value || null },
                  })
                }
              />
            </div>
            <div>
              <label className={labelCls}>생성일 (C.1.2, YYYYMMDD)</label>
              <input
                className={inputCls}
                value={sr.c_1_2_creation_date ?? ''}
                placeholder="YYYYMMDD"
                onChange={(e) =>
                  updateE2B({
                    safety_report: { ...sr, c_1_2_creation_date: e.target.value || null },
                  })
                }
              />
            </div>
            <div>
              <label className={labelCls}>신속보고 대상 (C.1.7)</label>
              <select
                className={inputCls}
                value={sr.c_1_7_expedited_criteria === null ? '' : sr.c_1_7_expedited_criteria ? 'true' : 'false'}
                onChange={(e) =>
                  updateE2B({
                    safety_report: {
                      ...sr,
                      c_1_7_expedited_criteria: e.target.value === '' ? null : e.target.value === 'true',
                    },
                  })
                }
              >
                <option value="">미기재</option>
                <option value="true">Yes (예)</option>
                <option value="false">No (아니오)</option>
              </select>
            </div>
          </div>
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
          <h3 className="text-sm font-bold text-slate-900 mb-3">
            연구 / 조사 정보 (Study / PMS — C.5)
          </h3>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <label className={labelCls}>연구/조사명 (Study Name, C.5.2)</label>
              <input
                className={inputCls}
                value={st.c_5_2_study_name ?? ''}
                placeholder="미기재 (자발적 보고 시 비워둘 수 있음)"
                onChange={(e) =>
                  updateE2B({ study: { ...st, c_5_2_study_name: e.target.value || null } })
                }
              />
            </div>
            <div>
              <label className={labelCls}>프로토콜 번호 (C.5.3)</label>
              <input
                className={inputCls}
                value={st.c_5_3_sponsor_study_number ?? ''}
                placeholder="미기재"
                onChange={(e) =>
                  updateE2B({ study: { ...st, c_5_3_sponsor_study_number: e.target.value || null } })
                }
              />
            </div>
            <div>
              <label className={labelCls}>연구 유형 (C.5.4)</label>
              <select
                className={inputCls}
                value={st.c_5_4_study_type ?? ''}
                onChange={(e) =>
                  updateE2B({
                    study: {
                      ...st,
                      c_5_4_study_type: (e.target.value || null) as typeof st.c_5_4_study_type,
                    },
                  })
                }
              >
                <option value="">미기재</option>
                <option value="1">1 - Clinical trials (임상시험)</option>
                <option value="2">2 - Individual patient use</option>
                <option value="3">3 - Other studies (PMS / 관찰연구)</option>
              </select>
            </div>
            <div>
              <label className={labelCls}>기관 번호 (Site ID)</label>
              <input
                className={inputCls}
                value={st.site_id ?? ''}
                placeholder="미기재"
                onChange={(e) => updateE2B({ study: { ...st, site_id: e.target.value || null } })}
              />
            </div>
            <div>
              <label className={labelCls}>대상자 번호 (Subject ID)</label>
              <input
                className={inputCls}
                value={st.subject_id ?? ''}
                placeholder="미기재"
                onChange={(e) =>
                  updateE2B({ study: { ...st, subject_id: e.target.value || null } })
                }
              />
            </div>
          </div>
        </section>
      </div>

      {/* C.2.r Reporters */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
        <div className="flex items-center justify-between mb-3">
          <h3 className="text-sm font-bold text-slate-900">보고자 정보 (Primary Source / Reporter — C.2.r)</h3>
          <button
            type="button"
            onClick={addReporter}
            className="inline-flex items-center gap-1 rounded-lg bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-200"
          >
            <Plus className="h-3.5 w-3.5" /> 보고자 추가
          </button>
        </div>
        {e2b.reporters.length === 0 ? (
          <p className="text-xs text-rose-600">보고자 정보가 없습니다. 유효 ICSR 충족을 위해 추가해 주세요.</p>
        ) : (
          <div className="space-y-3">
            {e2b.reporters.map((rep, idx) => (
              <div key={rep.id || idx} className="grid gap-3 rounded-lg border border-slate-200 bg-slate-50/60 p-3 sm:grid-cols-6">
                <div>
                  <label className={labelCls}>이름 (Given)</label>
                  <input
                    className={inputCls}
                    value={rep.c_2_r_1_2_given_name ?? ''}
                    placeholder="미기재"
                    onChange={(e) => updateReporter(idx, { c_2_r_1_2_given_name: e.target.value || null })}
                  />
                </div>
                <div>
                  <label className={labelCls}>성 (Family)</label>
                  <input
                    className={inputCls}
                    value={rep.c_2_r_1_4_family_name ?? ''}
                    placeholder="미기재"
                    onChange={(e) => updateReporter(idx, { c_2_r_1_4_family_name: e.target.value || null })}
                  />
                </div>
                <div className="sm:col-span-2">
                  <label className={labelCls}>기관명 (Organization)</label>
                  <input
                    className={inputCls}
                    value={rep.c_2_r_2_1_organization ?? ''}
                    placeholder="미기재"
                    onChange={(e) => updateReporter(idx, { c_2_r_2_1_organization: e.target.value || null })}
                  />
                </div>
                <div>
                  <label className={labelCls}>자격 (C.2.r.4)</label>
                  <select
                    className={inputCls}
                    value={rep.c_2_r_4_qualification ?? ''}
                    onChange={(e) =>
                      updateReporter(idx, {
                        c_2_r_4_qualification: (e.target.value || null) as ReporterInfo['c_2_r_4_qualification'],
                      })
                    }
                  >
                    <option value="">미기재</option>
                    <option value="1">1 - Physician (의사)</option>
                    <option value="2">2 - Pharmacist (약사)</option>
                    <option value="3">3 - Other HCP</option>
                    <option value="4">4 - Lawyer</option>
                    <option value="5">5 - Consumer</option>
                  </select>
                </div>
                <div className="flex items-end gap-2">
                  <div className="flex-1">
                    <label className={labelCls}>국가 (ISO)</label>
                    <input
                      className={inputCls}
                      value={rep.c_2_r_3_country_code ?? ''}
                      placeholder="KR"
                      onChange={(e) =>
                        updateReporter(idx, { c_2_r_3_country_code: e.target.value.toUpperCase() || null })
                      }
                    />
                  </div>
                  <button
                    type="button"
                    onClick={() => updateE2B({ reporters: e2b.reporters.filter((_, i) => i !== idx) })}
                    className="rounded-lg p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                    title="삭제"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Section D — Patient & Medical History */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
        <h3 className="text-sm font-bold text-slate-900 mb-3">환자 정보 (Patient Characteristics — D)</h3>
        <div className="grid gap-3 sm:grid-cols-6">
          <div className="sm:col-span-2">
            <label className={labelCls}>환자 식별자 / 이니셜 (D.1)</label>
            <input
              className={inputCls}
              value={pt.d_1_patient_id ?? ''}
              placeholder="미기재"
              onChange={(e) =>
                updateE2B({ patient: { ...pt, d_1_patient_id: e.target.value || null } })
              }
            />
          </div>
          <div>
            <label className={labelCls}>성별 (D.5)</label>
            <select
              className={inputCls}
              value={pt.d_5_sex ?? ''}
              onChange={(e) =>
                updateE2B({
                  patient: { ...pt, d_5_sex: (e.target.value || null) as typeof pt.d_5_sex },
                })
              }
            >
              <option value="">미기재</option>
              <option value="1">1 - Male (남성)</option>
              <option value="2">2 - Female (여성)</option>
            </select>
          </div>
          <div>
            <label className={labelCls}>연령 (D.2.2a)</label>
            <input
              type="number"
              className={inputCls}
              value={pt.d_2_2a_age_value ?? ''}
              placeholder="미기재"
              onChange={(e) =>
                updateE2B({
                  patient: {
                    ...pt,
                    d_2_2a_age_value: e.target.value === '' ? null : Number(e.target.value),
                  },
                })
              }
            />
          </div>
          <div>
            <label className={labelCls}>생년월일 (D.2.1)</label>
            <input
              className={inputCls}
              value={pt.d_2_1_birth_date ?? ''}
              placeholder="미기재 (YYYYMMDD)"
              onChange={(e) =>
                updateE2B({ patient: { ...pt, d_2_1_birth_date: e.target.value || null } })
              }
            />
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className={labelCls}>체중(kg)</label>
              <input
                type="number"
                step="0.1"
                className={inputCls}
                value={pt.d_3_body_weight_kg ?? ''}
                placeholder="미기재"
                onChange={(e) =>
                  updateE2B({
                    patient: {
                      ...pt,
                      d_3_body_weight_kg: e.target.value === '' ? null : Number(e.target.value),
                    },
                  })
                }
              />
            </div>
            <div>
              <label className={labelCls}>신장(cm)</label>
              <input
                type="number"
                step="0.1"
                className={inputCls}
                value={pt.d_4_height_cm ?? ''}
                placeholder="미기재"
                onChange={(e) =>
                  updateE2B({
                    patient: {
                      ...pt,
                      d_4_height_cm: e.target.value === '' ? null : Number(e.target.value),
                    },
                  })
                }
              />
            </div>
          </div>
        </div>

        {/* Medical History Table */}
        <div className="mt-5">
          <div className="flex items-center justify-between mb-2">
            <h4 className="text-xs font-bold text-slate-700">주요 병력 (Medical History — D.7.1.r)</h4>
            <button
              type="button"
              onClick={addHistory}
              className="inline-flex items-center gap-1 rounded-lg bg-slate-100 px-2 py-1 text-xs font-medium text-slate-700 hover:bg-slate-200"
            >
              <Plus className="h-3.5 w-3.5" /> 병력 추가
            </button>
          </div>
          <div className="space-y-2">
            {pt.d_7_1_r_medical_history.map((mh, idx) => (
              <div key={mh.id || idx} className="grid gap-2 rounded-lg border border-slate-200 bg-slate-50/50 p-2.5 sm:grid-cols-12">
                <div className="sm:col-span-4">
                  <input
                    className={inputCls}
                    value={mh.condition_verbatim ?? ''}
                    placeholder="질환명 (Verbatim)"
                    onChange={(e) => updateHistory(idx, { condition_verbatim: e.target.value || null })}
                  />
                </div>
                <div className="sm:col-span-2">
                  <input
                    className={inputCls}
                    value={mh.start_date ?? ''}
                    placeholder="시작일 (YYYYMMDD)"
                    onChange={(e) => updateHistory(idx, { start_date: e.target.value || null })}
                  />
                </div>
                <div className="sm:col-span-2">
                  <input
                    className={inputCls}
                    value={mh.end_date ?? ''}
                    placeholder="종료일 (미기재)"
                    onChange={(e) => updateHistory(idx, { end_date: e.target.value || null })}
                  />
                </div>
                <div className="sm:col-span-3">
                  <input
                    className={inputCls}
                    value={mh.comment ?? ''}
                    placeholder="비고"
                    onChange={(e) => updateHistory(idx, { comment: e.target.value || null })}
                  />
                </div>
                <div className="sm:col-span-1 flex justify-end">
                  <button
                    type="button"
                    onClick={() =>
                      updateE2B({
                        patient: {
                          ...pt,
                          d_7_1_r_medical_history: pt.d_7_1_r_medical_history.filter((_, i) => i !== idx),
                        },
                      })
                    }
                    className="rounded p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>
    </div>
  );
};
