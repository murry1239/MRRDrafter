import React, { useState } from 'react';
import { Plus, Trash2, CheckCircle2, AlertCircle, Sparkles, Search } from 'lucide-react';
import type { CaseRecord, MedDRACandidate, MedDRASearchItem, ReactionItem, TestResultItem } from '../../types/case';
import { MedDRABrowserModal } from '../MedDRABrowserModal';

interface EventsLabsTabProps {
  caseRecord: CaseRecord;
  onChange: (updated: CaseRecord) => void;
}

const inputCls =
  'w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-[16px] leading-snug text-slate-900 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500';
const labelCls = 'block text-[14.5px] font-semibold text-slate-700 mb-1.5';

export const EventsLabsTab: React.FC<EventsLabsTabProps> = ({ caseRecord, onChange }) => {
  const [meddraTarget, setMeddraTarget] = useState<{ kind: 'ae' | 'lab'; index: number } | null>(null);
  const { reactions, tests_and_procedures: labs } = caseRecord.e2b;

  const setReactions = (next: ReactionItem[]) => {
    onChange({ ...caseRecord, e2b: { ...caseRecord.e2b, reactions: next } });
  };

  const updateReaction = (idx: number, patch: Partial<ReactionItem>) => {
    const next = [...reactions];
    next[idx] = { ...next[idx], ...patch };
    setReactions(next);
  };

  const applyCandidate = (idx: number, cand: MedDRACandidate) => {
    const rx = reactions[idx];
    updateReaction(idx, {
      meddra: {
        ...rx.meddra,
        selected_llt_name: cand.llt_name,
        selected_llt_code: cand.llt_code,
        selected_pt_name: cand.pt_name,
        selected_pt_code: cand.pt_code,
        soc_name: cand.soc_name,
        coding_source: 'reviewer_manual',
        verified_by_reviewer: true,
      },
    });
  };

  const addReaction = () => {
    setReactions([
      ...reactions,
      {
        id: `ae-${reactions.length + 1}`,
        e_i_1_1a_verbatim_term: null,
        term_ko: null,
        term_en: null,
        e_i_1_1b_language: 'ko',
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
          hospitalization: false,
          disability: false,
          congenital_anomaly: false,
          other_medically_important: false,
        },
        e_i_4_start_date: null,
        e_i_5_end_date: null,
        e_i_7_outcome: null,
        e_i_8_medical_confirmation: null,
        severity_grade: null,
        investigator_causality_who_umc: null,
        investigator_causality_binary: null,
        clinical_course_timeline: [],
        investigator_opinion: null,
      },
    ]);
  };

  const setLabs = (next: TestResultItem[]) => {
    onChange({ ...caseRecord, e2b: { ...caseRecord.e2b, tests_and_procedures: next } });
  };

  const updateLab = (idx: number, patch: Partial<TestResultItem>) => {
    const next = [...labs];
    next[idx] = { ...next[idx], ...patch };
    setLabs(next);
  };

  const addLab = () => {
    setLabs([
      ...labs,
      {
        id: `lab-${labs.length + 1}`,
        f_r_1_test_date: null,
        f_r_2_1_test_name: null,
        f_r_3_2_result_value: null,
        f_r_3_3_result_unit: null,
        f_r_3_4_unstructured_result: null,
        f_r_4_normal_low: null,
        f_r_5_normal_high: null,
        f_r_6_comments: null,
      },
    ]);
  };

  const seriousnessItems: { key: keyof ReactionItem['e_i_3_2_seriousness']; label: string }[] = [
    { key: 'death', label: '사망 (Death)' },
    { key: 'life_threatening', label: '생명 위협 (Life-Threatening)' },
    { key: 'hospitalization', label: '입원/입원기간 연장 (Hospitalization)' },
    { key: 'disability', label: '영구적 장애 (Disability)' },
    { key: 'congenital_anomaly', label: '선천적 기형 (Congenital Anomaly)' },
    { key: 'other_medically_important', label: '의학적으로 중요한 사건 (Other)' },
  ];

  return (
    <div className="space-y-6">
      {/* Reactions */}
      <div className="space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <h3 className="text-sm font-bold text-slate-900">
              이상사례 및 MedDRA 코딩 (Reactions / Adverse Events — E.i)
            </h3>
            <p className="text-xs text-slate-500">
              로컬 MedDRA 사전이 미연동된 v0.1에서는 LLM 추천 후보를 참고하여 검토자가 직접 LLT/PT를 선택·확정합니다.
            </p>
          </div>
          <button
            type="button"
            onClick={addReaction}
            className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-700"
          >
            <Plus className="h-3.5 w-3.5" /> 이상사례 추가
          </button>
        </div>

        {reactions.map((rx, idx) => (
          <div key={rx.id || idx} className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <span className="text-sm font-bold text-slate-900">이상사례 #{idx + 1}</span>
                {rx.meddra.verified_by_reviewer ? (
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[14px] font-semibold text-emerald-800">
                    <CheckCircle2 className="h-3 w-3" /> MedDRA 검토자 확인 완료
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 text-[14px] font-semibold text-amber-800">
                    <AlertCircle className="h-3 w-3" /> MedDRA 검토자 확인 필요
                  </span>
                )}
              </div>
              <button
                type="button"
                onClick={() => setReactions(reactions.filter((_, i) => i !== idx))}
                className="rounded-lg p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
              >
                <Trash2 className="h-4 w-4" />
              </button>
            </div>

            <div className="grid gap-3 sm:grid-cols-4">
              <div className="sm:col-span-2">
                <label className={labelCls}>원문 이상사례명 (Verbatim Term, E.i.1.1a)</label>
                <input
                  className={inputCls}
                  value={rx.e_i_1_1a_verbatim_term ?? ''}
                  placeholder="보고된 원문 이상사례"
                  onChange={(e) =>
                    updateReaction(idx, { e_i_1_1a_verbatim_term: e.target.value || null })
                  }
                />
              </div>
              <div>
                <label className={labelCls}>발현일 (Onset Date, E.i.4)</label>
                <input
                  className={inputCls}
                  value={rx.e_i_4_start_date ?? ''}
                  placeholder="미기재 (YYYYMMDD)"
                  onChange={(e) => updateReaction(idx, { e_i_4_start_date: e.target.value || null })}
                />
              </div>
              <div>
                <label className={labelCls}>종료일 (End Date, E.i.5)</label>
                <input
                  className={inputCls}
                  value={rx.e_i_5_end_date ?? ''}
                  placeholder="진행중 / 미기재"
                  onChange={(e) => updateReaction(idx, { e_i_5_end_date: e.target.value || null })}
                />
              </div>

              <div>
                <label className={labelCls}>결과 (Outcome, E.i.7)</label>
                <select
                  className={inputCls}
                  value={rx.e_i_7_outcome ?? ''}
                  onChange={(e) =>
                    updateReaction(idx, {
                      e_i_7_outcome: (e.target.value || null) as ReactionItem['e_i_7_outcome'],
                    })
                  }
                >
                  <option value="">미기재</option>
                  <option value="1">1 - Recovered / Resolved (회복됨)</option>
                  <option value="2">2 - Recovering / Resolving (회복 중)</option>
                  <option value="3">3 - Not recovered (회복 안됨)</option>
                  <option value="4">4 - Recovered with sequelae (후유증)</option>
                  <option value="5">5 - Fatal (사망)</option>
                  <option value="0">0 - Unknown (알 수 없음)</option>
                </select>
              </div>
              <div>
                <label className={labelCls}>중증도 (Severity / CTCAE Grade)</label>
                <input
                  className={inputCls}
                  value={rx.severity_grade ?? ''}
                  placeholder="예: CTCAE Grade 3"
                  onChange={(e) => updateReaction(idx, { severity_grade: e.target.value || null })}
                />
              </div>
            </div>

            {/* Seriousness Criteria checkboxes */}
            <div>
              <label className={labelCls}>중대성 기준 (Seriousness Criteria — E.i.3.2)</label>
              <div className="flex flex-wrap gap-3 rounded-lg border border-slate-200 bg-slate-50/70 p-2.5">
                {seriousnessItems.map((item) => (
                  <label key={item.key} className="inline-flex items-center gap-1.5 text-xs text-slate-700">
                    <input
                      type="checkbox"
                      checked={Boolean(rx.e_i_3_2_seriousness[item.key])}
                      onChange={(e) =>
                        updateReaction(idx, {
                          e_i_3_2_seriousness: {
                            ...rx.e_i_3_2_seriousness,
                            [item.key]: e.target.checked,
                          },
                        })
                      }
                      className="h-3.5 w-3.5 rounded border-slate-300 text-blue-600"
                    />
                    <span>{item.label}</span>
                  </label>
                ))}
              </div>
            </div>

            {/* Reviewer-led MedDRA Block (E.i.2.1a/b) */}
            <div className="rounded-xl border border-indigo-200 bg-indigo-50/30 p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2.5">
                  <span className="text-[15px] font-bold text-indigo-950">
                    MedDRA 코딩 (E.i.2.1a/b · 오프라인 로컬 DB 검색)
                  </span>
                  <button
                    type="button"
                    onClick={() => setMeddraTarget({ kind: 'ae', index: idx })}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-1.5 text-[14.5px] font-bold text-white shadow-2xs hover:bg-indigo-700 cursor-pointer"
                  >
                    <Search className="h-4 w-4" />
                    🔍 MedDRA 검색
                  </button>
                </div>
                <label className="inline-flex items-center gap-1.5 text-[14.5px] font-semibold text-indigo-900 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={rx.meddra.verified_by_reviewer}
                    onChange={(e) =>
                      updateReaction(idx, {
                        meddra: {
                          ...rx.meddra,
                          coding_source: rx.meddra.coding_source === 'local_dictionary' ? 'local_dictionary' : 'reviewer_manual',
                          verified_by_reviewer: e.target.checked,
                        },
                      })
                    }
                    className="h-4 w-4 rounded border-indigo-300 text-indigo-600"
                  />
                  <span>검토자 MedDRA 용어 확인 완료</span>
                </label>
              </div>

              {/* Mapping Result Badge */}
              {rx.meddra.selected_llt_code && (
                <div className="flex flex-wrap items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50/80 px-3.5 py-2 text-[14.5px] text-emerald-950">
                  <span className="rounded-md bg-emerald-700 px-2 py-0.5 font-mono text-[13.5px] font-bold text-white">
                    {rx.meddra.selected_llt_code}
                  </span>
                  <span className="font-bold">
                    {rx.meddra.selected_llt_name || rx.meddra.selected_llt_name_ko}
                    {rx.meddra.selected_llt_name_ko && rx.meddra.selected_llt_name
                      ? ` (${rx.meddra.selected_llt_name_ko})`
                      : ''}
                  </span>
                  <span className="text-emerald-700 font-bold">→</span>
                  <span>
                    PT: <strong>{rx.meddra.selected_pt_name || rx.meddra.selected_pt_name_ko}</strong>
                    {rx.meddra.selected_pt_name_ko && rx.meddra.selected_pt_name
                      ? ` (${rx.meddra.selected_pt_name_ko})`
                      : ''}
                    {rx.meddra.selected_pt_code ? ` [${rx.meddra.selected_pt_code}]` : ''}
                  </span>
                  {rx.meddra.soc_name && (
                    <span className="text-slate-600">
                      · SOC: {rx.meddra.soc_name}
                      {rx.meddra.soc_name_ko ? ` (${rx.meddra.soc_name_ko})` : ''}
                    </span>
                  )}
                  {rx.meddra.version && (
                    <span className="rounded-md bg-white px-2 py-0.5 text-[13px] font-bold text-emerald-800 ring-1 ring-emerald-200">
                      MedDRA v{rx.meddra.version}
                    </span>
                  )}
                </div>
              )}

              {rx.meddra.candidates.length > 0 && (
                <div>
                  <div className="mb-1.5 flex items-center gap-1 text-[14px] font-semibold text-indigo-700">
                    <Sparkles className="h-3.5 w-3.5" /> 참고용 추천 후보 (클릭 시 아래 입력란에 적용):
                  </div>
                  <div className="grid gap-2 sm:grid-cols-3">
                    {rx.meddra.candidates.map((cand, cIdx) => (
                      <button
                        key={cIdx}
                        type="button"
                        onClick={() => applyCandidate(idx, cand)}
                        className="rounded-lg border border-indigo-200 bg-white p-2.5 text-left transition hover:border-indigo-500 hover:bg-indigo-50/60"
                      >
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-bold text-slate-900">{cand.pt_name}</span>
                          <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[14px] font-medium text-slate-600 uppercase">
                            {cand.confidence}
                          </span>
                        </div>
                        <p className="mt-0.5 text-[14px] text-slate-600">
                          LLT: {cand.llt_name} · SOC: {cand.soc_name || '-'}
                        </p>
                        {cand.rationale && (
                          <p className="mt-1 text-[14px] text-slate-500 line-clamp-2">{cand.rationale}</p>
                        )}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              <div className="grid gap-2.5 sm:grid-cols-5">
                <div>
                  <label className={labelCls}>LLT Name</label>
                  <input
                    className={inputCls}
                    value={rx.meddra.selected_llt_name ?? ''}
                    placeholder="MedDRA 검색 또는 직접 입력"
                    onChange={(e) =>
                      updateReaction(idx, {
                        meddra: {
                          ...rx.meddra,
                          selected_llt_name: e.target.value || null,
                          coding_source: 'reviewer_manual',
                        },
                      })
                    }
                  />
                </div>
                <div>
                  <label className={labelCls}>LLT Code (8자리)</label>
                  <input
                    className={inputCls}
                    value={rx.meddra.selected_llt_code ?? ''}
                    placeholder="예: 10008479"
                    onChange={(e) =>
                      updateReaction(idx, {
                        meddra: {
                          ...rx.meddra,
                          selected_llt_code: e.target.value || null,
                          coding_source: 'reviewer_manual',
                        },
                      })
                    }
                  />
                </div>
                <div>
                  <label className={labelCls}>PT Name</label>
                  <input
                    className={inputCls}
                    value={rx.meddra.selected_pt_name ?? ''}
                    placeholder="MedDRA 검색 또는 직접 입력"
                    onChange={(e) =>
                      updateReaction(idx, {
                        meddra: {
                          ...rx.meddra,
                          selected_pt_name: e.target.value || null,
                          coding_source: 'reviewer_manual',
                        },
                      })
                    }
                  />
                </div>
                <div>
                  <label className={labelCls}>PT Code (8자리)</label>
                  <input
                    className={inputCls}
                    value={rx.meddra.selected_pt_code ?? ''}
                    placeholder="예: 10008479"
                    onChange={(e) =>
                      updateReaction(idx, {
                        meddra: {
                          ...rx.meddra,
                          selected_pt_code: e.target.value || null,
                          coding_source: 'reviewer_manual',
                        },
                      })
                    }
                  />
                </div>
                <div>
                  <label className={labelCls}>MedDRA Version</label>
                  <input
                    className={inputCls}
                    value={rx.meddra.version ?? ''}
                    placeholder="예: 29.1"
                    onChange={(e) =>
                      updateReaction(idx, {
                        meddra: { ...rx.meddra, version: e.target.value || null },
                      })
                    }
                  />
                </div>
              </div>
            </div>
          </div>
        ))}
      </div>

      {/* Lab & Diagnostic Tests (F.r) */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
        <div className="flex items-center justify-between mb-3">
          <h3 className="text-sm font-bold text-slate-900">
            관련 검사 결과 (Tests & Procedures — F.r · F.r.2.2 MedDRA 코딩 지원)
          </h3>
          <button
            type="button"
            onClick={addLab}
            className="inline-flex items-center gap-1 rounded-lg bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-200"
          >
            <Plus className="h-3.5 w-3.5" /> 검사 추가
          </button>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 text-[14px] text-slate-500">
                <th className="py-2 pr-2">검사일</th>
                <th className="py-2 pr-2">항목명 (Test Name) & MedDRA (F.r.2.2)</th>
                <th className="py-2 pr-2">수치 / 결과</th>
                <th className="py-2 pr-2">단위</th>
                <th className="py-2 pr-2">정상 하한</th>
                <th className="py-2 pr-2">정상 상한</th>
                <th className="py-2 pr-2">비고</th>
                <th className="py-2"></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {labs.map((lb, idx) => (
                <tr key={lb.id || idx} className="align-top">
                  <td className="py-2 pr-2 min-w-[145px]">
                    <input
                      className={inputCls}
                      value={lb.f_r_1_test_date ?? ''}
                      placeholder="YYYYMMDD"
                      onChange={(e) => updateLab(idx, { f_r_1_test_date: e.target.value || null })}
                    />
                  </td>
                  <td className="py-2 pr-2 min-w-[260px]">
                    <div className="flex gap-1.5">
                      <input
                        className={inputCls}
                        value={lb.f_r_2_1_test_name ?? ''}
                        onChange={(e) => updateLab(idx, { f_r_2_1_test_name: e.target.value || null })}
                      />
                      <button
                        type="button"
                        onClick={() => setMeddraTarget({ kind: 'lab', index: idx })}
                        title="검사항목 MedDRA 검색 (F.r.2.2)"
                        className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-indigo-300 bg-indigo-50 px-2.5 py-2 text-[13.5px] font-bold text-indigo-800 hover:bg-indigo-100 cursor-pointer"
                      >
                        <Search className="h-3.5 w-3.5" />
                        MedDRA
                      </button>
                    </div>
                    {lb.meddra_llt_code && (
                      <div className="mt-1 inline-flex flex-wrap items-center gap-1 rounded-md bg-indigo-50 px-2 py-0.5 text-[13px] font-semibold text-indigo-900 ring-1 ring-indigo-200">
                        <span className="font-mono font-bold text-indigo-700">{lb.meddra_llt_code}</span>
                        <span>|</span>
                        <span>
                          {lb.meddra_llt_name || lb.meddra_llt_name_ko} →{' '}
                          <strong>{lb.meddra_pt_name || lb.meddra_pt_name_ko}</strong>
                        </span>
                      </div>
                    )}
                  </td>
                  <td className="py-2 pr-2 min-w-[145px]">
                    <input
                      className={inputCls}
                      value={lb.f_r_3_2_result_value ?? lb.f_r_3_4_unstructured_result ?? ''}
                      onChange={(e) => {
                        const v = e.target.value || null;
                        if (v && !Number.isNaN(Number(v))) {
                          updateLab(idx, { f_r_3_2_result_value: v, f_r_3_4_unstructured_result: null });
                        } else {
                          updateLab(idx, { f_r_3_2_result_value: null, f_r_3_4_unstructured_result: v });
                        }
                      }}
                    />
                  </td>
                  <td className="py-2 pr-2 w-24">
                    <input
                      className={inputCls}
                      value={lb.f_r_3_3_result_unit ?? ''}
                      onChange={(e) => updateLab(idx, { f_r_3_3_result_unit: e.target.value || null })}
                    />
                  </td>
                  <td className="py-2 pr-2 w-24">
                    <input
                      className={inputCls}
                      value={lb.f_r_4_normal_low ?? ''}
                      onChange={(e) => updateLab(idx, { f_r_4_normal_low: e.target.value || null })}
                    />
                  </td>
                  <td className="py-2 pr-2 w-24">
                    <input
                      className={inputCls}
                      value={lb.f_r_5_normal_high ?? ''}
                      onChange={(e) => updateLab(idx, { f_r_5_normal_high: e.target.value || null })}
                    />
                  </td>
                  <td className="py-2 pr-2 min-w-[160px]">
                    <input
                      className={inputCls}
                      value={lb.f_r_6_comments ?? ''}
                      onChange={(e) => updateLab(idx, { f_r_6_comments: e.target.value || null })}
                    />
                  </td>
                  <td className="py-2">
                    <button
                      type="button"
                      onClick={() => setLabs(labs.filter((_, i) => i !== idx))}
                      className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <MedDRABrowserModal
        open={meddraTarget !== null}
        targetLabel={
          meddraTarget?.kind === 'ae'
            ? `이상사례 (E.i.2.1) — #${meddraTarget.index + 1}`
            : meddraTarget?.kind === 'lab'
              ? `검사항목 (F.r.2.2) — #${meddraTarget.index + 1}`
              : undefined
        }
        initialQuery={
          meddraTarget?.kind === 'ae'
            ? reactions[meddraTarget.index]?.term_en ||
              reactions[meddraTarget.index]?.e_i_1_1a_verbatim_term ||
              reactions[meddraTarget.index]?.term_ko ||
              reactions[meddraTarget.index]?.meddra.selected_pt_name ||
              ''
            : meddraTarget?.kind === 'lab'
              ? labs[meddraTarget.index]?.f_r_2_1_test_name || ''
              : ''
        }
        onSelect={(item: MedDRASearchItem) => {
          if (!meddraTarget) return;
          if (meddraTarget.kind === 'ae') {
            const rx = reactions[meddraTarget.index];
            if (!rx) return;
            updateReaction(meddraTarget.index, {
              term_en: rx.term_en || item.pt_name_en || item.llt_name_en,
              meddra: {
                ...rx.meddra,
                version: item.version,
                selected_llt_code: item.llt_code,
                selected_llt_name: item.llt_name_en,
                selected_llt_name_ko: item.llt_name_ko || null,
                selected_pt_code: item.pt_code,
                selected_pt_name: item.pt_name_en,
                selected_pt_name_ko: item.pt_name_ko || null,
                soc_code: item.primary_soc_code || null,
                soc_name: item.primary_soc_name_en || null,
                soc_name_ko: item.primary_soc_name_ko || null,
                coding_source: 'local_dictionary',
                verified_by_reviewer: true,
              },
            });
          } else {
            updateLab(meddraTarget.index, {
              meddra_version: item.version,
              meddra_llt_code: item.llt_code,
              meddra_llt_name: item.llt_name_en,
              meddra_llt_name_ko: item.llt_name_ko || null,
              meddra_pt_code: item.pt_code,
              meddra_pt_name: item.pt_name_en,
              meddra_pt_name_ko: item.pt_name_ko || null,
              meddra_soc_name: item.primary_soc_name_en || null,
            });
          }
        }}
        onClose={() => setMeddraTarget(null)}
      />
    </div>
  );
};
