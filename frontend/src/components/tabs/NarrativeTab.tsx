import React from 'react';
import { RefreshCw, Loader2 } from 'lucide-react';
import type { CaseRecord } from '../../types/case';
import { OllamaNarrativePanel } from '../OllamaNarrativePanel';

interface NarrativeTabProps {
  caseRecord: CaseRecord;
  dirty?: boolean;
  regenerating: boolean;
  onChange: (updated: CaseRecord) => void;
  onCaseSynced: (updated: CaseRecord) => void;
  onSaveCaseIfDirty?: () => Promise<CaseRecord | null>;
  onRegenerate: () => Promise<void>;
  onToast: (type: 'success' | 'error', text: string) => void;
}

const textareaCls =
  'w-full rounded-xl border border-slate-300 bg-white p-4 text-[16.5px] leading-[1.75] text-slate-900 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500';

export const NarrativeTab: React.FC<NarrativeTabProps> = ({
  caseRecord,
  dirty = false,
  regenerating,
  onChange,
  onCaseSynced,
  onSaveCaseIfDirty,
  onRegenerate,
  onToast,
}) => {
  const { narratives } = caseRecord;

  const updateNarr = (patch: Partial<CaseRecord['narratives']>) => {
    onChange({ ...caseRecord, narratives: { ...narratives, ...patch } });
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-base font-bold text-slate-900">
            영문 / 국문 Case Narrative 편집 (ICH Section H.1 & MRR 국문 요약)
          </h3>
          <p className="mt-0.5 text-[15px] text-slate-600">
            영문 Narrative(H.1)는 E2B(R3) XML과 MRR(.docx)에 모두 반영되며, 국문 Narrative는 MRR(.docx)에 포함됩니다.
          </p>
        </div>
        <button
          type="button"
          disabled={regenerating}
          onClick={() => void onRegenerate()}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-[15px] font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
        >
          {regenerating ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <RefreshCw className="h-4 w-4" />
          )}
          규칙 기반(Zero-AI) 초안 재생성
        </button>
      </div>

      {/* Local Ollama Real-Time Streaming Narrative Panel */}
      <OllamaNarrativePanel
        caseRecord={caseRecord}
        dirty={dirty}
        showEditors={false}
        onChange={onChange}
        onCaseSynced={onCaseSynced}
        onSaveCaseIfDirty={onSaveCaseIfDirty}
        onToast={onToast}
      />

      <div className="grid gap-5 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          <label className="mb-2 block text-xs font-bold text-slate-800">
            English Case Narrative (ICH E2B H.1)
          </label>
          <textarea
            rows={14}
            className={textareaCls}
            value={narratives.h_1_case_narrative_en}
            onChange={(e) => updateNarr({ h_1_case_narrative_en: e.target.value })}
          />
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          <label className="mb-2 block text-xs font-bold text-slate-800">
            국문 Case Narrative (MRR 국문 경과 요약)
          </label>
          <textarea
            rows={14}
            className={textareaCls}
            value={narratives.case_narrative_ko}
            onChange={(e) => updateNarr({ case_narrative_ko: e.target.value })}
          />
        </div>
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          <label className="mb-1.5 block text-xs font-bold text-slate-700">
            보고자 의견 (Reporter's Comments — H.2)
          </label>
          <textarea
            rows={3}
            className={textareaCls}
            value={narratives.h_2_reporter_comments ?? ''}
            placeholder="미기재"
            onChange={(e) => updateNarr({ h_2_reporter_comments: e.target.value || null })}
          />
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          <label className="mb-1.5 block text-xs font-bold text-slate-700">
            의뢰자 / 의학 검토자 의견 (Sender's Comments — H.4)
          </label>
          <textarea
            rows={3}
            className={textareaCls}
            value={narratives.h_4_sender_comments ?? ''}
            placeholder="비워둘 경우 3요소 의학적 평가 요약이 XML H.4에 자동 반영됩니다."
            onChange={(e) => updateNarr({ h_4_sender_comments: e.target.value || null })}
          />
        </div>
      </div>
    </div>
  );
};
