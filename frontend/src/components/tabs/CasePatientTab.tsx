import React, { useState } from 'react';
import { Plus, Search, Trash2 } from 'lucide-react';
import type {
  CaseRecord,
  MedDRASearchItem,
  MedicalHistoryItem,
  ReporterInfo,
} from '../../types/case';
import { MedDRABrowserModal } from '../MedDRABrowserModal';

interface CasePatientTabProps {
  caseRecord: CaseRecord;
  onChange: (updated: CaseRecord) => void;
}

const inputCls =
  'w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-[16px] leading-snug text-slate-900 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500';
const labelCls = 'block text-[14.5px] font-semibold text-slate-700 mb-1.5';

export const CasePatientTab: React.FC<CasePatientTabProps> = ({ caseRecord, onChange }) => {
  const { e2b } = caseRecord;
  const sr = e2b.safety_report;
  const st = e2b.study;
  const pt = e2b.patient;
  const [meddraMhIdx, setMeddraMhIdx] = useState<number | null>(null);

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
          phone: null,
          email: null,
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
            condition_ko: null,
            condition_en: null,
            meddra_llt_name: null,
            meddra_llt_code: null,
            meddra_pt_name: null,
            meddra_pt_code: null,
            start_date: null,
            start_date_raw: null,
            end_date: null,
            end_date_raw: null,
            continuing: null,
            comment: null,
          },
        ],
      },
    });
  };

  return (
    <div className="space-y-6">
      {/* C.1 Safety Report & C.5 Study (PV08B-V03 Header & Section A) */}
      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
          <h3 className="text-sm font-bold text-slate-900 mb-3">
            보고 기본 정보 (PV08B-V03 Header / Section A · C.1)
          </h3>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className={labelCls}>Source (보고 출처)</label>
              <select
                className={inputCls}
                value={sr.report_source || 'solicited'}
                onChange={(e) =>
                  updateE2B({
                    safety_report: {
                      ...sr,
                      report_source: e.target.value as 'solicited' | 'unsolicited',
                    },
                  })
                }
              >
                <option value="solicited">■ Solicited (연구/PMS 보고)</option>
                <option value="unsolicited">■ Unsolicited / Spontaneous (자발적 보고)</option>
              </select>
            </div>
            <div>
              <label className={labelCls}>최초 / 추적보고 (Initial / Follow-up)</label>
              <div className="flex gap-2">
                <select
                  className={inputCls}
                  value={sr.report_category || 'initial'}
                  onChange={(e) =>
                    updateE2B({
                      safety_report: {
                        ...sr,
                        report_category: e.target.value as 'initial' | 'followup',
                      },
                    })
                  }
                >
                  <option value="initial">Initial (최초보고)</option>
                  <option value="followup">Follow up (추적보고)</option>
                </select>
                {sr.report_category === 'followup' && (
                  <input
                    className={`${inputCls} w-20`}
                    placeholder="F/U #"
                    value={sr.followup_number ?? ''}
                    onChange={(e) =>
                      updateE2B({
                        safety_report: { ...sr, followup_number: e.target.value || null },
                      })
                    }
                  />
                )}
              </div>
            </div>
            <div className="sm:col-span-2">
              <label className={labelCls}>의뢰자 관리번호 / Management No. (C.1.1) *</label>
              <input
                className={inputCls}
                value={sr.management_no ?? sr.c_1_1_sender_case_id ?? ''}
                placeholder="예: ID-ATO-OS02_000-000_00_0"
                onChange={(e) => {
                  const val = e.target.value || null;
                  updateE2B({
                    safety_report: { ...sr, management_no: val, c_1_1_sender_case_id: val },
                  });
                }}
              />
            </div>
            <div>
              <label className={labelCls}>연구책임자 발생인지일 (YYYY-MM-DD)</label>
              <input
                className={inputCls}
                value={sr.investigator_awareness_date ?? sr.c_1_4_first_received_date ?? ''}
                placeholder="2026-08-10"
                onChange={(e) =>
                  updateE2B({
                    safety_report: {
                      ...sr,
                      investigator_awareness_date: e.target.value || null,
                      c_1_4_first_received_date: e.target.value.replace(/\D/g, '') || null,
                    },
                  })
                }
              />
            </div>
            <div>
              <label className={labelCls}>의뢰자 인지일 (Awareness Date of Ildong)</label>
              <input
                className={inputCls}
                value={sr.sponsor_awareness_date ?? sr.investigator_awareness_date ?? ''}
                placeholder="2026-08-10 (15일 기한 자동 계산 기준)"
                onChange={(e) =>
                  updateE2B({
                    safety_report: { ...sr, sponsor_awareness_date: e.target.value || null },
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
                <option value="">미기재</option>
                <option value="1">1 - Spontaneous (자발적 보고)</option>
                <option value="2">2 - Report from Study (연구 / PMS)</option>
                <option value="3">3 - Other</option>
                <option value="4">4 - Not available</option>
              </select>
            </div>
            <div>
              <label className={labelCls}>이상사례 순번 (MRR 파일명용)</label>
              <input
                className={inputCls}
                value={sr.ae_sequence_no ?? '00'}
                placeholder="00"
                onChange={(e) =>
                  updateE2B({
                    safety_report: { ...sr, ae_sequence_no: e.target.value || null },
                  })
                }
              />
            </div>
          </div>
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
          <h3 className="text-sm font-bold text-slate-900 mb-3">
            연구 / 기관 정보 (Protocol & Institution — C.5)
          </h3>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className={labelCls}>과제번호 / Protocol No. (C.5.3)</label>
              <input
                className={inputCls}
                value={st.c_5_3_sponsor_study_number ?? ''}
                placeholder="동적 과제번호 (예: ID-ATO-OS02)"
                onChange={(e) =>
                  updateE2B({ study: { ...st, c_5_3_sponsor_study_number: e.target.value || null } })
                }
              />
            </div>
            <div>
              <label className={labelCls}>기관명/No. (Institution Name/No.)</label>
              <input
                className={inputCls}
                value={st.institution_name_no ?? ''}
                placeholder="예: 00대학교 00병원/#016"
                onChange={(e) =>
                  updateE2B({ study: { ...st, institution_name_no: e.target.value || null } })
                }
              />
            </div>
            <div>
              <label className={labelCls}>연구책임자 (Principal Investigator)</label>
              <input
                className={inputCls}
                value={st.principal_investigator ?? ''}
                placeholder="예: 최종일"
                onChange={(e) =>
                  updateE2B({ study: { ...st, principal_investigator: e.target.value || null } })
                }
              />
            </div>
            <div className="flex items-end pb-1">
              <label className="inline-flex items-center gap-2 text-xs text-slate-700">
                <input
                  type="checkbox"
                  checked={Boolean(st.deidentify_pi_in_mrr)}
                  onChange={(e) =>
                    updateE2B({ study: { ...st, deidentify_pi_in_mrr: e.target.checked } })
                  }
                  className="h-4 w-4 rounded border-slate-300 text-blue-600"
                />
                <span>MRR 출력 시 연구책임자 이름 비식별화(이니셜)</span>
              </label>
            </div>
            <div>
              <label className={labelCls}>대상자 번호 (Subject No.)</label>
              <input
                className={inputCls}
                value={st.subject_id ?? ''}
                placeholder="스크리닝번호"
                onChange={(e) =>
                  updateE2B({ study: { ...st, subject_id: e.target.value || null } })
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
                <option value="3">3 - Other / Observational study (관찰연구·PMS)</option>
              </select>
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
          <div className="space-y-3">
            {pt.d_7_1_r_medical_history.map((mh, idx) => (
              <div
                key={mh.id || idx}
                className="space-y-2 rounded-lg border border-slate-200 bg-slate-50/50 p-3"
              >
                <div className="grid gap-2 sm:grid-cols-12">
                  <div className="sm:col-span-3">
                    <input
                      className={inputCls}
                      value={mh.condition_verbatim ?? mh.condition_ko ?? mh.condition_en ?? ''}
                      placeholder="병력명 / 질환명"
                      onChange={(e) =>
                        updateHistory(idx, {
                          condition_verbatim: e.target.value || null,
                          condition_ko: e.target.value || null,
                        })
                      }
                    />
                  </div>
                  <div className="sm:col-span-2">
                    <select
                      className={inputCls}
                      value={mh.continuing === null ? '' : mh.continuing ? 'true' : 'false'}
                      onChange={(e) =>
                        updateHistory(idx, {
                          continuing: e.target.value === '' ? null : e.target.value === 'true',
                        })
                      }
                    >
                      <option value="">진행여부 미기재</option>
                      <option value="true">현병력 (진행중)</option>
                      <option value="false">과거병력 (종료)</option>
                    </select>
                  </div>
                  <div className="sm:col-span-2">
                    <input
                      className={inputCls}
                      value={mh.start_date_raw ?? mh.start_date ?? ''}
                      placeholder="시작일 (YYYY-MM-DD)"
                      onChange={(e) =>
                        updateHistory(idx, {
                          start_date_raw: e.target.value || null,
                          start_date: e.target.value.replace(/\D/g, '') || null,
                        })
                      }
                    />
                  </div>
                  <div className="sm:col-span-2">
                    <input
                      className={inputCls}
                      value={mh.end_date_raw ?? mh.end_date ?? ''}
                      placeholder="종료일 (미기재)"
                      onChange={(e) =>
                        updateHistory(idx, {
                          end_date_raw: e.target.value || null,
                          end_date: e.target.value.replace(/\D/g, '') || null,
                        })
                      }
                    />
                  </div>
                  <div className="sm:col-span-2">
                    <input
                      className={inputCls}
                      value={mh.comment ?? ''}
                      placeholder="비고"
                      onChange={(e) => updateHistory(idx, { comment: e.target.value || null })}
                    />
                  </div>
                  <div className="sm:col-span-1 flex items-center justify-end gap-1">
                    <button
                      type="button"
                      onClick={() =>
                        updateE2B({
                          patient: {
                            ...pt,
                            d_7_1_r_medical_history: pt.d_7_1_r_medical_history.filter(
                              (_, i) => i !== idx,
                            ),
                          },
                        })
                      }
                      className="rounded p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600 cursor-pointer"
                      title="병력 삭제"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                </div>

                {/* MedDRA coding bar for Medical History (D.7.1.r.1a/b) */}
                <div className="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-slate-200/70">
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setMeddraMhIdx(idx)}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-50 px-3 py-1.5 text-[14px] font-bold text-indigo-800 ring-1 ring-indigo-200 hover:bg-indigo-100 cursor-pointer"
                    >
                      <Search className="h-3.5 w-3.5" />
                      MedDRA 검색 (D.7.1.r)
                    </button>
                    {mh.meddra_llt_code ? (
                      <span className="inline-flex flex-wrap items-center gap-1.5 rounded-lg bg-emerald-50 px-3 py-1 text-[14px] font-semibold text-emerald-900 ring-1 ring-emerald-200">
                        <span className="font-mono font-bold text-emerald-800">
                          {mh.meddra_llt_code}
                        </span>
                        <span>|</span>
                        <span>
                          {mh.meddra_llt_name || mh.meddra_llt_name_ko || 'LLT'}
                          {mh.meddra_llt_name_ko && mh.meddra_llt_name
                            ? ` (${mh.meddra_llt_name_ko})`
                            : ''}
                        </span>
                        {mh.meddra_pt_name && (
                          <>
                            <span className="text-emerald-600">→</span>
                            <span className="font-bold">
                              PT: {mh.meddra_pt_name}
                              {mh.meddra_pt_name_ko ? ` (${mh.meddra_pt_name_ko})` : ''}
                            </span>
                          </>
                        )}
                        {mh.meddra_version && (
                          <span className="rounded bg-white/80 px-1.5 py-0.5 text-[12.5px] font-mono text-slate-600">
                            v{mh.meddra_version}
                          </span>
                        )}
                      </span>
                    ) : (
                      <span className="text-[13.5px] text-slate-500">
                        MedDRA 미코딩 (선택 사항 · 검색 버튼으로 LLT/PT 매핑)
                      </span>
                    )}
                  </div>
                  {mh.meddra_llt_code && (
                    <button
                      type="button"
                      onClick={() =>
                        updateHistory(idx, {
                          meddra_version: null,
                          meddra_llt_code: null,
                          meddra_llt_name: null,
                          meddra_llt_name_ko: null,
                          meddra_pt_code: null,
                          meddra_pt_name: null,
                          meddra_pt_name_ko: null,
                          meddra_soc_name: null,
                        })
                      }
                      className="text-[13px] font-semibold text-slate-500 hover:text-rose-600 cursor-pointer"
                    >
                      코딩 해제
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>

      <MedDRABrowserModal
        open={meddraMhIdx !== null}
        targetLabel={
          meddraMhIdx !== null ? `환자 병력 #${meddraMhIdx + 1} (D.7.1.r)` : '환자 병력 (D.7.1.r)'
        }
        initialQuery={
          meddraMhIdx !== null
            ? pt.d_7_1_r_medical_history[meddraMhIdx]?.condition_en ||
              pt.d_7_1_r_medical_history[meddraMhIdx]?.condition_ko ||
              pt.d_7_1_r_medical_history[meddraMhIdx]?.condition_verbatim ||
              ''
            : ''
        }
        onSelect={(item: MedDRASearchItem) => {
          if (meddraMhIdx === null) return;
          updateHistory(meddraMhIdx, {
            meddra_version: item.version,
            meddra_llt_code: item.llt_code,
            meddra_llt_name: item.llt_name_en,
            meddra_llt_name_ko: item.llt_name_ko,
            meddra_pt_code: item.pt_code,
            meddra_pt_name: item.pt_name_en,
            meddra_pt_name_ko: item.pt_name_ko,
            meddra_soc_name: item.primary_soc_name_en,
          });
          setMeddraMhIdx(null);
        }}
        onClose={() => setMeddraMhIdx(null)}
      />
    </div>
  );
};
