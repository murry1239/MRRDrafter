import React, { useState } from 'react';
import {
  CheckCircle2,
  XCircle,
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  Info,
  Trash2,
} from 'lucide-react';
import type { CaseRecord } from '../types/case';

interface IcsrValidityBannerProps {
  caseRecord: CaseRecord;
}

export const IcsrValidityBanner: React.FC<IcsrValidityBannerProps> = ({ caseRecord }) => {
  const [expanded, setExpanded] = useState(true);
  const [showDeleted, setShowDeleted] = useState(false);
  const { icsr_validity: v, review_metadata, source_document } = caseRecord;
  const flags = review_metadata.field_flags || [];
  const deletedRows = source_document.deleted_rows || [];

  const elements = [
    { label: '환자 (Patient)', ok: v.has_identifiable_patient },
    { label: '의심약물 (Suspect Drug)', ok: v.has_suspect_drug },
    { label: '이상사례 (Adverse Event)', ok: v.has_adverse_event },
    { label: '보고자 (Reporter)', ok: v.has_identifiable_reporter },
  ];

  const errorFlags = flags.filter((f) => f.severity === 'error');
  const warnFlags = flags.filter((f) => f.severity === 'warning');

  return (
    <div
      className={`rounded-xl border p-3.5 shadow-xs space-y-2.5 ${
        v.is_valid_icsr
          ? 'border-emerald-200 bg-emerald-50/50'
          : 'border-rose-200 bg-rose-50/70'
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs font-bold uppercase tracking-wide text-slate-700">
            유효 ICSR 4요소 점검:
          </span>
          {elements.map((el) => (
            <span
              key={el.label}
              className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium ${
                el.ok
                  ? 'bg-emerald-100 text-emerald-800'
                  : 'bg-rose-100 text-rose-800 ring-1 ring-rose-300'
              }`}
            >
              {el.ok ? (
                <CheckCircle2 className="h-3.5 w-3.5" />
              ) : (
                <XCircle className="h-3.5 w-3.5" />
              )}
              {el.label}
            </span>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {deletedRows.length > 0 && (
            <button
              type="button"
              onClick={() => setShowDeleted((prev) => !prev)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-rose-50 px-2.5 py-1 text-xs font-semibold text-rose-800 ring-1 ring-rose-200 hover:bg-rose-100"
            >
              <Trash2 className="h-3.5 w-3.5 text-rose-600" />
              <span>삭제 행 자동 제외 {deletedRows.length}건 (참고 로그)</span>
              {showDeleted ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
            </button>
          )}

          <button
            type="button"
            onClick={() => setExpanded((prev) => !prev)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-white/80 px-2.5 py-1 text-xs font-medium text-slate-700 ring-1 ring-slate-200 hover:bg-white"
          >
            <AlertTriangle
              className={`h-3.5 w-3.5 ${
                errorFlags.length > 0
                  ? 'text-rose-600'
                  : warnFlags.length > 0
                  ? 'text-amber-600'
                  : 'text-slate-400'
              }`}
            />
            <span>
              확인·보완 필요 항목 {flags.length}건 (오류 {errorFlags.length} / 경고 {warnFlags.length})
            </span>
            {expanded ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
          </button>
        </div>
      </div>

      {/* Deleted-Row Audit Log (2nd spec: strikethrough/pink shaded rows excluded from active extraction) */}
      {showDeleted && deletedRows.length > 0 && (
        <div className="rounded-lg border border-rose-200 bg-white p-3">
          <div className="text-xs font-bold text-rose-800 mb-1.5">
            CDMS 취소선/연분홍 음영 감지 — 자동 제외된 삭제 행 (MRR 및 E2B XML에 포함되지 않음)
          </div>
          <div className="space-y-1">
            {deletedRows.map((dr, idx) => (
              <div
                key={idx}
                className="flex flex-wrap items-center gap-2 rounded bg-rose-50/70 px-2.5 py-1.5 text-xs text-slate-700"
              >
                <span className="rounded bg-rose-200 px-1.5 py-0.5 text-[10px] font-bold text-rose-900">
                  P.{dr.page_number} · {dr.section} · No.{dr.row_no || '-'}
                </span>
                <span className="line-through text-slate-500">{dr.raw_cells.join(' | ')}</span>
                <span className="ml-auto text-[11px] text-rose-700">{dr.reason}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {expanded && flags.length > 0 && (
        <div className="grid gap-1.5 sm:grid-cols-2">
          {flags.map((flag, idx) => (
            <div
              key={`${flag.path}-${idx}`}
              className={`flex items-start gap-2 rounded-lg px-2.5 py-1.5 text-xs ${
                flag.severity === 'error'
                  ? 'bg-rose-100/80 text-rose-900'
                  : flag.severity === 'warning'
                  ? 'bg-amber-50 text-amber-900 ring-1 ring-amber-200'
                  : 'bg-white/90 text-slate-700 ring-1 ring-slate-200'
              }`}
            >
              {flag.severity === 'error' ? (
                <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-600" />
              ) : flag.severity === 'warning' ? (
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
              ) : (
                <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-blue-500" />
              )}
              <div>
                <span className="font-semibold">{flag.label}: </span>
                <span>{flag.message}</span>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
