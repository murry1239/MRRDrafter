import React, { useRef, useState } from 'react';
import { Cpu, Play, Square, Save, Loader2, AlertTriangle } from 'lucide-react';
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

/** MRR [문헌조사] 초안: 의심약물(G.k.2.3.r)–이상사례(E.i.1.1a) 인과성을 선택 문헌으로 뒷받침. 로컬 Ollama(127.0.0.1) 전용. */
export const LiteratureSurveyPanel: React.FC<Props> = ({
  caseRecord, dirty = false, onChange, onCaseSynced, onSaveCaseIfDirty, onToast,
}) => {
  const ma = caseRecord.medical_assessment;
  const [streaming, setStreaming] = useState(false);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [status, setStatus] = useState('');
  const abortRef = useRef<AbortController | null>(null);
  const latest = useRef(caseRecord);
  latest.current = caseRecord;
  const manual = caseRecord.narratives.narrative_mode === 'manual';

  const setText = (text: string) =>
    onChange({ ...latest.current, medical_assessment: { ...latest.current.medical_assessment, literature_survey_text: text } });

  const generate = async () => {
    setErr(null);
    setStreaming(true);
    setStatus('로컬 Ollama(127.0.0.1)로 [문헌조사] 생성 중… (CPU 환경에서는 수 분 걸릴 수 있습니다)');
    try {
      if (dirty && onSaveCaseIfDirty) {
        const saved = await onSaveCaseIfDirty();
        if (!saved) return;
      }
      setText('');
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      const resp = await fetch(api.literatureSurveyStreamUrl(caseRecord.case_id), { method: 'POST', signal: ctrl.signal });
      if (!resp.ok) {
        let detail = `HTTP ${resp.status}`;
        try { const j = await resp.json(); detail = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail); } catch { /* keep */ }
        setErr(detail); onToast('error', detail); return;
      }
      if (!resp.body) throw new Error('스트리밍 응답을 읽을 수 없습니다.');
      const reader = resp.body.getReader();
      const dec = new TextDecoder();
      let buf = '';
      let acc = '';
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        const lines = buf.split('\n');
        buf = lines.pop() || '';
        for (const line of lines) {
          if (!line.trim()) continue;
          let ev: { delta?: string; error?: string; done?: boolean };
          try { ev = JSON.parse(line); } catch { continue; }
          if (ev.error) { setErr(ev.error); onToast('error', ev.error); return; }
          if (ev.delta) { acc += ev.delta; setText(acc); }
        }
      }
      const fresh = await api.getCase(caseRecord.case_id);
      onCaseSynced(fresh);
      setStatus('생성 완료 — 내용을 검토·수정한 뒤 [저장]하세요.');
    } catch (e) {
      if ((e as Error).name !== 'AbortError') { const m = (e as Error).message; setErr(m); onToast('error', m); }
      else setStatus('생성을 중지했습니다.');
    } finally {
      setStreaming(false);
      abortRef.current = null;
    }
  };

  const extract = async () => {
    setErr(null);
    setStreaming(true);
    setStatus('선택 문헌을 1편씩 로컬 Ollama(127.0.0.1)로 분석 중… (전문 핵심 발췌 기반, CPU에서는 편당 수 분)');
    try {
      if (dirty && onSaveCaseIfDirty) {
        const saved = await onSaveCaseIfDirty();
        if (!saved) return;
      }
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      const resp = await fetch(api.literatureExtractUrl(caseRecord.case_id), { method: 'POST', signal: ctrl.signal });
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
          let ev: { number?: number; error?: string; done?: boolean };
          try { ev = JSON.parse(line); } catch { continue; }
          if (ev.error) { setErr(ev.error); onToast('error', ev.error); return; }
          if (ev.done) setStatus(`문헌 #${ev.number} 분석 완료`);
        }
      }
      onCaseSynced(await api.getCase(caseRecord.case_id));
      setStatus('문헌별 분석 완료 — 이어서 [로컬 AI로 초안 생성]을 실행하세요.');
    } catch (e) {
      if ((e as Error).name !== 'AbortError') { const m = (e as Error).message; setErr(m); onToast('error', m); }
      else setStatus('분석을 중지했습니다.');
    } finally {
      setStreaming(false);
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
  const selected = ma.pubmed.articles.filter((a) => a.selected_for_mrr);
  return (
    <div className="rounded-xl border border-indigo-200 bg-indigo-50/30 p-5 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-[18px] font-bold text-slate-900">3. 문헌조사 작성 (로컬 Ollama · 약물–이상사례 인과성 근거)</div>
        <span className="inline-flex items-center gap-1 rounded-full bg-white px-3 py-1 text-[13.5px] font-semibold text-indigo-800 border border-indigo-200">
          <Cpu className="h-4 w-4" /> 127.0.0.1 로컬 · 환자정보 미포함
        </span>
      </div>
      <p className="text-[14.5px] text-slate-600">
        입력: 의심약물 성분명, 이상사례명, 위 1번 인과성 등급·근거, 4단계에서 선택한 문헌(서지·초록, 원문이 저장된 경우 약물·이상사례·발생률·기전 키워드 핵심 발췌 2,500~3,500자)만 사용합니다.
        문헌에 없는 발생률·기전은 작성되지 않으며, 참고문헌([References])은 선택 문헌만 자동 기재됩니다.
        {manual && ' (현재 "로컬 AI 미사용"이 선택되어 직접 작성만 가능합니다. 2단계 Narrative 탭에서 [사용]으로 변경)'}
      </p>
      <div className="flex flex-wrap gap-2">
        {!streaming && (
          <button type="button" onClick={extract} disabled={manual}
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-300 bg-white px-4 py-2 text-[15px] font-semibold text-indigo-800 hover:bg-indigo-50 disabled:opacity-40 cursor-pointer">
            <Cpu className="h-4 w-4" /> 1) 선택 문헌 분석 (전문 발췌 → 발생률·기전 추출)
          </button>
        )}
        {!streaming ? (
          <button type="button" onClick={generate} disabled={manual}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-[15px] font-semibold text-white hover:bg-indigo-700 disabled:opacity-40 cursor-pointer">
            <Play className="h-4 w-4" /> 2) 로컬 AI로 [문헌조사] 초안 생성
          </button>
        ) : (
          <button type="button" onClick={() => abortRef.current?.abort()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-4 py-2 text-[15px] font-semibold text-white cursor-pointer">
            <Square className="h-4 w-4" /> 중지
          </button>
        )}
        <button type="button" onClick={save} disabled={saving || streaming}
          className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-4 py-2 text-[15px] font-semibold text-white hover:bg-slate-700 disabled:opacity-40 cursor-pointer">
          {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />} 저장
        </button>
      </div>
      {status && <div className="text-[14.5px] text-slate-600">{status}</div>}
      {err && <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-[14.5px] text-rose-800">{err}</div>}
      {warnings.length > 0 && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[14px] text-amber-900 space-y-0.5">
          {warnings.map((w, i) => (<div key={i} className="flex gap-1.5"><AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />{w}</div>))}
        </div>
      )}
      {selected.some((a) => a.extraction && Object.keys(a.extraction).length > 0) && (
        <div className="space-y-2 rounded-lg border border-slate-200 bg-white p-3 text-[14px] text-slate-800">
          <div className="font-bold text-slate-900">문헌별 분석 결과 (로컬 AI 추출 · 검토 필요)</div>
          {selected.filter((a) => a.extraction && Object.keys(a.extraction).length > 0).map((a) => (
            <div key={a.pmid + String(a.number)} className="border-t border-slate-100 pt-1.5">
              <div className="font-semibold">#{a.number} {a.title_ko || a.title} <span className="text-[12.5px] font-normal text-slate-500">· 근거: {a.extraction_basis}</span></div>
              {Object.entries(a.extraction || {}).map(([k, v]) => (<div key={k}><span className="font-semibold text-slate-600">{k}:</span> {v}</div>))}
              {(a.extraction_warnings || []).map((w, i) => (<div key={i} className="text-amber-800">⚠ {w}</div>))}
            </div>
          ))}
        </div>
      )}
      <textarea
        rows={10}
        value={ma.literature_survey_text || ''}
        readOnly={streaming}
        onChange={(e) => setText(e.target.value)}
        placeholder="비워 두면 선택 문헌 요약(자동 bullet)이 MRR [문헌조사]에 들어갑니다. 직접 작성하거나 로컬 AI 초안을 수정하세요."
        className="w-full rounded-lg border border-slate-300 bg-white px-4 py-3 text-[16px] leading-[1.7] text-slate-900"
      />
      {ma.literature_survey_model && <div className="text-[13px] text-slate-500">초안 생성 모델: {ma.literature_survey_model} · 최종 확정은 Medical Reviewer</div>}
    </div>
  );
};
