import React, { useRef, useState } from 'react';
import {
  FileUp,
  FlaskConical,
  Download,
  Loader2,
  Clock,
  FileText,
  CheckCircle2,
  AlertTriangle,
  KeyRound,
  ExternalLink,
} from 'lucide-react';
import type { CaseRecord, SystemStatus } from '../types/case';
import { api } from '../api/client';

interface UploadPanelProps {
  systemStatus: SystemStatus | null;
  recentCases: CaseRecord[];
  busy: boolean;
  busyMessage: string;
  onOpenAISettings: () => void;
  onUploadPdf: (file: File, runPubmed: boolean) => Promise<void>;
  onRunTestMode: (runPubmed: boolean) => Promise<void>;
  onSelectCase: (caseRecord: CaseRecord) => void;
}

export const UploadPanel: React.FC<UploadPanelProps> = ({
  systemStatus,
  recentCases,
  busy,
  busyMessage,
  onOpenAISettings,
  onUploadPdf,
  onRunTestMode,
  onSelectCase,
}) => {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragActive, setDragActive] = useState(false);
  const [runPubmed, setRunPubmed] = useState(true);

  const handleFiles = (files: FileList | null) => {
    if (!files || files.length === 0) return;
    const file = files[0];
    if (!file.name.toLowerCase().endsWith('.pdf')) {
      alert('PDF 파일(.pdf)만 업로드할 수 있습니다.');
      return;
    }
    void onUploadPdf(file, runPubmed);
  };

  return (
    <div className="mx-auto max-w-5xl px-4 py-10">
      <div className="mb-6 text-center">
        <span className="inline-flex items-center gap-1.5 rounded-full bg-blue-50 px-3 py-1 text-xs font-semibold text-blue-700 ring-1 ring-blue-200">
          MRRDrafter 0.1 · Pharmacovigilance Medical Review Workspace
        </span>
        <h1 className="mt-3 text-3xl font-bold tracking-tight text-slate-900">
          CDMS SAE Report → MRR 초안(.docx) & ICH E2B(R3) XML
        </h1>
        <p className="mt-2 text-sm text-slate-600">
          SAE PDF를 Markdown으로 변환 후 AI가 E2B(R3) 항목을 추출하고, 실제 PubMed 문헌 스크리닝과
          의학 검토자(HITL) 수정을 거쳐 최종 문서를 생성합니다.
        </p>
      </div>

      {/* AI Provider & API Key Quick Bar */}
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white px-5 py-3.5 shadow-xs">
        <div className="flex flex-wrap items-center gap-2.5 text-xs">
          <KeyRound className="h-4 w-4 text-blue-600" />
          <span className="font-bold text-slate-800">현재 AI 설정:</span>
          {systemStatus ? (
            systemStatus.has_active_api_key ? (
              <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 font-semibold text-emerald-700 ring-1 ring-emerald-200">
                ✅ {systemStatus.configured_llm_provider} ({systemStatus.configured_llm_model})
              </span>
            ) : (
              <span className="rounded-full bg-amber-50 px-2.5 py-0.5 font-semibold text-amber-800 ring-1 ring-amber-200">
                ⚠️ API 키 미설정 ({systemStatus.configured_llm_provider} → 로컬/Mock 폴백)
              </span>
            )
          ) : null}
          <span className="hidden md:inline text-slate-300">|</span>
          <div className="flex flex-wrap items-center gap-2 text-[11px]">
            <span className="text-slate-500">키 발급:</span>
            <a
              href="https://aistudio.google.com/api-keys"
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-0.5 font-semibold text-emerald-700 hover:underline"
            >
              Gemini(무료) <ExternalLink className="h-2.5 w-2.5" />
            </a>
            <a
              href="https://console.anthropic.com/settings/keys"
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-0.5 font-semibold text-amber-800 hover:underline"
            >
              Claude <ExternalLink className="h-2.5 w-2.5" />
            </a>
            <a
              href="https://platform.openai.com/api-keys"
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-0.5 font-semibold text-indigo-700 hover:underline"
            >
              ChatGPT <ExternalLink className="h-2.5 w-2.5" />
            </a>
          </div>
        </div>
        <button
          type="button"
          onClick={onOpenAISettings}
          className="inline-flex items-center gap-1.5 rounded-xl bg-slate-900 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
        >
          <KeyRound className="h-3.5 w-3.5" />
          AI 선택 / API 키 설정
        </button>
      </div>

      {busy && (
        <div className="mb-6 flex items-center justify-center gap-3 rounded-xl border border-blue-200 bg-blue-50/90 px-5 py-4 text-sm font-medium text-blue-900 shadow-sm">
          <Loader2 className="h-5 w-5 animate-spin text-blue-600" />
          <span>{busyMessage || '처리 중입니다...'}</span>
        </div>
      )}

      <div className="grid gap-6 md:grid-cols-5">
        {/* Upload Card */}
        <div className="md:col-span-3 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <h2 className="text-base font-semibold text-slate-900">
            1. CDMS SAE Report PDF 업로드
          </h2>
          <p className="mt-1 text-xs text-slate-500">
            원문에 없는 수치·날짜는 추측하지 않고 미기재(null)로 표시하여 검토자가 확인하도록 합니다.
          </p>

          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDragActive(true);
            }}
            onDragLeave={() => setDragActive(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragActive(false);
              handleFiles(e.dataTransfer.files);
            }}
            onClick={() => !busy && inputRef.current?.click()}
            className={`mt-4 flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed p-10 text-center transition ${
              dragActive
                ? 'border-blue-500 bg-blue-50/60'
                : 'border-slate-300 bg-slate-50/60 hover:border-blue-400 hover:bg-slate-50'
            } ${busy ? 'pointer-events-none opacity-60' : ''}`}
          >
            <FileUp className="h-10 w-10 text-blue-600" />
            <p className="mt-3 text-sm font-semibold text-slate-800">
              SAE Report PDF 파일을 드래그하거나 클릭하여 선택
            </p>
            <p className="mt-1 text-xs text-slate-500">
              지원 형식: CDMS 추출 PDF (.pdf) — 텍스트 및 다중 페이지 표 파싱
            </p>
            <input
              ref={inputRef}
              type="file"
              accept=".pdf"
              className="hidden"
              onChange={(e) => handleFiles(e.target.files)}
            />
          </div>

          <label className="mt-4 flex items-center gap-2 text-xs text-slate-700">
            <input
              type="checkbox"
              checked={runPubmed}
              onChange={(e) => setRunPubmed(e.target.checked)}
              className="h-4 w-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
            />
            <span>추출 직후 실제 PubMed(NCBI E-utilities) 근거 문헌 스크리닝 자동 실행</span>
          </label>
        </div>

        {/* Test Mode Card */}
        <div className="md:col-span-2 flex flex-col justify-between rounded-2xl border border-indigo-200 bg-gradient-to-br from-indigo-50/70 to-white p-6 shadow-sm">
          <div>
            <div className="flex items-center gap-2 text-indigo-800">
              <FlaskConical className="h-5 w-5" />
              <h2 className="text-base font-semibold">테스트 모드 (Test Mode)</h2>
            </div>
            <p className="mt-2 text-xs leading-relaxed text-slate-600">
              실제 환자 정보가 없는 <strong>가상의 시판후조사(PMS) CDMS SAE PDF</strong>
              (Pembrolizumab / 면역매개 간염)를 자동 생성해{' '}
              <strong>PDF 파싱 → E2B 추출 → PubMed 실조회 → HITL 수정 → DOCX/XML 생성</strong>{' '}
              전 과정을 바로 테스트합니다.
            </p>
          </div>

          <div className="mt-6 space-y-2.5">
            <button
              type="button"
              disabled={busy}
              onClick={() => void onRunTestMode(runPubmed)}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-indigo-700 disabled:opacity-50"
            >
              <FlaskConical className="h-4 w-4" />
              샘플 SAE 케이스로 전체 파이프라인 실행
            </button>

            <a
              href={api.samplePdfUrl()}
              className="flex w-full items-center justify-center gap-2 rounded-xl border border-indigo-200 bg-white px-4 py-2 text-xs font-medium text-indigo-700 transition hover:bg-indigo-50"
            >
              <Download className="h-3.5 w-3.5" />
              가상 샘플 SAE PDF 파일만 다운로드
            </a>
          </div>
        </div>
      </div>

      {/* Recent Cases */}
      {recentCases.length > 0 && (
        <div className="mt-8 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="flex items-center justify-between">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-800">
              <Clock className="h-4 w-4 text-slate-500" />
              최근 작업 케이스 ({recentCases.length})
            </h3>
          </div>
          <div className="mt-3 divide-y divide-slate-100">
            {recentCases.map((c) => (
              <button
                key={c.case_id}
                type="button"
                onClick={() => onSelectCase(c)}
                className="flex w-full items-center justify-between py-3 text-left transition hover:bg-slate-50 px-2 rounded-lg"
              >
                <div className="flex items-center gap-3">
                  <FileText className="h-4 w-4 text-slate-400" />
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-semibold text-slate-900">{c.case_id}</span>
                      {c.source_document.is_sample_mode && (
                        <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-[10px] font-medium text-indigo-700">
                          TEST MODE
                        </span>
                      )}
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600 uppercase">
                        {c.status}
                      </span>
                    </div>
                    <p className="text-xs text-slate-500">
                      {c.source_document.filename} ·{' '}
                      {c.e2b.reactions[0]?.e_i_1_1a_verbatim_term || '이상사례 미기재'}
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-2 text-xs">
                  {c.icsr_validity.is_valid_icsr ? (
                    <span className="inline-flex items-center gap-1 text-emerald-700 font-medium">
                      <CheckCircle2 className="h-3.5 w-3.5" /> Valid ICSR
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 text-amber-700 font-medium">
                      <AlertTriangle className="h-3.5 w-3.5" /> 4요소 확인 필요
                    </span>
                  )}
                </div>
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
