import React, { useEffect, useRef, useState } from 'react';
import {
  CheckCircle2,
  FileCode2,
  FileSpreadsheet,
  FileText,
  Braces,
  ShieldCheck,
  Loader2,
  BookOpen,
} from 'lucide-react';
import { api } from '../api/client';
import { handleDownloadClick } from '../utils/download';
import type { CaseRecord, ExportValidationResult, MrrTemplateStatus, SystemStatus } from '../types/case';
import type { LiteratureSearchTerms } from '../utils/literatureTerms';
import { LiteratureSurveyPanel } from './LiteratureSurveyPanel';
import { ReferenceFilesPanel } from './ReferenceFilesPanel';

interface Props {
  caseRecord: CaseRecord;
  searchedLiteratureTerms?: LiteratureSearchTerms | null;
  validation: ExportValidationResult | null;
  systemStatus?: SystemStatus | null;
  dirty?: boolean;
  saving: boolean;
  onChange: (updated: CaseRecord) => void;
  onCaseSynced: (updated: CaseRecord) => void;
  onSaveCaseIfDirty?: () => Promise<CaseRecord | null>;
  onOpenAISettings?: () => void;
  onApprove: (reviewerName: string, reviewerNotes: string) => Promise<void>;
  onToast: (type: 'success' | 'error', text: string) => void;
}

const WHO_UMC_OPTIONS = [
  'Certain',
  'Probable / Likely',
  'Possible',
  'Unlikely',
  'Conditional / Unclassified',
  'Unassessable / Unclassifiable',
];

export const UserAssessmentSection: React.FC<Props> = ({
  caseRecord,
  searchedLiteratureTerms,
  validation,
  systemStatus,
  dirty = false,
  saving,
  onChange,
  onCaseSynced,
  onSaveCaseIfDirty,
  onOpenAISettings,
  onApprove,
  onToast,
}) => {
  const ma = caseRecord.medical_assessment;
  const rx0 = caseRecord.e2b.reactions[0];
  const selectedArticles = ma.pubmed.articles.filter((a) => a.selected_for_mrr);

  const [reviewerName, setReviewerName] = useState(
    caseRecord.review_metadata.reviewer_name || 'PV Medical Reviewer',
  );
  const [reviewerNotes, setReviewerNotes] = useState(
    caseRecord.review_metadata.reviewer_notes || '',
  );

  const [tplStatus, setTplStatus] = useState<MrrTemplateStatus | null>(null);
  const [tplBusy, setTplBusy] = useState(false);
  const tplInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let alive = true;
    api
      .getMrrTemplateStatus()
      .then((st) => {
        if (alive) setTplStatus(st);
      })
      .catch(() => {
        /* status bar is optional; export still works with the default template */
      });
    return () => {
      alive = false;
    };
  }, []);

  const handleTemplateFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    setTplBusy(true);
    try {
      const st = await api.uploadMrrTemplate(file);
      setTplStatus(st);
      onToast('success', `PV08B 양식이 등록되었습니다: ${st.filename ?? file.name}`);
    } catch (err) {
      onToast('error', `PV08B 양식 업로드 실패: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setTplBusy(false);
    }
  };

  const handleTemplateDelete = async () => {
    setTplBusy(true);
    try {
      const st = await api.deleteMrrTemplate();
      setTplStatus(st);
      onToast('success', '업로드한 PV08B 양식을 제거했습니다.');
    } catch (err) {
      onToast('error', `PV08B 양식 제거 실패: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setTplBusy(false);
    }
  };

  const updateAssessment = (patch: Partial<typeof ma>) => {
    onChange({
      ...caseRecord,
      medical_assessment: {
        ...ma,
        ...patch,
      },
    });
  };

  return (
    <div className="space-y-6">
      {/* Reference Summary from Steps 1~5 */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-slate-50 p-4.5 text-[15.5px] leading-relaxed space-y-2">
          <div className="text-[16.5px] font-bold text-slate-900">📋 케이스 핵심 요약 (Step 1~3 로컬 파싱)</div>
          <div className="text-slate-700">
            <strong>과제/대상자:</strong> {caseRecord.e2b.study.c_5_3_sponsor_study_number || '-'} /{' '}
            {caseRecord.e2b.study.subject_id || caseRecord.e2b.patient.d_1_patient_id || '-'}
          </div>
          <div className="text-slate-700">
            <strong>의심약물:</strong>{' '}
            {caseRecord.e2b.drugs
              .filter((d) => d.g_k_1_characterization === '1' || d.g_k_1_characterization === '3')
              .map((d) => d.g_k_2_2_medicinal_product_name)
              .filter(Boolean)
              .join(', ') || '-'}
          </div>
          <div className="text-slate-700">
            <strong>이상사례:</strong> {rx0?.e_i_1_1a_verbatim_term || '-'}{' '}
            {rx0?.investigator_causality_who_umc && (
              <span className="ml-1.5 inline-block rounded-md bg-slate-200 px-2.5 py-0.5 text-[14px] font-semibold text-slate-800">
                연구자 인과성: {rx0.investigator_causality_who_umc}
              </span>
            )}
          </div>
          <div className="text-slate-700">
            <strong>중대성 기준:</strong>{' '}
            {ma.seriousness.criteria.length > 0 ? ma.seriousness.criteria.join(', ') : '미기재 / Non-serious'}
          </div>
        </div>

        <div className="rounded-xl border border-emerald-200 bg-emerald-50/40 p-4.5 text-[15.5px] leading-relaxed space-y-2">
          <div className="flex items-center gap-2 text-[16.5px] font-bold text-emerald-950">
            <BookOpen className="h-5 w-5 text-emerald-700" />
            Step 4에서 선택한 근거 문헌 ({selectedArticles.length}편)
          </div>
          {selectedArticles.length > 0 ? (
            <ul className="abstract-scroll space-y-2 max-h-56 overflow-y-auto pr-2 text-[15px] leading-relaxed text-slate-800">
              {selectedArticles.map((art, i) => (
                <li key={art.pmid} className="leading-relaxed">
                  <span className="font-bold text-emerald-800">#{art.number ?? i + 1}</span>{' '}
                  {art.title_ko || art.title}{' '}
                  <span className="text-slate-600">({art.citation || art.pub_year})</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-[15px] text-slate-600">
              Step 4에서 문헌검색 후 Excel 검토를 거쳐 선택한 번호를 입력하면 이곳에 요약 표시됩니다.
            </p>
          )}
        </div>
      </div>

      <ReferenceFilesPanel
        caseRecord={caseRecord}
        dirty={dirty}
        onCaseSynced={onCaseSynced}
        onSaveCaseIfDirty={onSaveCaseIfDirty}
        onToast={onToast}
      />

      {/* Causality & Expectedness (User Manual Judgment) */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        {/* Causality */}
        <div className="rounded-xl border border-slate-200 bg-white p-5 space-y-4">
          <div className="flex items-center justify-between gap-2">
            <h4 className="text-[18px] font-bold text-slate-900">1. 인과성 평가 (Causality · 사용자 작성)</h4>
            <span className="rounded-full bg-blue-50 px-3 py-1 text-[14px] font-semibold text-blue-700">
              사용자 판단
            </span>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-[14.5px] font-semibold text-slate-700 mb-1.5">WHO-UMC 6단계</label>
              <select
                value={ma.relatedness.who_umc_category || ''}
                onChange={(e) => {
                  const val = e.target.value || null;
                  const bin: 'Related' | 'Not Related' | null =
                    val === 'Unlikely' ? 'Not Related' : val ? 'Related' : null;
                  updateAssessment({
                    relatedness: {
                      ...ma.relatedness,
                      who_umc_category: val,
                      binary_category: bin ?? ma.relatedness.binary_category,
                    },
                    section_b_review: {
                      ...ma.section_b_review,
                      who_umc_category: val,
                      binary_category: bin ?? ma.section_b_review.binary_category,
                    },
                  });
                }}
                className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-[16px] text-slate-900"
              >
                <option value="">-- 검토자 선택 --</option>
                {WHO_UMC_OPTIONS.map((opt) => (
                  <option key={opt} value={opt}>
                    {opt}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-[14.5px] font-semibold text-slate-700 mb-1.5">
                이분 판정 (Related / Not Related)
              </label>
              <select
                value={ma.relatedness.binary_category || ''}
                onChange={(e) => {
                  const val = (e.target.value || null) as 'Related' | 'Not Related' | 'Not Assessed' | null;
                  updateAssessment({
                    relatedness: { ...ma.relatedness, binary_category: val },
                    section_b_review: {
                      ...ma.section_b_review,
                      binary_category: val === 'Related' || val === 'Not Related' ? val : null,
                    },
                  });
                }}
                className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-[16px] text-slate-900"
              >
                <option value="">-- 선택 --</option>
                <option value="Related">Related (관련 있음)</option>
                <option value="Not Related">Not Related (관련 없음)</option>
                <option value="Not Assessed">Not Assessed</option>
              </select>
            </div>
          </div>

          <div>
            <label className="block text-[14.5px] font-semibold text-slate-700 mb-1.5">
              인과성 평가 근거 (시간적 선후관계, 병용약물·기저질환, 선택 문헌 근거 등)
            </label>
            <textarea
              rows={5}
              value={ma.relatedness.rationale}
              onChange={(e) =>
                updateAssessment({
                  relatedness: { ...ma.relatedness, rationale: e.target.value },
                })
              }
              placeholder="Step 1~4 자료 및 선택 문헌을 바탕으로 의학적 인과성 판단 근거를 작성하세요..."
              className="w-full rounded-lg border border-slate-300 px-4 py-3 text-[16.5px] leading-[1.7] text-slate-900"
            />
          </div>
        </div>

        {/* Expectedness */}
        <div className="rounded-xl border border-slate-200 bg-white p-5 space-y-4">
          <div className="flex items-center justify-between gap-2">
            <h4 className="text-[18px] font-bold text-slate-900">2. 예측성 평가 (Expectedness · 사용자 작성)</h4>
            <span className="rounded-full bg-blue-50 px-3 py-1 text-[14px] font-semibold text-blue-700">
              사용자 판단
            </span>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-[14.5px] font-semibold text-slate-700 mb-1.5">예측성 판정</label>
              <select
                value={ma.expectedness.category || ''}
                onChange={(e) => {
                  const val = (e.target.value || null) as 'Expected' | 'Unexpected' | 'Undetermined' | null;
                  updateAssessment({
                    expectedness: { ...ma.expectedness, category: val },
                    section_b_review: {
                      ...ma.section_b_review,
                      expectedness: val === 'Expected' || val === 'Unexpected' ? val : null,
                    },
                  });
                }}
                className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-[16px] text-slate-900"
              >
                <option value="">-- 검토자 선택 --</option>
                <option value="Expected">Expected (예측됨)</option>
                <option value="Unexpected">Unexpected (예측되지 않음)</option>
                <option value="Undetermined">Undetermined (미결정)</option>
              </select>
            </div>

            <div>
              <label className="block text-[14.5px] font-semibold text-slate-700 mb-1.5">
                참조 안전성 정보 (RSI)
              </label>
              <select
                value={ma.expectedness.reference_type}
                onChange={(e) =>
                  updateAssessment({
                    expectedness: {
                      ...ma.expectedness,
                      reference_type: e.target.value as 'IB' | 'Product Information' | 'Other',
                    },
                  })
                }
                className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-[16px] text-slate-900"
              >
                <option value="Product Information">Product Information (허가사항)</option>
                <option value="IB">Investigator&apos;s Brochure (IB)</option>
                <option value="Other">Other</option>
              </select>
            </div>
          </div>

          <div>
            <label className="block text-[14.5px] font-semibold text-slate-700 mb-1.5">
              참조문서 버전 / 최종 개정일
            </label>
            <input
              type="text"
              value={ma.expectedness.reference_document || ''}
              onChange={(e) =>
                updateAssessment({
                  expectedness: { ...ma.expectedness, reference_document: e.target.value },
                })
              }
              placeholder="예: 식약처 허가사항 (2026-01-15 개정)"
              className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-[16px] text-slate-900"
            />
          </div>

          <div>
            <label className="block text-[14.5px] font-semibold text-slate-700 mb-1.5">예측성 평가 근거</label>
            <textarea
              rows={4}
              value={ma.expectedness.rationale}
              onChange={(e) =>
                updateAssessment({
                  expectedness: { ...ma.expectedness, rationale: e.target.value },
                })
              }
              placeholder="허가사항(RSI) 또는 IB 반영 여부 및 판단 근거를 작성하세요..."
              className="w-full rounded-lg border border-slate-300 px-4 py-3 text-[16.5px] leading-[1.7] text-slate-900"
            />
          </div>
        </div>
      </div>

      {/* 3. [문헌조사] 초안 (외부 AI, Zero-PII) — Case Narrative는 2단계 Narrative 탭에서만 작성 */}
      <LiteratureSurveyPanel
        caseRecord={caseRecord}
        searchedLiteratureTerms={searchedLiteratureTerms}
        dirty={dirty}
        systemStatus={systemStatus}
        onChange={onChange}
        onCaseSynced={onCaseSynced}
        onSaveCaseIfDirty={onSaveCaseIfDirty}
        onOpenAISettings={onOpenAISettings}
        onToast={onToast}
      />

      {/* Section B Medical Review Comments + Approval + All Downloads */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 space-y-5">
        <div className="text-[18px] font-bold text-slate-900">
          4. Section B. Medical Review 코멘트 · 최종 승인 및 산출물 다운로드
        </div>

        <textarea
          rows={4}
          value={ma.section_b_review.comments}
          onChange={(e) =>
            updateAssessment({
              section_b_review: { ...ma.section_b_review, comments: e.target.value },
            })
          }
          placeholder="PV08B-V03 Section B. Medical Review 종합 의견 (MRR Word 문서에 그대로 반영됨)..."
          className="w-full rounded-lg border border-slate-300 px-4 py-3 text-[16.5px] leading-[1.7] text-slate-900"
        />

        <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
          <div>
            <label className="block text-[14.5px] font-semibold text-slate-700 mb-1.5">검토자 성명</label>
            <input
              type="text"
              value={reviewerName}
              onChange={(e) => setReviewerName(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-[16px] text-slate-900"
            />
          </div>
          <div className="md:col-span-2">
            <label className="block text-[14.5px] font-semibold text-slate-700 mb-1.5">승인 비고 (선택)</label>
            <div className="flex flex-wrap gap-2.5">
              <input
                type="text"
                value={reviewerNotes}
                onChange={(e) => setReviewerNotes(e.target.value)}
                placeholder="검토 완료 메모"
                className="flex-1 min-w-[200px] rounded-lg border border-slate-300 px-3.5 py-2.5 text-[16px] text-slate-900"
              />
              <button
                type="button"
                disabled={saving}
                onClick={() => void onApprove(reviewerName, reviewerNotes)}
                className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-5 py-2.5 text-[16px] font-bold text-white hover:bg-emerald-700 disabled:opacity-50 cursor-pointer"
              >
                {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <ShieldCheck className="h-5 w-5" />}
                {caseRecord.review_metadata.approved_for_export ? '승인 갱신' : '검토 저장 & 승인'}
              </button>
            </div>
          </div>
        </div>

        {caseRecord.review_metadata.approved_for_export && (
          <div className="flex items-center gap-2.5 rounded-xl bg-emerald-50 px-4 py-3 text-[15.5px] font-semibold text-emerald-900">
            <CheckCircle2 className="h-5 w-5 text-emerald-600" />
            승인 완료: {caseRecord.review_metadata.reviewer_name} ({caseRecord.review_metadata.reviewed_at})
          </div>
        )}

        {/* PV08B MRR template status / upload */}
        {tplStatus && (
          <div
            className={`flex flex-wrap items-center gap-3 rounded-xl border px-4 py-3 text-[15px] ${
              tplStatus.configured
                ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
                : 'border-amber-200 bg-amber-50 text-amber-900'
            }`}
          >
            <input
              ref={tplInputRef}
              type="file"
              accept=".docx"
              className="hidden"
              onChange={handleTemplateFile}
            />
            <span className="font-bold">PV08B MRR 양식 설정</span>
            {tplStatus.configured ? (
              <span className="rounded-full bg-emerald-600 px-3 py-1 text-[14px] font-semibold text-white">
                PV08B 양식 연결됨: {tplStatus.filename}
              </span>
            ) : (
              <span className="font-medium">
                PV08B 공식 양식 미등록 (현재 기본 범용 양식 사용 중) — 사내 PV08B-V03 양식(.docx)을 1회 업로드하면 공식 서식으로 출력됩니다.
              </span>
            )}
            <button
              type="button"
              disabled={tplBusy}
              onClick={() => tplInputRef.current?.click()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-[14px] font-bold text-slate-800 hover:bg-slate-50 disabled:opacity-60"
            >
              {tplBusy && <Loader2 className="h-4 w-4 animate-spin" />}
              {tplStatus.configured ? '양식 교체' : 'PV08B 양식(.docx) 업로드'}
            </button>
            {tplStatus.configured && tplStatus.source === 'uploaded' && (
              <button
                type="button"
                disabled={tplBusy}
                onClick={handleTemplateDelete}
                className="rounded-lg border border-rose-300 bg-white px-3 py-1.5 text-[14px] font-bold text-rose-700 hover:bg-rose-50 disabled:opacity-60"
              >
                업로드 제거
              </button>
            )}
          </div>
        )}

        {/* Unified Export Action Bar */}
        <div className="flex flex-wrap items-center gap-3 border-t border-slate-200 pt-4">
          <a
            href={api.caseJsonUrl(caseRecord.case_id)}
            onClick={(e) => handleDownloadClick(e, api.caseJsonUrl(caseRecord.case_id), onToast)}
            className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-[15.5px] font-bold text-slate-800 hover:bg-slate-50"
          >
            <Braces className="h-5 w-5 text-slate-600" />
            로컬 파싱 JSON (.json)
          </a>

          <a
            href={api.e2bXmlUrl(caseRecord.case_id)}
            onClick={(e) => handleDownloadClick(e, api.e2bXmlUrl(caseRecord.case_id), onToast)}
            className="inline-flex items-center gap-2 rounded-xl bg-blue-700 px-5 py-2.5 text-[15.5px] font-bold text-white hover:bg-blue-800"
          >
            <FileCode2 className="h-5 w-5" />
            ICH E2B(R3) XML (.xml)
            {validation && (
              <span className="ml-1 rounded-md bg-white/20 px-2 py-0.5 text-[14px]">
                {validation.is_valid_for_e2b ? '검증통과' : `오류 ${validation.error_count}`}
              </span>
            )}
          </a>

          <a
            href={api.mrrDocxUrl(caseRecord.case_id)}
            onClick={(e) => handleDownloadClick(e, api.mrrDocxUrl(caseRecord.case_id), onToast)}
            className="inline-flex items-center gap-2 rounded-xl bg-slate-900 px-5 py-2.5 text-[15.5px] font-bold text-white hover:bg-slate-800"
          >
            <FileText className="h-5 w-5" />
            MRR 초안 PV08B-V03 (.docx)
          </a>

          {ma.pubmed.articles.length > 0 && (
            <a
              href={api.literatureExcelUrl(caseRecord.case_id)}
              onClick={(e) => handleDownloadClick(e, api.literatureExcelUrl(caseRecord.case_id), onToast)}
              className="inline-flex items-center gap-2 rounded-xl bg-emerald-700 px-4 py-2.5 text-[15.5px] font-bold text-white hover:bg-emerald-800"
            >
              <FileSpreadsheet className="h-5 w-5" />
              문헌검색 Excel (.xlsx)
            </a>
          )}
        </div>
      </div>
    </div>
  );
};
