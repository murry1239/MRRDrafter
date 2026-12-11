import React, { useState } from 'react';
import {
  Search,
  ExternalLink,
  ShieldCheck,
  Loader2,
  BookOpen,
  Quote,
  AlertTriangle,
} from 'lucide-react';
import type { CaseRecord } from '../../types/case';

interface PubMedAssessmentTabProps {
  caseRecord: CaseRecord;
  searching: boolean;
  onChange: (updated: CaseRecord) => void;
  onRunPubmedSearch: (customQuery?: string) => Promise<void>;
}

const inputCls =
  'w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500';
const labelCls = 'block text-[11px] font-semibold text-slate-600 mb-1';

const WHO_UMC_OPTIONS = [
  'Certain',
  'Probable / Likely',
  'Possible',
  'Unlikely',
  'Conditional / Unclassified',
  'Unassessable / Unclassifiable',
];

export const PubMedAssessmentTab: React.FC<PubMedAssessmentTabProps> = ({
  caseRecord,
  searching,
  onChange,
  onRunPubmedSearch,
}) => {
  const ma = caseRecord.medical_assessment;
  const [customQuery, setCustomQuery] = useState(ma.pubmed.queries_used[0] || '');
  const [expandedAbstracts, setExpandedAbstracts] = useState<Record<string, boolean>>({});

  const updateMA = (patch: Partial<CaseRecord['medical_assessment']>) => {
    onChange({
      ...caseRecord,
      medical_assessment: { ...ma, ...patch },
    });
  };

  const toggleArticleSelected = (pmid: string) => {
    const nextArticles = ma.pubmed.articles.map((art) =>
      art.pmid === pmid ? { ...art, selected_for_mrr: !art.selected_for_mrr } : art,
    );
    updateMA({ pubmed: { ...ma.pubmed, articles: nextArticles } });
  };

  const selectedCount = ma.pubmed.articles.filter((a) => a.selected_for_mrr).length;

  return (
    <div className="space-y-6">
      {/* 3-Element Medical Assessment */}
      <div className="grid gap-4 lg:grid-cols-3">
        {/* 1. Seriousness */}
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-bold text-slate-900">1. 중대성 (Seriousness)</h3>
            <span
              className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                ma.seriousness.is_serious
                  ? 'bg-rose-100 text-rose-800'
                  : 'bg-slate-100 text-slate-600'
              }`}
            >
              {ma.seriousness.is_serious ? 'Serious (중대함)' : 'Non-serious / 미확정'}
            </span>
          </div>
          <div>
            <label className={labelCls}>중대성 판단</label>
            <select
              className={inputCls}
              value={ma.seriousness.is_serious === null ? '' : ma.seriousness.is_serious ? 'true' : 'false'}
              onChange={(e) =>
                updateMA({
                  seriousness: {
                    ...ma.seriousness,
                    is_serious: e.target.value === '' ? null : e.target.value === 'true',
                  },
                })
              }
            >
              <option value="">미확정</option>
              <option value="true">Serious (중대한 이상사례)</option>
              <option value="false">Non-serious (비중대 이상사례)</option>
            </select>
          </div>
          <div>
            <label className={labelCls}>중대성 판단 근거 (Rationale)</label>
            <textarea
              rows={4}
              className={inputCls}
              value={ma.seriousness.rationale}
              onChange={(e) =>
                updateMA({ seriousness: { ...ma.seriousness, rationale: e.target.value } })
              }
            />
          </div>
          <div className="text-[11px] text-slate-500">
            참조 PMID: {ma.seriousness.supporting_pmids.join(', ') || '없음'}
          </div>
        </div>

        {/* 2. Relatedness / Causality (WHO-UMC primary + Clinical Trial Binary) */}
        <div className="rounded-xl border border-blue-200 bg-white p-5 shadow-xs space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-bold text-slate-900">2. 인과관계 (Relatedness)</h3>
            <span className="rounded-full bg-blue-50 px-2 py-0.5 text-[10px] font-semibold text-blue-700">
              WHO-UMC + Binary 병기
            </span>
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            <div>
              <label className={labelCls}>WHO-UMC 6단계 (시판후 기본)</label>
              <select
                className={inputCls}
                value={ma.relatedness.who_umc_category ?? ''}
                onChange={(e) =>
                  updateMA({
                    relatedness: { ...ma.relatedness, who_umc_category: e.target.value || null },
                  })
                }
              >
                <option value="">미확정</option>
                {WHO_UMC_OPTIONS.map((opt) => (
                  <option key={opt} value={opt}>
                    {opt}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className={labelCls}>임상시험 이분법 (선택 병기)</label>
              <select
                className={inputCls}
                value={ma.relatedness.binary_category ?? ''}
                onChange={(e) =>
                  updateMA({
                    relatedness: {
                      ...ma.relatedness,
                      binary_category: (e.target.value || null) as typeof ma.relatedness.binary_category,
                    },
                  })
                }
              >
                <option value="">미선택</option>
                <option value="Related">Related (관련성 있음)</option>
                <option value="Not Related">Not Related (관련성 없음)</option>
                <option value="Not Assessed">Not Assessed (평가 불가)</option>
              </select>
            </div>
          </div>
          <div>
            <label className={labelCls}>인과관계 판단 근거 (Rationale)</label>
            <textarea
              rows={4}
              className={inputCls}
              value={ma.relatedness.rationale}
              onChange={(e) =>
                updateMA({ relatedness: { ...ma.relatedness, rationale: e.target.value } })
              }
            />
          </div>
          <div className="text-[11px] text-slate-500">
            참조 PMID: {ma.relatedness.supporting_pmids.join(', ') || '없음'}
          </div>
        </div>

        {/* 3. Expectedness + PV08B-V03 Reference */}
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-bold text-slate-900">3. 예측성 (Expectedness)</h3>
            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-700">
              {ma.expectedness.category || '미확정'}
            </span>
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            <div>
              <label className={labelCls}>예측성 분류</label>
              <select
                className={inputCls}
                value={ma.expectedness.category ?? ''}
                onChange={(e) =>
                  updateMA({
                    expectedness: {
                      ...ma.expectedness,
                      category: (e.target.value || null) as typeof ma.expectedness.category,
                    },
                  })
                }
              >
                <option value="">미확정</option>
                <option value="Expected">Expected (예측 가능)</option>
                <option value="Unexpected">Unexpected (예측 불가능)</option>
                <option value="Undetermined">Undetermined (확인 필요)</option>
              </select>
            </div>
            <div>
              <label className={labelCls}>Reference 유형</label>
              <select
                className={inputCls}
                value={ma.expectedness.reference_type || 'Product Information'}
                onChange={(e) =>
                  updateMA({
                    expectedness: {
                      ...ma.expectedness,
                      reference_type: e.target.value as 'IB' | 'Product Information' | 'Other',
                    },
                  })
                }
              >
                <option value="Product Information">Product Information (허가사항)</option>
                <option value="IB">Investigator&apos;s Brochure (IB)</option>
                <option value="Other">Other (기타)</option>
              </select>
            </div>
          </div>
          {ma.expectedness.reference_type === 'Product Information' && (
            <div>
              <label className={labelCls}>허가사항 최종업데이트 날짜</label>
              <input
                className={inputCls}
                value={ma.expectedness.product_info_update_date ?? ''}
                placeholder="예: 2026-01-15"
                onChange={(e) =>
                  updateMA({
                    expectedness: {
                      ...ma.expectedness,
                      product_info_update_date: e.target.value || null,
                    },
                  })
                }
              />
            </div>
          )}
          <div>
            <label className={labelCls}>예측성 판단 근거 (Rationale)</label>
            <textarea
              rows={3}
              className={inputCls}
              value={ma.expectedness.rationale}
              onChange={(e) =>
                updateMA({ expectedness: { ...ma.expectedness, rationale: e.target.value } })
              }
            />
          </div>
        </div>
      </div>

      {/* PV08B-V03 Reporting Timeline & Section B. Medical Review */}
      <div className="grid gap-4 lg:grid-cols-2">
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-3">
          <h3 className="text-sm font-bold text-slate-900">
            보고 기한 (PV08B-V03 Reporting Timeline)
          </h3>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className={labelCls}>규제기관 보고 대상</label>
              <select
                className={inputCls}
                value={ma.reporting_timeline.regulatory_applicable ? 'yes' : 'no'}
                onChange={(e) =>
                  updateMA({
                    reporting_timeline: {
                      ...ma.reporting_timeline,
                      regulatory_applicable: e.target.value === 'yes',
                    },
                  })
                }
              >
                <option value="yes">Regulatory agency (MFDS 등)</option>
                <option value="no">Not Applicable</option>
              </select>
            </div>
            <div>
              <label className={labelCls}>규제기관명</label>
              <input
                className={inputCls}
                value={ma.reporting_timeline.regulatory_agency}
                onChange={(e) =>
                  updateMA({
                    reporting_timeline: {
                      ...ma.reporting_timeline,
                      regulatory_agency: e.target.value,
                    },
                  })
                }
              />
            </div>
            <div>
              <label className={labelCls}>보고 기한 유형</label>
              <select
                className={inputCls}
                value={ma.reporting_timeline.timeline_type}
                onChange={(e) =>
                  updateMA({
                    reporting_timeline: {
                      ...ma.reporting_timeline,
                      timeline_type: e.target.value as '15_days' | 'quarterly' | 'none',
                    },
                  })
                }
              >
                <option value="15_days">15 days (15일 신속보고)</option>
                <option value="quarterly">Quarterly (분기 보고)</option>
                <option value="none">해당 없음</option>
              </select>
            </div>
            <div>
              <label className={labelCls}>Target Date (15일 기한 자동계산)</label>
              <input
                className={inputCls}
                value={ma.reporting_timeline.target_date_15d ?? ''}
                placeholder="YYYY/MM/DD"
                onChange={(e) =>
                  updateMA({
                    reporting_timeline: {
                      ...ma.reporting_timeline,
                      target_date_15d: e.target.value || null,
                    },
                  })
                }
              />
            </div>
          </div>
        </section>

        <section className="rounded-xl border border-indigo-200 bg-indigo-50/20 p-5 shadow-xs space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-bold text-indigo-950">
              Section B. Medical Review (의학 검토자 최종 의견)
            </h3>
            <span className="rounded-full bg-indigo-100 px-2 py-0.5 text-[10px] font-semibold text-indigo-800">
              Section A와 독립 수정 가능
            </span>
          </div>
          <div className="grid gap-2.5 sm:grid-cols-3">
            <div>
              <label className={labelCls}>B. WHO-UMC 인과관계</label>
              <select
                className={inputCls}
                value={ma.section_b_review.who_umc_category ?? ''}
                onChange={(e) => {
                  const val = e.target.value || null;
                  updateMA({
                    section_b_review: {
                      ...ma.section_b_review,
                      who_umc_category: val,
                      binary_category: val ? (val === 'Unlikely' ? 'Not Related' : 'Related') : null,
                    },
                  });
                }}
              >
                <option value="">미확정</option>
                {WHO_UMC_OPTIONS.map((opt) => (
                  <option key={opt} value={opt}>
                    {opt}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className={labelCls}>B. Expected?</label>
              <select
                className={inputCls}
                value={ma.section_b_review.expectedness ?? ''}
                onChange={(e) =>
                  updateMA({
                    section_b_review: {
                      ...ma.section_b_review,
                      expectedness: (e.target.value || null) as 'Expected' | 'Unexpected' | null,
                    },
                  })
                }
              >
                <option value="">미확정</option>
                <option value="Expected">Expected</option>
                <option value="Unexpected">Unexpected</option>
              </select>
            </div>
            <div>
              <label className={labelCls}>Follow-up required?</label>
              <select
                className={inputCls}
                value={ma.section_b_review.followup_required ? 'yes' : 'no'}
                onChange={(e) =>
                  updateMA({
                    section_b_review: {
                      ...ma.section_b_review,
                      followup_required: e.target.value === 'yes',
                    },
                  })
                }
              >
                <option value="no">No</option>
                <option value="yes">Yes (specify)</option>
              </select>
            </div>
          </div>
          {ma.section_b_review.followup_required && (
            <div>
              <label className={labelCls}>Follow-up 필요 사항 (specify)</label>
              <input
                className={inputCls}
                value={ma.section_b_review.followup_specify ?? ''}
                placeholder="추가 추적 확인 필요 사항 입력"
                onChange={(e) =>
                  updateMA({
                    section_b_review: {
                      ...ma.section_b_review,
                      followup_specify: e.target.value || null,
                    },
                  })
                }
              />
            </div>
          )}
          <div>
            <label className={labelCls}>Section B Comments</label>
            <textarea
              rows={2}
              className={inputCls}
              value={ma.section_b_review.comments}
              placeholder="의학 검토자 최종 코멘트"
              onChange={(e) =>
                updateMA({
                  section_b_review: { ...ma.section_b_review, comments: e.target.value },
                })
              }
            />
          </div>
        </section>
      </div>

      {/* PubMed Search & Evidence List */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <BookOpen className="h-4 w-4 text-blue-600" />
              PubMed 근거 문헌 스크리닝 (NCBI E-utilities 실조회)
            </h3>
            <p className="text-xs text-slate-500">
              실제 PubMed API에서 반환된 PMID와 초록 원문에 일치하는 문장만 하이라이트로 표시됩니다.
              (채택됨: {selectedCount} / 전체 {ma.pubmed.articles.length}편)
            </p>
          </div>
          <button
            type="button"
            disabled={searching}
            onClick={() => void onRunPubmedSearch('')}
            className="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50 px-3 py-1.5 text-xs font-semibold text-blue-700 hover:bg-blue-100 disabled:opacity-50"
          >
            {searching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Search className="h-3.5 w-3.5" />}
            약물·이상사례 자동 쿼리로 재검색
          </button>
        </div>

        {/* Custom Query Bar */}
        <div className="flex gap-2">
          <input
            className={inputCls}
            value={customQuery}
            onChange={(e) => setCustomQuery(e.target.value)}
            placeholder='직접 PubMed 검색식 입력 (예: ("Pembrolizumab"[Title/Abstract]) AND ("hepatitis"[Title/Abstract]))'
          />
          <button
            type="button"
            disabled={searching}
            onClick={() => void onRunPubmedSearch(customQuery)}
            className="shrink-0 inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
          >
            {searching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Search className="h-3.5 w-3.5" />}
            PubMed 검색
          </button>
        </div>

        {ma.pubmed.source_status === 'api_error' && (
          <div className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
            <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
            <span>{ma.pubmed.error_message || 'PubMed API 조회 중 오류가 발생했습니다.'}</span>
          </div>
        )}

        {ma.pubmed.articles.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-300 p-6 text-center text-xs text-slate-500">
            조회된 PubMed 문헌이 없습니다. 검색어를 조정하여 다시 검색해 주세요.
          </div>
        ) : (
          <div className="space-y-3">
            {ma.pubmed.articles.map((art) => (
              <div
                key={art.pmid}
                className={`rounded-xl border p-4 transition ${
                  art.selected_for_mrr
                    ? 'border-blue-300 bg-blue-50/20'
                    : 'border-slate-200 bg-slate-50/40 opacity-80'
                }`}
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="flex-1 min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <a
                        href={art.pubmed_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 rounded bg-slate-900 px-2 py-0.5 text-[11px] font-bold text-white hover:bg-blue-700"
                      >
                        PMID: {art.pmid}
                        <ExternalLink className="h-3 w-3" />
                      </a>
                      <span className="text-xs font-medium text-slate-600">
                        {art.journal} ({art.pub_year || 'N/A'})
                      </span>
                      {art.relevance_aspects.map((asp) => (
                        <span
                          key={asp}
                          className="rounded-full bg-indigo-100 px-2 py-0.5 text-[10px] font-semibold text-indigo-800 uppercase"
                        >
                          {asp}
                        </span>
                      ))}
                    </div>
                    <h4 className="mt-1.5 text-sm font-semibold text-slate-900">{art.title}</h4>
                    {art.authors.length > 0 && (
                      <p className="mt-0.5 text-[11px] text-slate-500">{art.authors.join(', ')}</p>
                    )}
                  </div>

                  <label className="inline-flex shrink-0 cursor-pointer items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50">
                    <input
                      type="checkbox"
                      checked={art.selected_for_mrr}
                      onChange={() => toggleArticleSelected(art.pmid)}
                      className="h-4 w-4 rounded border-slate-300 text-blue-600"
                    />
                    <span>MRR 참고문헌 포함</span>
                  </label>
                </div>

                {/* Verified Highlighted Excerpts */}
                {art.highlighted_sentences.length > 0 && (
                  <div className="mt-3 space-y-1.5">
                    {art.highlighted_sentences.map((hs, hIdx) => (
                      <div
                        key={hIdx}
                        className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs text-slate-800"
                      >
                        <Quote className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
                        <div className="flex-1">
                          <span className="italic">"{hs.text}"</span>
                          <div className="mt-1 flex items-center gap-2 text-[10px] text-slate-500">
                            <span className="uppercase font-semibold text-amber-800">{hs.aspect}</span>
                            {hs.verified_in_abstract && (
                              <span className="inline-flex items-center gap-0.5 text-emerald-700 font-semibold">
                                <ShieldCheck className="h-3 w-3" /> PubMed 초록 원문 일치 검증됨
                              </span>
                            )}
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                {/* Expandable Full Abstract */}
                {art.abstract && (
                  <div className="mt-2.5">
                    <button
                      type="button"
                      onClick={() =>
                        setExpandedAbstracts((prev) => ({ ...prev, [art.pmid]: !prev[art.pmid] }))
                      }
                      className="text-[11px] font-semibold text-blue-700 hover:underline"
                    >
                      {expandedAbstracts[art.pmid] ? '초록 전문 접기' : '초록 전문 보기'}
                    </button>
                    {expandedAbstracts[art.pmid] && (
                      <p className="mt-1.5 rounded-lg bg-white p-3 text-xs leading-relaxed text-slate-700 border border-slate-200">
                        {art.abstract}
                      </p>
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
};
