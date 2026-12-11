import React, { useState } from 'react';
import {
  CheckCircle2,
  AlertTriangle,
  XCircle,
  FileDown,
  FileCode2,
  ShieldCheck,
  RefreshCw,
} from 'lucide-react';
import type { CaseRecord, ExportValidationResult } from '../types/case';
import { api } from '../api/client';

interface ExportPanelProps {
  caseRecord: CaseRecord;
  validation: ExportValidationResult | null;
  saving: boolean;
  onRefreshValidation: () => Promise<void>;
  onApprove: (reviewerName: string, reviewerNotes: string) => Promise<void>;
}

export const ExportPanel: React.FC<ExportPanelProps> = ({
  caseRecord,
  validation,
  saving,
  onRefreshValidation,
  onApprove,
}) => {
  const [reviewerName, setReviewerName] = useState(
    caseRecord.review_metadata.reviewer_name || 'Medical Reviewer',
  );
  const [reviewerNotes, setReviewerNotes] = useState(
    caseRecord.review_metadata.reviewer_notes || '',
  );
  const [xmlPreview, setXmlPreview] = useState<string | null>(null);
  const [loadingXml, setLoadingXml] = useState(false);

  const loadXmlPreview = async () => {
    setLoadingXml(true);
    try {
      const resp = await fetch(api.e2bXmlUrl(caseRecord.case_id));
      const text = await resp.text();
      setXmlPreview(text);
    } finally {
      setLoadingXml(false);
    }
  };

  const approved = caseRecord.review_metadata.approved_for_export;

  return (
    <div className="space-y-6">
      {/* Reviewer Sign-off */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
          <div>
            <h3 className="text-sm font-bold text-slate-900">
              1. 의학 검토자 확인 및 승인 (HITL Reviewer Sign-Off)
            </h3>
            <p className="text-xs text-slate-500">
              추출된 E2B(R3) 필드, MedDRA 용어, PubMed 근거 문헌, 3요소 평가 및 Section B를 확인한 뒤 승인하세요.
            </p>
          </div>
          {approved && (
            <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-100 px-3 py-1 text-xs font-bold text-emerald-800">
              <ShieldCheck className="h-4 w-4" />
              승인 완료 ({caseRecord.review_metadata.reviewed_at})
            </span>
          )}
        </div>

        <div className="grid gap-3 sm:grid-cols-3">
          <div>
            <label className="mb-1 block text-[11px] font-semibold text-slate-600">
              검토자 성명 (Medical Reviewer Name)
            </label>
            <input
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900 focus:border-blue-500 focus:outline-none"
              value={reviewerName}
              onChange={(e) => setReviewerName(e.target.value)}
            />
          </div>
          <div className="sm:col-span-2">
            <label className="mb-1 block text-[11px] font-semibold text-slate-600">
              검토 의견 / 비고 (Optional Reviewer Notes)
            </label>
            <input
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900 focus:border-blue-500 focus:outline-none"
              value={reviewerNotes}
              placeholder="예: MedDRA 코드 및 K-Label 최종 대조 완료"
              onChange={(e) => setReviewerNotes(e.target.value)}
            />
          </div>
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-3">
          <button
            type="button"
            disabled={saving}
            onClick={() => void onApprove(reviewerName, reviewerNotes)}
            className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-bold text-white shadow-xs hover:bg-emerald-700 disabled:opacity-50"
          >
            <ShieldCheck className="h-4 w-4" />
            변경사항 저장 및 최종 생성 승인 (Approve)
          </button>

          <a
            href={api.mrrDocxUrl(caseRecord.case_id)}
            className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-4 py-2 text-xs font-bold text-white shadow-xs hover:bg-blue-700"
          >
            <FileDown className="h-4 w-4" />
            MRR Draft (.docx · PV08B-V03) 다운로드
          </a>

          <a
            href={api.e2bXmlUrl(caseRecord.case_id)}
            className="inline-flex items-center gap-2 rounded-xl bg-slate-900 px-4 py-2 text-xs font-bold text-white shadow-xs hover:bg-slate-800"
          >
            <FileCode2 className="h-4 w-4" />
            SafetyDB ICH E2B(R3) (.xml) 다운로드
          </a>

          <button
            type="button"
            disabled={loadingXml}
            onClick={() => void loadXmlPreview()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <FileCode2 className="h-3.5 w-3.5 text-indigo-600" />
            {loadingXml ? 'XML 불러오는 중...' : 'E2B(R3) XML 세부 항목 미리보기'}
          </button>
        </div>
      </section>

      {/* Live Annotated E2B(R3) XML Preview */}
      {xmlPreview !== null && (
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
          <div className="flex items-center justify-between mb-2">
            <div>
              <h3 className="text-sm font-bold text-slate-900">
                ICH E2B(R3) XML 미리보기 (세부 항목 주석 포함)
              </h3>
              <p className="text-xs text-slate-500">
                각 입력 데이터 바로 아래에 ICH E2B(R3) 항목 코드 및 설명 주석(&lt;!--G.k.2.2: ...--&gt;)이 함께 출력됩니다.
              </p>
            </div>
            <button
              type="button"
              onClick={() => setXmlPreview(null)}
              className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-semibold text-slate-600 hover:bg-slate-50"
            >
              닫기
            </button>
          </div>
          <pre className="max-h-[480px] overflow-auto rounded-xl bg-slate-950 p-4 font-mono text-[11px] leading-relaxed text-emerald-200">
            {xmlPreview}
          </pre>
        </section>
      )}

      {/* Pre-export E2B(R3) XML Validation Report */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
        <div className="flex items-center justify-between mb-3">
          <div>
            <h3 className="text-sm font-bold text-slate-900">
              2. ICH E2B(R3) XML 필수 태그 사전 검증 로그
            </h3>
            <p className="text-xs text-slate-500">
              누락된 필수값이나 미확정 MedDRA 코드는 경고 로그로 표시되며, XML에는 표준 nullFlavor로 안전하게 처리됩니다.
            </p>
          </div>
          <button
            type="button"
            onClick={() => void onRefreshValidation()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className="h-3.5 w-3.5" /> 재검증
          </button>
        </div>

        {validation && (
          <div className="space-y-3">
            <div
              className={`flex items-center gap-2 rounded-lg px-3.5 py-2.5 text-xs font-semibold ${
                validation.is_valid_for_e2b
                  ? 'bg-emerald-50 text-emerald-900 border border-emerald-200'
                  : 'bg-rose-50 text-rose-900 border border-rose-200'
              }`}
            >
              {validation.is_valid_for_e2b ? (
                <CheckCircle2 className="h-4 w-4 text-emerald-600" />
              ) : (
                <XCircle className="h-4 w-4 text-rose-600" />
              )}
              <span>
                {validation.is_valid_for_e2b
                  ? `E2B(R3) 필수 태그 통과 (오류 0건 / 경고 ${validation.warning_count}건)`
                  : `E2B(R3) 필수 태그 오류 ${validation.error_count}건 / 경고 ${validation.warning_count}건 — 수정 후 생성을 권장합니다.`}
              </span>
            </div>

            {validation.issues.length > 0 && (
              <div className="divide-y divide-slate-100 rounded-lg border border-slate-200">
                {validation.issues.map((iss, idx) => (
                  <div key={idx} className="flex items-start gap-2.5 px-3 py-2 text-xs">
                    {iss.severity === 'error' ? (
                      <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-600" />
                    ) : (
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
                    )}
                    <div className="flex-1">
                      <span className="font-mono text-[11px] font-bold text-slate-700 mr-2">
                        [{iss.code}]
                      </span>
                      <span className="text-slate-800">{iss.message}</span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
};
