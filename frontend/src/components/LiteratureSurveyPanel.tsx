import React, { useEffect, useRef, useState } from 'react';
import {
  Save,
  Loader2,
  AlertTriangle,
  ShieldCheck,
  Sparkles,
  Square,
  Settings,
  CheckCircle2,
} from 'lucide-react';
import { api } from '../api/client';
import type { CaseRecord, SystemStatus } from '../types/case';
import {
  buildLiteratureSummarizePayload,
  resolveLiteratureSurveyTerms,
  type LiteratureSearchTerms,
  type ResolvedLiteratureTerms,
} from '../utils/literatureTerms';

interface Props {
  caseRecord: CaseRecord;
  searchedLiteratureTerms?: LiteratureSearchTerms | null;
  dirty?: boolean;
  systemStatus?: SystemStatus | null;
  onChange: (updated: CaseRecord) => void;
  onCaseSynced: (updated: CaseRecord) => void;
  onSaveCaseIfDirty?: () => Promise<CaseRecord | null>;
  onOpenAISettings?: () => void;
  onToast: (type: 'success' | 'error', text: string) => void;
}

type ArticleProgress = {
  fetchStatus?: 'pdf' | 'xml' | 'abstract_only' | null;
  basis?: string | null;
  error?: string | null;
  done?: boolean;
};

function computeClientReadiness(
  caseRecord: CaseRecord,
  resolvedTerms: ResolvedLiteratureTerms,
): string[] {
  const ma = caseRecord.medical_assessment;
  const missing: string[] = [];

  if (resolvedTerms.drugTerms.length === 0) {
    missing.push('의심약물명(4단계 검색어 또는 성분명 G.k.2.3.r)이 없습니다');
  }

  if (resolvedTerms.aeTerms.length === 0) {
    missing.push('이상사례명(4단계 검색어 또는 E.i.1.1a)이 없습니다');
  }

  if (!(ma.relatedness.who_umc_category || ma.relatedness.binary_category)) {
    missing.push('인과성 등급이 선택되지 않았습니다');
  }

  if (!(ma.relatedness.rationale || '').trim()) {
    missing.push('인과성 평가 근거가 작성되지 않았습니다');
  }

  if (!ma.pubmed.articles.some((a) => a.selected_for_mrr)) {
    missing.push('4단계에서 선택된 문헌이 없습니다');
  }

  return missing;
}

const PHASE_LABELS: Record<string, string> = {
  prepare: '문헌 준비 중',
  fetch: '원문 다운로드 중',
  analyze: 'AI 문헌조사 생성 중',
  compose: '초안 구성 중',
};

/**
 * MRR [문헌조사] 초안: [문헌 저장 및 요약] 버튼 → 선택 문헌 원문 저장(PMC·Unpaywall, 유료는 초록 폴백) →
 * [문헌검색기4MRR]와 같은 외부 AI 엔진으로 발생률·병태생리·인과성 근거 추출 → 초안 작성.
 * 외부로 전송되는 것은 4단계(검색 의심약물명·이상사례명(미검색 시 추출값 fallback)·선택 공개 문헌)와
 * 5단계(1번 인과성 등급·사유, 2번 예측성 판정·참조유형·사유; 날짜 자동 제외)뿐입니다(Zero-PII 화이트리스트).
 */
export const LiteratureSurveyPanel: React.FC<Props> = ({
  caseRecord,
  searchedLiteratureTerms,
  dirty = false,
  systemStatus,
  onChange,
  onCaseSynced,
  onSaveCaseIfDirty,
  onOpenAISettings,
  onToast,
}) => {
  const ma = caseRecord.medical_assessment;
  const [running, setRunning] = useState(false);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [status, setStatus] = useState('');
  const [progressMap, setProgressMap] = useState<Record<number, ArticleProgress>>({});
  const [fetchMissingFulltext, setFetchMissingFulltext] = useState(false); // 기본 OFF = 빠른 모드
  const [elapsedSec, setElapsedSec] = useState(0);
  const [phaseTimeline, setPhaseTimeline] = useState<{ label: string; startSec: number }[]>([]);
  const startRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const latest = useRef(caseRecord);
  latest.current = caseRecord;

  // 실행 중 1초마다 경과 시간 갱신
  useEffect(() => {
    if (!running) return undefined;
    const id = window.setInterval(() => {
      setElapsedSec(Math.floor((Date.now() - startRef.current) / 1000));
    }, 1000);
    return () => window.clearInterval(id);
  }, [running]);

  useEffect(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setPhaseTimeline([]);
    setElapsedSec(0);
    setRunning(false);
    setErr(null);
    setStatus('');
    setProgressMap({});
    return () => {
      abortRef.current?.abort();
    };
  }, [caseRecord.case_id]);

  const resolvedTerms = resolveLiteratureSurveyTerms(caseRecord, searchedLiteratureTerms);
  const missingPrereqs = computeClientReadiness(caseRecord, resolvedTerms);
  const selectedArticles = ma.pubmed.articles.filter((a) => a.selected_for_mrr);
  const totalSelected = selectedArticles.length;
  const completedAnalyzeCount = Object.values(progressMap).filter((p) => p.done || p.error).length;
  const hasAiKey = Boolean(systemStatus?.has_active_api_key);

  const setText = (text: string) =>
    onChange({
      ...latest.current,
      medical_assessment: {
        ...latest.current.medical_assessment,
        literature_survey_text: text,
      },
    });

  const saveAndSummarize = async () => {
    setErr(null);
    setProgressMap({});
    setPhaseTimeline([]);
    startRef.current = Date.now();
    setElapsedSec(0);
    setRunning(true);
    setStatus('선택 문헌 원문 저장 및 외부 AI 분석 준비 중…');
    try {
      let activeRecord = latest.current;
      if (dirty && onSaveCaseIfDirty) {
        const saved = await onSaveCaseIfDirty();
        if (!saved) return;
        activeRecord = saved;
      }
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      const summarizePayload = buildLiteratureSummarizePayload(
        activeRecord,
        searchedLiteratureTerms,
        { fetchMissingFulltext },
      );
      const resp = await fetch(api.literatureSummarizeUrl(caseRecord.case_id), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(summarizePayload),
        signal: ctrl.signal,
      });
      if (!resp.ok) {
        let detail = `HTTP ${resp.status}`;
        try {
          const j = await resp.json();
          detail = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail);
        } catch {
          /* keep */
        }
        setErr(detail);
        setStatus('');
        onToast('error', detail);
        return;
      }
      if (!resp.body) throw new Error('스트리밍 응답을 읽을 수 없습니다.');

      const reader = resp.body.getReader();
      const dec = new TextDecoder();
      let buf = '';
      let partialAnalyzeErrors = 0;
      let fetchDoneCount = 0;
      let analyzeDoneCount = 0;
      let receivedFatalError = false;
      let serverTotalSec: number | null = null;

      const processLine = (line: string) => {
        if (!line.trim()) return;
        let ev: {
          stage?: string;
          number?: number;
          error?: string;
          status?: 'pdf' | 'xml' | 'abstract_only';
          basis?: string;
          finished?: boolean;
          warnings?: string[];
          skipped?: boolean;
          phase?: string;
          message?: string;
          elapsed_sec?: number;
          timing?: { total_sec?: number };
        };
        try {
          ev = JSON.parse(line);
        } catch {
          return;
        }
        if (ev.error && !ev.stage) {
          receivedFatalError = true;
          setErr(ev.error);
          setStatus('');
          onToast('error', ev.error);
          return;
        }
        if (ev.stage === 'phase' && ev.phase) {
          const startSec = Math.floor(ev.elapsed_sec ?? (Date.now() - startRef.current) / 1000);
          const label = PHASE_LABELS[ev.phase] ?? ev.message ?? ev.phase;
          setPhaseTimeline((prev) =>
            prev.length > 0 && prev[prev.length - 1].label === label ? prev : [...prev, { label, startSec }],
          );
          setStatus(ev.message ?? label);
          return;
        }
        if (ev.finished) {
          if (typeof ev.timing?.total_sec === 'number') serverTotalSec = ev.timing.total_sec;
          return;
        }
        if (ev.stage === 'fetch' && ev.number != null) {
          fetchDoneCount += 1;
          const num = ev.number;
          setProgressMap((prev) => ({
            ...prev,
            [num]: { ...prev[num], fetchStatus: ev.status ?? 'abstract_only' },
          }));
          const label = ev.status === 'abstract_only' ? '초록 사용' : '저장된 원문 사용';
          setStatus(`원문 확인 중 (#${num} · ${label} · ${fetchDoneCount}/${totalSelected})`);
        }
        if (ev.stage === 'analyze' && ev.number != null) {
          analyzeDoneCount += 1;
          const num = ev.number;
          if (ev.error) {
            partialAnalyzeErrors += 1;
            setProgressMap((prev) => ({
              ...prev,
              [num]: { ...prev[num], error: ev.error, done: false },
            }));
            setStatus(`외부 AI 문헌 분석 중 (#${num} 실패 · ${analyzeDoneCount}/${totalSelected})`);
          } else {
            setProgressMap((prev) => ({
              ...prev,
              [num]: { ...prev[num], basis: ev.basis ?? null, error: null, done: true },
            }));
            const basisText = ev.basis ? ` · ${ev.basis}` : '';
            setStatus(`외부 AI 문헌 분석 중 (#${num}${basisText} · ${analyzeDoneCount}/${totalSelected})`);
          }
        }
      };

      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        const lines = buf.split('\n');
        buf = lines.pop() || '';
        for (const line of lines) {
          processLine(line);
          if (receivedFatalError) return;
        }
      }
      if (buf.trim()) {
        processLine(buf);
        if (receivedFatalError) return;
      }

      const synced = await api.getCase(caseRecord.case_id);
      onCaseSynced(synced);

      const totalLabel = (serverTotalSec ?? (Date.now() - startRef.current) / 1000).toFixed(1);
      if (partialAnalyzeErrors > 0) {
        setStatus(
          `완료 (${totalLabel}초 소요, 일부 문헌 ${partialAnalyzeErrors}편 실패) — 아래 경고와 초안을 확인한 뒤 [작성내용 저장]하세요.`,
        );
        onToast(
          'error',
          `문헌 분석 완료 (총 ${totalSelected}편 중 ${partialAnalyzeErrors}편 실패 — 경고를 확인해 주세요).`,
        );
      } else {
        setStatus(`완료 (${totalLabel}초 소요) — 초안을 검토·수정한 뒤 [작성내용 저장]하세요.`);
        onToast('success', `[문헌조사] 초안을 생성했습니다 (총 ${totalSelected}편 분석 완료).`);
      }
    } catch (e) {
      if ((e as Error).name !== 'AbortError') {
        const m = (e as Error).message;
        setErr(m);
        setStatus('');
        onToast('error', m);
      } else {
        setStatus('중지했습니다.');
      }
    } finally {
      setRunning(false);
      abortRef.current = null;
    }
  };

  const save = async () => {
    setSaving(true);
    try {
      const textToSave = latest.current.medical_assessment.literature_survey_text || '';
      if (dirty && onSaveCaseIfDirty) {
        const saved = await onSaveCaseIfDirty();
        if (!saved) return;
      }
      const updated = await api.saveLiteratureSurvey(caseRecord.case_id, textToSave);
      onCaseSynced(updated);
      onToast('success', '[문헌조사]를 저장했습니다. MRR(.docx)에 반영됩니다.');
    } catch (e) {
      onToast('error', `저장 실패: ${(e as Error).message}`);
    } finally {
      setSaving(false);
    }
  };

  const warnings = ma.literature_survey_warnings || [];
  return (
    <div className="rounded-xl border border-indigo-200 bg-indigo-50/30 p-5 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-[18px] font-bold text-slate-900">
          3. 문헌조사 작성 (외부 AI · 약물–이상사례 인과성 근거)
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`inline-flex items-center gap-1 rounded-full px-3 py-1 text-[13.5px] font-semibold border ${
              hasAiKey
                ? 'bg-emerald-50 text-emerald-900 border-emerald-200'
                : 'bg-amber-50 text-amber-900 border-amber-200'
            }`}
          >
            {systemStatus?.has_active_api_key
              ? `외부 AI: ${systemStatus.configured_llm_provider}`
              : '외부 AI 키 미설정'}
          </span>
          {onOpenAISettings && (
            <button
              type="button"
              onClick={onOpenAISettings}
              className="inline-flex items-center gap-1 rounded-full bg-white px-3 py-1 text-[13.5px] font-semibold text-indigo-800 border border-indigo-200 hover:bg-indigo-100 cursor-pointer"
            >
              <Settings className="h-3.5 w-3.5" /> AI 설정
            </button>
          )}
          <span className="inline-flex items-center gap-1 rounded-full bg-white px-3 py-1 text-[13.5px] font-semibold text-indigo-800 border border-indigo-200">
            <ShieldCheck className="h-4 w-4" /> Zero-PII 화이트리스트 전송
          </span>
        </div>
      </div>

      <p className="text-[14.5px] text-slate-600">
        [문헌 저장 및 요약]을 누르면 선택 문헌의 원문(오픈액세스)을 PC에 저장하고, [문헌검색기4MRR]와 같은 외부 AI가 전문(없으면 초록)에서
        발생률·병태생리·인과성 근거를 추출해 초안을 만듭니다. <strong>외부로 전송되는 정보</strong>:{' '}
        <strong>4단계 검색·선택 정보</strong> — 검색에 사용한 의심약물명·이상사례명(미검색 시 추출값 대체), 선택 번호의 공개 문헌 정보;{' '}
        <strong>5단계 평가 정보</strong> — 1번 인과성 평가 등급·사유 및 2번 예측성 평가(판정·참조유형·사유, 날짜 자동 제외).{' '}
        <strong>미전송</strong> — 환자 식별정보, 기관·연구자, 원본 SAE 보고서 원문, Case Narrative 등은 전송되지 않습니다.
        문헌에 없는 수치·기전은 &quot;미기재&quot;로 표시되며, [References]에는 선택 문헌만 기재됩니다.
      </p>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 rounded-lg border border-indigo-200/80 bg-white/90 px-3.5 py-2 text-[13.5px] text-slate-700">
        <span className="font-bold text-indigo-950">외부 AI 전송 기준 키워드:</span>
        <span className="inline-flex flex-wrap items-center gap-1.5">
          <strong>의심약물명</strong>
          <span
            className={`rounded-full px-2 py-0.5 text-[12px] font-semibold ${
              resolvedTerms.drugSource === 'step4_search'
                ? 'bg-indigo-100 text-indigo-800'
                : 'bg-slate-100 text-slate-700'
            }`}
          >
            {resolvedTerms.drugSource === 'step4_search' ? '4단계 검색어' : '추출값 대체'}
          </span>
          <span className="font-medium text-slate-900">
            {resolvedTerms.drugTerms.length > 0 ? resolvedTerms.drugTerms.join(', ') : '미기재'}
          </span>
        </span>
        <span className="text-slate-300">|</span>
        <span className="inline-flex flex-wrap items-center gap-1.5">
          <strong>이상사례명</strong>
          <span
            className={`rounded-full px-2 py-0.5 text-[12px] font-semibold ${
              resolvedTerms.aeSource === 'step4_search'
                ? 'bg-indigo-100 text-indigo-800'
                : 'bg-slate-100 text-slate-700'
            }`}
          >
            {resolvedTerms.aeSource === 'step4_search' ? '4단계 검색어' : '추출값 대체'}
          </span>
          <span className="font-medium text-slate-900">
            {resolvedTerms.aeTerms.length > 0 ? resolvedTerms.aeTerms.join(', ') : '미기재'}
          </span>
        </span>
      </div>

      {/* Pre-flight readiness checklist */}
      {missingPrereqs.length > 0 && (
        <div className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-[14px] text-amber-950">
          <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-amber-600" />
          <div>
            <span className="font-bold">[문헌 저장 및 요약] 사전 확인 필요:</span>{' '}
            <span>{missingPrereqs.join(' · ')}</span>
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        {!running ? (
          <button
            type="button"
            onClick={saveAndSummarize}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-[15px] font-semibold text-white hover:bg-indigo-700 cursor-pointer"
          >
            <Sparkles className="h-4 w-4" /> 문헌 저장 및 요약
          </button>
        ) : (
          <button
            type="button"
            onClick={() => abortRef.current?.abort()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-4 py-2 text-[15px] font-semibold text-white cursor-pointer"
          >
            <Square className="h-4 w-4" /> 중지
          </button>
        )}
        <button
          type="button"
          onClick={save}
          disabled={saving || running}
          className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-4 py-2 text-[15px] font-semibold text-white hover:bg-slate-700 disabled:opacity-40 cursor-pointer"
        >
          {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />} 작성내용 저장
        </button>
        {running && (
          <span className="inline-flex items-center gap-1.5 text-[14px] font-semibold text-indigo-800">
            <Loader2 className="h-4 w-4 animate-spin text-indigo-600" />
            진행: {completedAnalyzeCount}/{totalSelected}편 · {elapsedSec}초 경과
          </span>
        )}
      </div>

      <label className="inline-flex items-center gap-2 text-[13.5px] text-slate-700 cursor-pointer select-none">
        <input
          type="checkbox"
          checked={fetchMissingFulltext}
          disabled={running}
          onChange={(e) => setFetchMissingFulltext(e.target.checked)}
          className="h-4 w-4 cursor-pointer accent-indigo-600"
        />
        미저장 원문 다운로드 시도 (기본: 저장된 원문 사용 · 없으면 즉시 초록)
      </label>

      {phaseTimeline.length > 0 && (
        <div className="text-[13.5px] text-slate-600">
          {phaseTimeline
            .map((p, i) => {
              const end = i + 1 < phaseTimeline.length ? phaseTimeline[i + 1].startSec : elapsedSec;
              const dur = running || i + 1 < phaseTimeline.length ? Math.max(0, end - p.startSec) : null;
              return dur == null ? p.label : `${p.label} (${dur}초)`;
            })
            .join(' → ')}
        </div>
      )}

      {status && (
        <div className="flex items-center gap-1.5 text-[14.5px] font-medium text-slate-700">
          {!running && !err && <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />}
          <span>{status}</span>
        </div>
      )}

      {/* Per-article progress pills while streaming / right after run */}
      {Object.keys(progressMap).length > 0 && (
        <div className="flex flex-wrap gap-2">
          {selectedArticles.map((art) => {
            const no = art.number ?? 0;
            const prog = progressMap[no];
            if (!prog) return null;
            const cls = prog.error
              ? 'border-rose-200 bg-rose-50 text-rose-800'
              : prog.done
                ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
                : 'border-indigo-200 bg-white text-indigo-900';
            return (
              <span
                key={`prog-${no}`}
                className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[12.5px] font-semibold ${cls}`}
              >
                <span>#{no}</span>
                {prog.error ? (
                  <span>실패</span>
                ) : prog.done ? (
                  <span>분석 완료{prog.basis ? ` (${prog.basis})` : ''}</span>
                ) : prog.fetchStatus ? (
                  <span>{prog.fetchStatus === 'abstract_only' ? '초록 확인됨' : '전문 저장됨'} · 분석 대기</span>
                ) : null}
              </span>
            );
          })}
        </div>
      )}

      {err && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-[14.5px] text-rose-800">
          {err}
        </div>
      )}

      {warnings.length > 0 && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[14px] text-amber-900 space-y-0.5">
          {warnings.map((w, i) => (
            <div key={i} className="flex gap-1.5">
              <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
              {w}
            </div>
          ))}
        </div>
      )}

      <textarea
        rows={12}
        value={ma.literature_survey_text || ''}
        readOnly={running}
        onChange={(e) => setText(e.target.value)}
        placeholder="비워 두면 선택 문헌 요약(자동 bullet)이 MRR [문헌조사]에 들어갑니다. [문헌 저장 및 요약]으로 초안을 만들거나 직접 작성하세요."
        className="w-full rounded-lg border border-slate-300 bg-white px-4 py-3 text-[16px] leading-[1.7] text-slate-900"
      />
      {ma.literature_survey_model && (
        <div className="text-[13px] text-slate-500">
          초안 생성 엔진: {ma.literature_survey_model} · 최종 확정은 Medical Reviewer
        </div>
      )}
    </div>
  );
};
