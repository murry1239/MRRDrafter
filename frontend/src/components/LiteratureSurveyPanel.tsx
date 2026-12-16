import React, { useRef, useState } from 'react';
import { Save, Loader2, AlertTriangle, ShieldCheck, Sparkles, Square } from 'lucide-react';
import { api } from '../api/client';
import type { CaseRecord } from '../types/case';

interface Props {
  caseRecord: CaseRecord;
  dirty?: boolean;
  onChange: (updated: CaseRecord) => void;
  onCaseSynced: (updated: CaseRecord) => void;
  onSaveCaseIfDirty?: () => Promise<CaseRecord | null>;
  onToast: (type: 'success' | 'error', text: string) => void;
}

/**
 * MRR [문헌조사] 초안: [저장 및 요약] 버튼 → 선택 문헌 원문 저장(PMC·Unpaywall, 유료는 초록 폴백) →
 * [문헌검색기4MRR]와 같은 외부 AI 엔진으로 발생률·병태생리·인과성 근거 추출 → 초안 작성.
 * 외부로 전송되는 것은 성분명·이상사례명·인과성 등급/사유·공개 문헌 텍스트뿐입니다(Zero-PII 화이트리스트).
 */
export const LiteratureSurveyPanel: React.FC<Props> = ({
  caseRecord, dirty = false, onChange, onCaseSynced, onSaveCaseIfDirty, onToast,
}) => {
  const ma = caseRecord.medical_assessment;
  const [running, setRunning] = useState(false);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [status, setStatus] = useState('');
  const abortRef = useRef<AbortController | null>(null);
  const latest = useRef(caseRecord);
  latest.current = caseRecord;

  const setText = (text: string) =>
    onChange({ ...latest.current, medical_assessment: { ...latest.current.medical_assessment, literature_survey_text: text } });

  const saveAndSummarize = async () => {
    setErr(null);
    setRunning(true);
    setStatus('선택 문헌 원문 저장 및 외부 AI 분석 준비 중…');
    try {
      if (dirty && onSaveCaseIfDirty) {
        const saved = await onSaveCaseIfDirty();
        if (!saved) return;
      }
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      const resp = await fetch(api.literatureSummarizeUrl(caseRecord.case_id), { method: 'POST', signal: ctrl.signal });
      if (!resp.ok) {
        let detail = `HTTP ${resp.status}`;
        try { const j = await resp.json(); detail = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail); } catch { /* keep */ }
        setErr(detail); onToast('error', detail); return;
      }
      if (!resp.body) throw new Error('스트리밍 응답을 읽을 수 없습니다.');
      const reader = resp.body.getReader();
      const dec = new TextDecoder();
      let buf = '';
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        const lines = buf.split('\n');
        buf = lines.pop() || '';
        for (const line of lines) {
          if (!line.trim()) continue;
          let ev: { stage?: string; number?: number; error?: string; status?: string; finished?: boolean };
          try { ev = JSON.parse(line); } catch { continue; }
          if (ev.error && !ev.stage) { setErr(ev.error); onToast('error', ev.error); return; }
          if (ev.stage === 'fetch') setStatus(`문헌 #${ev.number} 원문 확인: ${ev.status === 'abstract_only' ? '초록만 사용' : '전문 저장됨'}`);
          if (ev.stage === 'analyze') setStatus(ev.error ? `문헌 #${ev.number} 분석 실패: ${ev.error}` : `문헌 #${ev.number} 분석 완료`);
        }
      }
      onCaseSynced(await api.getCase(caseRecord.case_id));
      setStatus('완료 — 초안을 검토·수정한 뒤 [저장]하세요.');
    } catch (e) {
      if ((e as Error).name !== 'AbortError') { const m = (e as Error).message; setErr(m); onToast('error', m); }
      else setStatus('중지했습니다.');
    } finally {
      setRunning(false);
      abortRef.current = null;
    }
  };

  const save = async () => {
    setSaving(true);
    try {
      const updated = await api.saveLiteratureSurvey(caseRecord.case_id, latest.current.medical_assessment.literature_survey_text || '');
      onCaseSynced(updated);
      onToast('success', '[문헌조사]를 저장했습니다. MRR(.docx)에 반영됩니다.');
    } catch (e) {
      onToast('error', `저장 실패: ${(e as Error).message}`);
    } finally { setSaving(false); }
  };

  const warnings = ma.literature_survey_warnings || [];
  return (
    <div className="rounded-xl border border-indigo-200 bg-indigo-50/30 p-5 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-[18px] font-bold text-slate-900">3. 문헌조사 작성 (외부 AI · 약물–이상사례 인과성 근거)</div>
        <span className="inline-flex items-center gap-1 rounded-full bg-white px-3 py-1 text-[13.5px] font-semibold text-indigo-800 border border-indigo-200">
          <ShieldCheck className="h-4 w-4" /> Zero-PII 화이트리스트 전송
        </span>
      </div>
      <p className="text-[14.5px] text-slate-600">
        [저장 및 요약]을 누르면 선택 문헌의 원문(오픈액세스)을 PC에 저장하고, [문헌검색기4MRR]와 같은 외부 AI가 전문(없으면 초록)에서
        발생률·병태생리·인과성 근거를 추출해 초안을 만듭니다. <strong>외부로 전송되는 정보</strong>: 의심약물 성분명, 이상사례명,
        위 1번 인과성 등급·사유(날짜 자동 제외), 공개 문헌 텍스트. 피험자번호·기관·연구자·Case Narrative 등은 전송되지 않습니다.
        문헌에 없는 수치·기전은 "미기재"로 표시되며, [References]에는 선택 문헌만 기재됩니다.
      </p>
      <div className="flex flex-wrap gap-2">
        {!running ? (
          <button type="button" onClick={saveAndSummarize}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-[15px] font-semibold text-white hover:bg-indigo-700 cursor-pointer">
            <Sparkles className="h-4 w-4" /> 저장 및 요약
          </button>
        ) : (
          <button type="button" onClick={() => abortRef.current?.abort()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-4 py-2 text-[15px] font-semibold text-white cursor-pointer">
            <Square className="h-4 w-4" /> 중지
          </button>
        )}
        <button type="button" onClick={save} disabled={saving || running}
          className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-4 py-2 text-[15px] font-semibold text-white hover:bg-slate-700 disabled:opacity-40 cursor-pointer">
          {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />} 저장
        </button>
        {running && <Loader2 className="h-5 w-5 animate-spin text-indigo-600 self-center" />}
      </div>
      {status && <div className="text-[14.5px] text-slate-600">{status}</div>}
      {err && <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-[14.5px] text-rose-800">{err}</div>}
      {warnings.length > 0 && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[14px] text-amber-900 space-y-0.5">
          {warnings.map((w, i) => (<div key={i} className="flex gap-1.5"><AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />{w}</div>))}
        </div>
      )}
      <textarea
        rows={12}
        value={ma.literature_survey_text || ''}
        readOnly={running}
        onChange={(e) => setText(e.target.value)}
        placeholder="비워 두면 선택 문헌 요약(자동 bullet)이 MRR [문헌조사]에 들어갑니다. [저장 및 요약]으로 초안을 만들거나 직접 작성하세요."
        className="w-full rounded-lg border border-slate-300 bg-white px-4 py-3 text-[16px] leading-[1.7] text-slate-900"
      />
      {ma.literature_survey_model && <div className="text-[13px] text-slate-500">초안 생성 엔진: {ma.literature_survey_model} · 최종 확정은 Medical Reviewer</div>}
    </div>
  );
};
