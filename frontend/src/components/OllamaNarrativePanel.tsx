import React, { useEffect, useRef, useState } from 'react';
import {
  Cpu,
  Play,
  Square,
  Save,
  Loader2,
  AlertTriangle,
  CheckCircle2,
  RefreshCw,
} from 'lucide-react';
import { api } from '../api/client';
import type { CaseRecord, NarrativeReadinessResponse } from '../types/case';

interface OllamaNarrativePanelProps {
  caseRecord: CaseRecord;
  dirty?: boolean;
  /** Render EN/KO narrative editors directly inside this panel (e.g. Step 5). Set false inside NarrativeTab which already has editors below. */
  showEditors?: boolean;
  onChange: (updated: CaseRecord) => void;
  onCaseSynced: (updated: CaseRecord) => void;
  onSaveCaseIfDirty?: () => Promise<CaseRecord | null>;
  onToast: (type: 'success' | 'error', text: string) => void;
}

const textareaCls =
  'w-full rounded-xl border border-slate-300 bg-white p-3.5 text-[15.5px] leading-[1.7] text-slate-900 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500';

/** Narrative 초안 사전 조건: 2단계 로컬 파싱 결과(이상사례·약물)만 필요(4·5단계 평가/문헌은 입력에서 제외). */
function computeClientMissing(c: CaseRecord): string[] {
  const missing: string[] = [];
  if (!c.e2b.reactions.length || !c.e2b.drugs.length) {
    missing.push('2단계 파싱 결과(이상사례·약물)가 없습니다');
  }
  return missing;
}

export const OllamaNarrativePanel: React.FC<OllamaNarrativePanelProps> = ({
  caseRecord,
  dirty = false,
  showEditors = true,
  onChange,
  onCaseSynced,
  onSaveCaseIfDirty,
  onToast,
}) => {
  const { narratives } = caseRecord;
  const [readiness, setReadiness] = useState<NarrativeReadinessResponse | null>(null);
  const [mode, setMode] = useState<'ai' | 'manual'>(
    narratives.narrative_mode === 'manual' ? 'manual' : 'ai',
  );
  const [langKo, setLangKo] = useState<boolean>(true);
  const [langEn, setLangEn] = useState<boolean>(true);

  const [streaming, setStreaming] = useState<boolean>(false);
  const [savingNarr, setSavingNarr] = useState<boolean>(false);
  const [statusMsg, setStatusMsg] = useState<string>('');
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [warnings, setWarnings] = useState<string[]>(narratives.ai_narrative_warnings || []);

  const abortRef = useRef<AbortController | null>(null);
  const latestCaseRef = useRef<CaseRecord>(caseRecord);
  latestCaseRef.current = caseRecord;

  const clientMissing = computeClientMissing(caseRecord);
  const isReady = clientMissing.length === 0;
  const modelName = readiness?.model || narratives.ai_narrative_model || 'qwen3:4b-instruct';

  const fetchReadiness = async () => {
    try {
      const r = await api.getNarrativeReadiness(caseRecord.case_id);
      setReadiness(r);
      if (r.mode === 'ai' || r.mode === 'manual') {
        setMode(r.mode);
      }
    } catch {
      // keep client-computed readiness fallback
    }
  };

  useEffect(() => {
    setErrorMsg(null);
    setStatusMsg('');
    setWarnings(caseRecord.narratives.ai_narrative_warnings || []);
    setMode(caseRecord.narratives.narrative_mode === 'manual' ? 'manual' : 'ai');
    void fetchReadiness();
    return () => {
      abortRef.current?.abort();
    };
  }, [caseRecord.case_id]);

  const handleModeChange = async (nextMode: 'ai' | 'manual') => {
    setMode(nextMode);
    setErrorMsg(null);
    try {
      const updated = await api.setNarrativeMode(caseRecord.case_id, nextMode);
      onCaseSynced({
        ...latestCaseRef.current,
        narratives: {
          ...latestCaseRef.current.narratives,
          narrative_mode: updated.narratives.narrative_mode,
        },
      });
    } catch (err) {
      setErrorMsg(`모드 변경 실패: ${(err as Error).message}`);
    }
  };

  const handleGenerate = async () => {
    if (!langKo && !langEn) {
      onToast('error', '생성할 언어(국문 또는 영문)를 하나 이상 선택해 주세요.');
      return;
    }
    if (!isReady) {
      const msg = `로컬 AI 서술문 생성 사전 조건 미완료:${clientMissing.join(' / ')}`;
      setErrorMsg(msg);
      onToast('error', msg);
      return;
    }

    setErrorMsg(null);
    setWarnings([]);
    setStreaming(true);
    setStatusMsg('로컬 Ollama(127.0.0.1)로 서술문 생성 준비 중...');

    try {
      // Persist any unsaved Step 2 edits (e.g. reactions/drugs/investigator causality G.k.9.i.2.r.1~3) before streaming
      if (dirty && onSaveCaseIfDirty) {
        const saved = await onSaveCaseIfDirty();
        if (!saved) {
          setStreaming(false);
          setStatusMsg('');
          return;
        }
      }

      // Ensure backend mode is 'ai'
      if (latestCaseRef.current.narratives.narrative_mode !== 'ai') {
        await api.setNarrativeMode(caseRecord.case_id, 'ai');
      }

      const langs = [langKo ? 'ko' : null, langEn ? 'en' : null].filter(Boolean).join(',');
      let koBuf = langKo ? '' : latestCaseRef.current.narratives.case_narrative_ko;
      let enBuf = langEn ? '' : latestCaseRef.current.narratives.h_1_case_narrative_en;

      if (langKo || langEn) {
        onChange({
          ...latestCaseRef.current,
          narratives: {
            ...latestCaseRef.current.narratives,
            narrative_mode: 'ai',
            case_narrative_ko: koBuf,
            h_1_case_narrative_en: enBuf,
          },
        });
      }

      setStatusMsg('로컬 AI(Ollama) 실시간 생성 중… (CPU 환경에서는 수 분 걸릴 수 있습니다)');
      const ctrl = new AbortController();
      abortRef.current = ctrl;

      const resp = await fetch(api.narrativeStreamUrl(caseRecord.case_id, langs), {
        method: 'POST',
        signal: ctrl.signal,
      });

      if (!resp.ok) {
        let detail = `HTTP ${resp.status}`;
        try {
          const j = await resp.json();
          detail = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail);
        } catch {
          const t = await resp.text();
          if (t) detail = t;
        }
        setErrorMsg(detail);
        setStatusMsg('');
        onToast('error', detail);
        return;
      }

      if (!resp.body) {
        throw new Error('스트리밍 응답 본문을 읽을 수 없습니다.');
      }

      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let lineBuf = '';
      let gotErr = false;
      const collectedWarnings: string[] = [];

      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        lineBuf += decoder.decode(value, { stream: true });
        let nlIdx: number;
        while ((nlIdx = lineBuf.indexOf('\n')) >= 0) {
          const line = lineBuf.slice(0, nlIdx).trim();
          lineBuf = lineBuf.slice(nlIdx + 1);
          if (!line) continue;

          let ev: {
            lang?: 'ko' | 'en';
            delta?: string;
            done?: boolean;
            warnings?: string[];
            finished?: boolean;
            model?: string;
            error?: string;
          };
          try {
            ev = JSON.parse(line);
          } catch {
            continue;
          }

          if (ev.error) {
            gotErr = true;
            setErrorMsg(ev.error);
            onToast('error', ev.error);
          } else if (ev.delta) {
            if (ev.lang === 'ko') {
              koBuf += ev.delta;
              setStatusMsg('로컬 AI(Ollama) 국문 Case Narrative 실시간 작성 중…');
            } else {
              enBuf += ev.delta;
              setStatusMsg('로컬 AI(Ollama) 영문 Case Narrative 실시간 작성 중…');
            }
            onChange({
              ...latestCaseRef.current,
              narratives: {
                ...latestCaseRef.current.narratives,
                narrative_mode: 'ai',
                case_narrative_ko: koBuf,
                h_1_case_narrative_en: enBuf,
              },
            });
          } else if (ev.done && ev.warnings && ev.warnings.length > 0) {
            const prefix = ev.lang === 'en' ? '(영문) ' : '(국문) ';
            for (const w of ev.warnings) {
              collectedWarnings.push(`${prefix}${w}`);
            }
            setWarnings([...collectedWarnings]);
          } else if (ev.finished && ev.model) {
            onChange({
              ...latestCaseRef.current,
              narratives: {
                ...latestCaseRef.current.narratives,
                narrative_mode: 'ai',
                ai_narrative_model: ev.model,
                ai_narrative_warnings: collectedWarnings,
                case_narrative_ko: koBuf,
                h_1_case_narrative_en: enBuf,
              },
            });
          }
        }
      }

      if (!gotErr) {
        setStatusMsg('생성 완료 — 내용을 검토·수정한 뒤 [서술문 저장 (MRR·E2B H.1 반영)]을 눌러 주세요.');
        onToast('success', '로컬 Ollama Case Narrative 초안 생성이 완료되었습니다.');
      } else {
        setStatusMsg('');
      }
    } catch (err) {
      const e = err as Error;
      if (e.name === 'AbortError') {
        setStatusMsg('생성이 중지되었습니다.');
      } else {
        const msg = `로컬 Ollama 실행 상태를 확인해 주세요. (${e.message})`;
        setErrorMsg(msg);
        setStatusMsg('');
        onToast('error', msg);
      }
    } finally {
      abortRef.current = null;
      setStreaming(false);
    }
  };

  const handleStop = () => {
    abortRef.current?.abort();
    setStatusMsg('생성을 중지하는 중...');
  };

  const handleSaveNarrative = async () => {
    setSavingNarr(true);
    setErrorMsg(null);
    try {
      const updated = await api.saveNarrative(caseRecord.case_id, {
        ko: narratives.case_narrative_ko || '',
        en: narratives.h_1_case_narrative_en || '',
      });
      onCaseSynced(updated);
      setStatusMsg('서술문이 저장되었습니다. 이후 내려받는 MRR(.docx)·E2B XML(H.1)에 반영됩니다.');
      onToast('success', '국문/영문 Case Narrative가 저장되어 MRR·E2B(R3) H.1에 반영되었습니다.');
    } catch (err) {
      const msg = `서술문 저장 실패: ${(err as Error).message}`;
      setErrorMsg(msg);
      onToast('error', msg);
    } finally {
      setSavingNarr(false);
    }
  };

  const updateNarr = (patch: Partial<CaseRecord['narratives']>) => {
    onChange({ ...caseRecord, narratives: { ...narratives, ...patch } });
  };

  return (
    <div className="rounded-xl border border-indigo-200 bg-indigo-50/40 p-4.5 space-y-3.5">
      {/* Header row */}
      <div className="flex flex-wrap items-center justify-between gap-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <Cpu className="h-5 w-5 text-indigo-700 shrink-0" />
          <h4 className="text-[16.5px] font-bold text-indigo-950">
            로컬 Ollama Case Narrative 실시간 생성 (127.0.0.1 전용 · 외부 전송 없음)
          </h4>
          <span className="rounded-full bg-white px-2.5 py-0.5 text-[13px] font-mono font-semibold text-indigo-800 ring-1 ring-indigo-200">
            모델: {modelName}
          </span>
        </div>

        <button
          type="button"
          onClick={() => void fetchReadiness()}
          disabled={streaming}
          className="inline-flex items-center gap-1 rounded-lg bg-white px-2.5 py-1 text-[13px] font-semibold text-slate-700 ring-1 ring-slate-200 hover:bg-slate-50 cursor-pointer disabled:opacity-50"
          title="Ollama 준비 상태 및 모델 설정을 다시 확인합니다."
        >
          <RefreshCw className="h-3.5 w-3.5" />
          상태 확인
        </button>
      </div>

      {/* Input-source notice (local AI only) */}
      <div className="rounded-lg border border-indigo-200 bg-white px-3.5 py-2.5 text-[14px] leading-relaxed text-indigo-950">
        <strong>5단계 [1. 인과성 평가] 입력 없이도</strong> 바로 생성할 수 있습니다. 로컬 AI(Ollama, 127.0.0.1)는{' '}
        <strong>2단계 로컬 파싱 결과(조사자/연구자 인과관계 평가 · G.k.9.i.2.r.1~3 포함) + 업로드한 원본 SAE 보고서</strong>만
        근거로 Narrative를 작성합니다. 외부로 전송되지 않으며, 4단계 문헌 검색 및 5단계 인과성·예측성 평가·외부 AI 문헌조사
        내용은 입력에 사용하지 않습니다.
      </div>

      {/* Missing readiness prerequisites banner */}
      {!isReady && (
        <div className="flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3.5 py-2.5 text-[14px] text-amber-950">
          <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-amber-600" />
          <div>
            <span className="font-bold">로컬 AI 서술문 사전 조건 미완료:</span>{' '}
            <span>{clientMissing.join(' · ')}</span>
          </div>
        </div>
      )}

      {/* Mode toggle & Controls */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-indigo-200/80 bg-white px-4 py-3">
        <div className="flex flex-wrap items-center gap-4 text-[14.5px]">
          <label className="inline-flex items-center gap-1.5 font-semibold text-slate-900 cursor-pointer">
            <input
              type="radio"
              name={`ollama-mode-${showEditors ? 'step6' : 'tab'}`}
              value="ai"
              checked={mode === 'ai'}
              disabled={streaming}
              onChange={() => void handleModeChange('ai')}
              className="h-4 w-4 text-indigo-600 cursor-pointer"
            />
            로컬 AI 사용 (Ollama)
          </label>
          <label className="inline-flex items-center gap-1.5 font-medium text-slate-700 cursor-pointer">
            <input
              type="radio"
              name={`ollama-mode-${showEditors ? 'step6' : 'tab'}`}
              value="manual"
              checked={mode === 'manual'}
              disabled={streaming}
              onChange={() => void handleModeChange('manual')}
              className="h-4 w-4 text-slate-600 cursor-pointer"
            />
            미사용 (직접 작성)
          </label>

          {mode === 'ai' && (
            <span className="inline-flex items-center gap-3 border-l border-slate-200 pl-3 text-[14px] text-slate-700">
              <label className="inline-flex items-center gap-1.5 cursor-pointer">
                <input
                  type="checkbox"
                  checked={langKo}
                  disabled={streaming}
                  onChange={(e) => setLangKo(e.target.checked)}
                  className="h-4 w-4 rounded border-slate-300 text-indigo-600"
                />
                국문 (KO)
              </label>
              <label className="inline-flex items-center gap-1.5 cursor-pointer">
                <input
                  type="checkbox"
                  checked={langEn}
                  disabled={streaming}
                  onChange={(e) => setLangEn(e.target.checked)}
                  className="h-4 w-4 rounded border-slate-300 text-indigo-600"
                />
                영문 (EN)
              </label>
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {mode === 'ai' && (
            <>
              <button
                type="button"
                disabled={streaming || !isReady}
                onClick={() => void handleGenerate()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-[14.5px] font-bold text-white shadow-2xs hover:bg-indigo-700 disabled:opacity-50 cursor-pointer"
              >
                {streaming ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Play className="h-4 w-4" />
                )}
                {streaming ? '실시간 생성 중...' : '로컬 AI(Ollama)로 초안 생성'}
              </button>
              {streaming && (
                <button
                  type="button"
                  onClick={handleStop}
                  className="inline-flex items-center gap-1 rounded-lg border border-rose-300 bg-rose-50 px-3 py-2 text-[14px] font-bold text-rose-700 hover:bg-rose-100 cursor-pointer"
                >
                  <Square className="h-3.5 w-3.5 fill-current" />
                  중지
                </button>
              )}
            </>
          )}

          <button
            type="button"
            disabled={streaming || savingNarr}
            onClick={() => void handleSaveNarrative()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-700 px-4 py-2 text-[14.5px] font-bold text-white shadow-2xs hover:bg-emerald-800 disabled:opacity-50 cursor-pointer"
          >
            {savingNarr ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Save className="h-4 w-4" />
            )}
            서술문 저장 (MRR·E2B H.1 반영)
          </button>
        </div>
      </div>

      {/* Live status / Warnings / Error banners */}
      {statusMsg && (
        <div className="flex items-center gap-2 rounded-lg bg-blue-50 px-3.5 py-2 text-[14px] font-medium text-blue-900">
          {streaming ? (
            <Loader2 className="h-4 w-4 animate-spin text-blue-600 shrink-0" />
          ) : (
            <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
          )}
          <span>{statusMsg}</span>
        </div>
      )}

      {errorMsg && (
        <div className="flex items-start gap-2 rounded-lg border border-rose-300 bg-rose-50 px-3.5 py-2.5 text-[14px] font-medium text-rose-900">
          <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-rose-600" />
          <span>{errorMsg}</span>
        </div>
      )}

      {warnings.length > 0 && (
        <div className="flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3.5 py-2.5 text-[14px] text-amber-950">
          <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-amber-600" />
          <div className="space-y-0.5">
            <div className="font-bold">서술문 자동 검증 경고 (내용을 확인 후 수정해 주세요):</div>
            <ul className="list-disc pl-5 space-y-0.5">
              {warnings.map((w, i) => (
                <li key={i}>{w}</li>
              ))}
            </ul>
          </div>
        </div>
      )}

      {/* Optional inline KO/EN editors (shown in Step 5 so user can stream, edit, and save in one place) */}
      {showEditors && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <div className="space-y-1.5">
            <label className="block text-[14px] font-bold text-slate-800">
              국문 Case Narrative (MRR 경과 요약 · 편집 가능)
            </label>
            <textarea
              rows={9}
              className={textareaCls}
              value={narratives.case_narrative_ko}
              onChange={(e) => updateNarr({ case_narrative_ko: e.target.value })}
              placeholder="로컬 Ollama 초안 생성 버튼을 누르거나 국문 Case Narrative를 직접 작성하세요..."
            />
          </div>
          <div className="space-y-1.5">
            <label className="block text-[14px] font-bold text-slate-800">
              English Case Narrative (ICH E2B H.1 · 편집 가능)
            </label>
            <textarea
              rows={9}
              className={textareaCls}
              value={narratives.h_1_case_narrative_en}
              onChange={(e) => updateNarr({ h_1_case_narrative_en: e.target.value })}
              placeholder="Click Generate with Local Ollama or write the English Case Narrative..."
            />
          </div>
        </div>
      )}
    </div>
  );
};
