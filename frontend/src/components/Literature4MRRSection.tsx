import React, { useEffect, useRef, useState } from 'react';
import {
  Search,
  CheckSquare,
  ExternalLink,
  Loader2,
  Sparkles,
  Settings,
  AlertTriangle,
  FileSpreadsheet,
  Database,
  Eye,
  EyeOff,
  KeyRound,
  Save,
  ChevronDown,
  ChevronUp,
} from 'lucide-react';
import { api } from '../api/client';
import { handleDownloadClick } from '../utils/download';
import { ReferenceFilesPanel } from './ReferenceFilesPanel';
import type { CaseRecord, LiteratureSearchSource, SystemStatus } from '../types/case';
import {
  normalizeLiteratureTerms,
  type LiteratureSearchTerms,
} from '../utils/literatureTerms';

interface Props {
  caseRecord: CaseRecord;
  systemStatus: SystemStatus | null;
  dirty?: boolean;
  onCaseUpdated: (updated: CaseRecord) => void;
  onSearchExecuted?: (terms: LiteratureSearchTerms) => void;
  onSaveCaseIfDirty?: () => Promise<CaseRecord | null>;
  onOpenAISettings: () => void;
  onRefreshSystemStatus?: () => Promise<void> | void;
  onToast: (type: 'success' | 'error', text: string) => void;
}

type AIModeOption = 'translate' | 'summary' | 'none';

function deriveDefaultDrugTerms(c: CaseRecord): string {
  const out: string[] = [];
  for (const d of c.e2b.drugs) {
    if (d.g_k_1_characterization !== '1' && d.g_k_1_characterization !== '3') continue;
    for (const s of d.g_k_2_3_r_substances) {
      if (s.substance_name && !out.includes(s.substance_name.trim())) {
        out.push(s.substance_name.trim());
      }
    }
    if (out.length === 0 && d.g_k_2_2_medicinal_product_name) {
      out.push(d.g_k_2_2_medicinal_product_name.trim());
    }
  }
  return out.join(', ');
}

function deriveDefaultAeTerms(c: CaseRecord): string {
  const out: string[] = [];
  for (const rx of c.e2b.reactions) {
    const term =
      rx.meddra.selected_pt_name || rx.term_en || rx.e_i_1_1a_verbatim_term || rx.term_ko || '';
    if (term.trim() && !out.includes(term.trim())) {
      out.push(term.trim());
    }
  }
  return out.join(', ');
}

function deriveConfirmedMeddraPts(c: CaseRecord): string {
  const out: string[] = [];
  for (const rx of c.e2b.reactions) {
    const pt = rx.meddra.verified_by_reviewer ? rx.meddra.selected_pt_name : null;
    if (pt && pt.trim() && !out.includes(pt.trim())) {
      out.push(pt.trim());
    }
  }
  return out.join(', ');
}

export const Literature4MRRSection: React.FC<Props> = ({
  caseRecord,
  systemStatus,
  dirty = false,
  onCaseUpdated,
  onSearchExecuted,
  onSaveCaseIfDirty,
  onOpenAISettings,
  onRefreshSystemStatus,
  onToast,
}) => {
  const pm = caseRecord.medical_assessment.pubmed;
  const todayStr = new Date().toISOString().slice(0, 10);
  const fiveYearsAgoStr = `${new Date().getFullYear() - 5}-01-01`;

  const initialSource: LiteratureSearchSource =
    pm.search_source === 'consensus' || pm.site === 'Consensus' ? 'consensus' : 'pubmed';

  const [searchSource, setSearchSource] = useState<LiteratureSearchSource>(initialSource);
  const [drugTerms, setDrugTerms] = useState<string>(
    pm.drug_terms && pm.drug_terms.length > 0
      ? pm.drug_terms.join(', ')
      : deriveDefaultDrugTerms(caseRecord),
  );
  const [aeTerms, setAeTerms] = useState<string>(
    pm.ae_terms && pm.ae_terms.length > 0 ? pm.ae_terms.join(', ') : deriveDefaultAeTerms(caseRecord),
  );
  const [aeTermsTouched, setAeTermsTouched] = useState<boolean>(false);
  const [dateFrom, setDateFrom] = useState<string>(pm.date_from || fiveYearsAgoStr);
  const [dateTo, setDateTo] = useState<string>(pm.date_to || todayStr);
  const [freeFullText, setFreeFullText] = useState<boolean>(true);
  const [maxResults, setMaxResults] = useState<number>(20);
  const [aiMode, setAiMode] = useState<AIModeOption>(
    (pm.ai_mode as AIModeOption) || (systemStatus?.has_active_api_key ? 'translate' : 'none'),
  );
  const [aiModeTouched, setAiModeTouched] = useState<boolean>(false);
  const [searching, setSearching] = useState<boolean>(false);
  const [selecting, setSelecting] = useState<boolean>(false);
  const [numbersInput, setNumbersInput] = useState<string>(
    (pm.selected_numbers || []).join(', '),
  );

  // Consensus API Key UI state (masked by default; never logged)
  const [consensusApiKey, setConsensusApiKey] = useState<string>('');
  const [showConsensusKey, setShowConsensusKey] = useState<boolean>(false);
  const [savingConsensusKey, setSavingConsensusKey] = useState<boolean>(false);
  const [consensusKeyNotice, setConsensusKeyNotice] = useState<string | null>(null);
  const [consensusEnvConfiguredLocal, setConsensusEnvConfiguredLocal] = useState<boolean | null>(null);
  const consensusKeyInputRef = useRef<HTMLInputElement | null>(null);

  // Per-article abstract expand/collapse state (default compact height aligned to bibliographic info)
  const [expandedAbstracts, setExpandedAbstracts] = useState<Record<string, boolean>>({});

  const consensusEnvConfigured =
    consensusEnvConfiguredLocal ?? Boolean(systemStatus?.consensus_api_key_configured);

  useEffect(() => {
    if (systemStatus) {
      setConsensusEnvConfiguredLocal(Boolean(systemStatus.consensus_api_key_configured));
    }
  }, [systemStatus?.consensus_api_key_configured]);

  const confirmedMeddraPts = deriveConfirmedMeddraPts(caseRecord);

  // When systemStatus finishes loading and an API key exists, default aiMode to 'translate' unless user changed it
  useEffect(() => {
    if (!aiModeTouched && !pm.ai_mode && systemStatus?.has_active_api_key && aiMode === 'none') {
      setAiMode('translate');
    }
  }, [systemStatus?.has_active_api_key, aiModeTouched, pm.ai_mode, aiMode]);

  // Auto-suggest confirmed AE MedDRA PT (EN) when reviewer confirms MedDRA coding and hasn't manually edited aeTerms
  useEffect(() => {
    if (confirmedMeddraPts && !aeTermsTouched && !(pm.ae_terms && pm.ae_terms.length > 0)) {
      setAeTerms(confirmedMeddraPts);
    }
  }, [confirmedMeddraPts, aeTermsTouched, pm.ae_terms]);

  // Clamp maxResults to 50 when switching to Consensus
  const handleChangeSearchSource = (next: LiteratureSearchSource) => {
    setSearchSource(next);
    setConsensusKeyNotice(null);
    if (next === 'consensus' && maxResults > 50) {
      setMaxResults(50);
    }
  };

  // Sync defaults whenever active case switches
  useEffect(() => {
    const curPm = caseRecord.medical_assessment.pubmed;
    const nextSrc: LiteratureSearchSource =
      curPm.search_source === 'consensus' || curPm.site === 'Consensus' ? 'consensus' : 'pubmed';
    setSearchSource(nextSrc);
    if (nextSrc === 'consensus' && maxResults > 50) {
      setMaxResults(50);
    }
    setDrugTerms(
      curPm.drug_terms && curPm.drug_terms.length > 0
        ? curPm.drug_terms.join(', ')
        : deriveDefaultDrugTerms(caseRecord),
    );
    setAeTerms(
      curPm.ae_terms && curPm.ae_terms.length > 0
        ? curPm.ae_terms.join(', ')
        : deriveDefaultAeTerms(caseRecord),
    );
    setAeTermsTouched(false);
    setDateFrom(curPm.date_from || fiveYearsAgoStr);
    setDateTo(curPm.date_to || todayStr);
    setNumbersInput((curPm.selected_numbers || []).join(', '));
    setExpandedAbstracts({});
    setConsensusKeyNotice(null);
  }, [caseRecord.case_id]);

  // Keep numbers input synchronized with server selected_numbers
  useEffect(() => {
    const selNums = (pm.articles || [])
      .filter((a) => a.selected_for_mrr)
      .map((a, idx) => a.number ?? idx + 1);
    setNumbersInput(selNums.join(', '));
  }, [pm.selected_numbers?.join(','), pm.articles.length]);

  const handleSaveConsensusKey = async () => {
    const trimmed = consensusApiKey.trim();
    if (!trimmed) {
      setConsensusKeyNotice('저장할 Consensus API Key를 입력해 주세요.');
      onToast('error', '저장할 Consensus API Key를 입력해 주세요.');
      consensusKeyInputRef.current?.focus();
      return;
    }
    setSavingConsensusKey(true);
    setConsensusKeyNotice(null);
    try {
      const res = await api.updateConsensusApiKey({ api_key: trimmed });
      setConsensusEnvConfiguredLocal(res.configured);
      setConsensusApiKey('');
      setShowConsensusKey(false);
      await onRefreshSystemStatus?.();
      onToast('success', 'Consensus API Key가 로컬 .env에 저장되었습니다.');
    } catch (err) {
      onToast('error', `Consensus API Key 저장 실패: ${(err as Error).message}`);
    } finally {
      setSavingConsensusKey(false);
    }
  };

  const handleSearch = async () => {
    if (!drugTerms.trim()) {
      onToast('error', '의심약물명(또는 성분명)을 입력해 주세요.');
      return;
    }
    const trimmedConsensusKey = consensusApiKey.trim();
    if (searchSource === 'consensus' && !trimmedConsensusKey && !consensusEnvConfigured) {
      const msg = 'Consensus 문헌 검색을 실행하려면 먼저 Consensus API Key를 입력해 주세요.';
      setConsensusKeyNotice(msg);
      onToast('error', msg);
      consensusKeyInputRef.current?.focus();
      return;
    }
    setConsensusKeyNotice(null);

    const sourceLabel = searchSource === 'consensus' ? 'Consensus' : 'PubMed';
    setSearching(true);
    try {
      if (dirty && onSaveCaseIfDirty) {
        const saved = await onSaveCaseIfDirty();
        if (!saved) return;
      }
      const updated = await api.searchLiterature4MRR(caseRecord.case_id, {
        search_source: searchSource,
        site: searchSource === 'consensus' ? 'Consensus' : 'PubMed',
        drug_terms: drugTerms.trim(),
        ae_terms: aeTerms.trim(),
        date_from: dateFrom,
        date_to: dateTo,
        free_full_text: searchSource === 'pubmed' ? freeFullText : false,
        max_results: maxResults,
        ai_mode: aiMode,
        consensus_api_key:
          searchSource === 'consensus' && trimmedConsensusKey ? trimmedConsensusKey : undefined,
      });
      setExpandedAbstracts({});
      onCaseUpdated(updated);
      const resPm = updated.medical_assessment.pubmed;
      if (resPm.source_status === 'api_error' && resPm.error_message) {
        onToast('error', resPm.error_message);
      } else {
        onSearchExecuted?.({
          drugTerms: normalizeLiteratureTerms(
            resPm.drug_terms && resPm.drug_terms.length > 0 ? resPm.drug_terms : drugTerms,
          ),
          aeTerms: normalizeLiteratureTerms(
            resPm.ae_terms && resPm.ae_terms.length > 0 ? resPm.ae_terms : aeTerms,
          ),
        });
        onToast(
          'success',
          `[문헌검색기4MRR · ${sourceLabel}] 총 ${resPm.articles.length}편을 검색했습니다.`,
        );
      }
    } catch (err) {
      onToast('error', `${sourceLabel} 문헌 검색 실패: ${(err as Error).message}`);
    } finally {
      setSearching(false);
    }
  };

  const handleApplyNumbers = async (rawText?: string, explicitNums?: number[]) => {
    setSelecting(true);
    try {
      if (dirty && onSaveCaseIfDirty) {
        const saved = await onSaveCaseIfDirty();
        if (!saved) return;
      }
      const updated = await api.selectLiteratureNumbers(caseRecord.case_id, {
        numbers_text: explicitNums ? undefined : rawText ?? numbersInput,
        selected_numbers: explicitNums,
      });
      onCaseUpdated(updated);
      const count = updated.medical_assessment.pubmed.selected_numbers?.length ?? 0;
      onToast('success', `선택한 문헌 ${count}편이 Step 5 평가 및 MRR 근거로 반영되었습니다.`);
    } catch (err) {
      onToast('error', `문헌 번호 반영 실패: ${(err as Error).message}`);
    } finally {
      setSelecting(false);
    }
  };

  const toggleArticleNumber = (num: number) => {
    const current = new Set(
      (pm.articles || [])
        .filter((a) => a.selected_for_mrr)
        .map((a, idx) => a.number ?? idx + 1),
    );
    if (current.has(num)) {
      current.delete(num);
    } else {
      current.add(num);
    }
    const sorted = Array.from(current).sort((a, b) => a - b);
    setNumbersInput(sorted.join(', '));
    void handleApplyNumbers(undefined, sorted);
  };

  const toggleAbstractExpand = (rowKey: string) => {
    setExpandedAbstracts((prev) => ({ ...prev, [rowKey]: !prev[rowKey] }));
  };

  const selectedArticles = pm.articles.filter((a) => a.selected_for_mrr);
  const activeResultSite = pm.site || (pm.search_source === 'consensus' ? 'Consensus' : 'PubMed');

  return (
    <div className="space-y-5">
      {/* AI-only & Zero-PII notice */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-indigo-200 bg-indigo-50/70 px-5 py-3.5 text-[15px] leading-relaxed text-indigo-950">
        <div className="flex items-start gap-2.5">
          <Sparkles className="h-5 w-5 shrink-0 mt-0.5 text-indigo-600" />
          <span>
            <strong>AI 사용 전용 구간 (문헌검색기4MRR · Zero-PII):</strong> 환자 개인정보는 전송되지 않으며,
            오직 <strong>[의심약물명 + 이상사례명]</strong> 비식별 키워드로 <strong>PubMed 또는 Consensus</strong>를 검색하고
            공개 논문 초록의 한글 번역/요약과, 5단계 [문헌 저장 및 요약]의 선택 문헌 분석(4단계 검색 의심약물명·이상사례명·선택 공개 문헌, 5단계 인과성 등급·사유와 예측성 판정·참조유형·사유(날짜 자동 제외)만 전송; 원본 SAE 보고서·환자 식별정보·Case Narrative는 미전송)에 AI를 사용합니다.
          </span>
        </div>
        <button
          type="button"
          onClick={onOpenAISettings}
          className="inline-flex items-center gap-1.5 rounded-lg bg-white px-3.5 py-2 text-[14.5px] font-semibold text-indigo-700 ring-1 ring-indigo-200 hover:bg-indigo-100 cursor-pointer"
        >
          <Settings className="h-4 w-4" />
          {systemStatus?.has_active_api_key
            ? `번역 AI 설정 (${systemStatus.configured_llm_provider})`
            : '번역 AI 키 설정'}
        </button>
      </div>

      {/* Search Source Exclusive 2-Way Selector: PubMed OR Consensus */}
      <div className="rounded-xl border border-slate-200 bg-white p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-[15.5px] font-bold text-slate-900">
            <Database className="h-5 w-5 text-indigo-600" />
            <span>검색 소스 선택 (택 1 · 선택한 소스만 단독 호출)</span>
          </div>
          <span className="text-[14px] text-slate-500">
            소스를 변경해 다시 검색하면 이전 결과는 초기화되고 새로 선택한 소스 결과만 표시됩니다.
          </span>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-2" role="radiogroup" aria-label="문헌 검색 소스">
          <label
            className={`flex cursor-pointer items-start gap-3 rounded-xl border-2 p-4 transition ${
              searchSource === 'pubmed'
                ? 'border-blue-600 bg-blue-50/70 shadow-2xs'
                : 'border-slate-200 bg-slate-50/50 hover:border-slate-300'
            }`}
          >
            <input
              type="radio"
              name="lit-search-source"
              value="pubmed"
              checked={searchSource === 'pubmed'}
              onChange={() => handleChangeSearchSource('pubmed')}
              className="mt-1 h-5 w-5 text-blue-600 cursor-pointer"
            />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[16.5px] font-bold text-slate-900">PubMed</span>
                <span className="rounded-md bg-blue-100 px-2 py-0.5 text-[14px] font-semibold text-blue-800">
                  NCBI 공식 E-utilities
                </span>
              </div>
              <p className="mt-1 text-[14.5px] text-slate-600">
                무료 · API 키 불필요 · 의생명과학 논문(PMID) 및 Free Full Text 필터 지원
              </p>
            </div>
          </label>

          <label
            className={`flex cursor-pointer items-start gap-3 rounded-xl border-2 p-4 transition ${
              searchSource === 'consensus'
                ? 'border-indigo-600 bg-indigo-50/70 shadow-2xs'
                : 'border-slate-200 bg-slate-50/50 hover:border-slate-300'
            }`}
          >
            <input
              type="radio"
              name="lit-search-source"
              value="consensus"
              checked={searchSource === 'consensus'}
              onChange={() => handleChangeSearchSource('consensus')}
              className="mt-1 h-5 w-5 text-indigo-600 cursor-pointer"
            />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[16.5px] font-bold text-slate-900">Consensus</span>
                <span className="rounded-md bg-indigo-100 px-2 py-0.5 text-[14px] font-semibold text-indigo-800">
                  공식 REST API
                </span>
                {consensusEnvConfigured ? (
                  <span className="rounded-md bg-emerald-100 px-2 py-0.5 text-[14px] font-semibold text-emerald-800">
                    환경변수에 키 설정됨
                  </span>
                ) : (
                  <span className="rounded-md bg-amber-100 px-2 py-0.5 text-[14px] font-semibold text-amber-800">
                    API Key 입력 필요
                  </span>
                )}
              </div>
              <p className="mt-1 text-[14.5px] text-slate-600">
                의미 기반 학술 논문 검색 · 핵심 요지(Takeaway)/초록 발췌 · 아래 입력란 또는 <code>.env</code>의 <code>CONSENSUS_API_KEY</code> 사용
              </p>
            </div>
          </label>
        </div>
      </div>

      {/* Search Form */}
      <div className="grid grid-cols-1 gap-4 rounded-xl border border-slate-200 bg-slate-50/70 p-5 md:grid-cols-12">
        <div className="md:col-span-5">
          <label className="block text-[14.5px] font-semibold text-slate-700 mb-1.5">
            의심약물명 (또는 성분명 · 쉼표로 동의어 구분)
          </label>
          <input
            type="text"
            value={drugTerms}
            onChange={(e) => setDrugTerms(e.target.value)}
            placeholder="예: lasmiditan, atorvastatin"
            className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-[16px] text-slate-900"
          />
        </div>

        <div className="md:col-span-5">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-1.5">
            <label className="block text-[14.5px] font-semibold text-slate-700">
              이상사례명 (의심약물과 조합 · 쉼표로 동의어 구분)
            </label>
            {confirmedMeddraPts && (
              <button
                type="button"
                onClick={() => {
                  setAeTerms(confirmedMeddraPts);
                  setAeTermsTouched(false);
                }}
                className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-[13px] font-bold text-emerald-800 ring-1 ring-emerald-200 hover:bg-emerald-100 cursor-pointer"
                title="확정된 MedDRA 영문 PT를 이상사례 문헌검색 키워드로 반영합니다."
              >
                MedDRA PT 추천: {confirmedMeddraPts}
              </button>
            )}
          </div>
          <input
            type="text"
            value={aeTerms}
            onChange={(e) => {
              setAeTermsTouched(true);
              setAeTerms(e.target.value);
            }}
            placeholder="예: Vasovagal syncope, chest pain"
            className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-[16px] text-slate-900"
          />
        </div>

        <div className="md:col-span-2">
          <label className="block text-[14.5px] font-semibold text-slate-700 mb-1.5">최대 건수</label>
          <input
            type="number"
            min={1}
            max={searchSource === 'consensus' ? 50 : 200}
            value={maxResults}
            onChange={(e) => {
              const lim = searchSource === 'consensus' ? 50 : 200;
              const v = Math.max(1, Math.min(Number(e.target.value) || 20, lim));
              setMaxResults(v);
            }}
            className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-[16px] text-slate-900"
          />
        </div>

        <div className="md:col-span-2">
          <label className="block text-[14.5px] font-semibold text-slate-700 mb-1.5">
            {searchSource === 'consensus' ? '시작연도 (기준일)' : '시작일'}
          </label>
          <input
            type="date"
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-[15.5px] text-slate-900"
          />
        </div>

        <div className="md:col-span-2">
          <label className="block text-[14.5px] font-semibold text-slate-700 mb-1.5">
            {searchSource === 'consensus' ? '종료연도 (기준일)' : '종료일'}
          </label>
          <input
            type="date"
            value={dateTo}
            onChange={(e) => setDateTo(e.target.value)}
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-[15.5px] text-slate-900"
          />
        </div>

        <div className="md:col-span-3">
          <label className="block text-[14.5px] font-semibold text-slate-700 mb-1.5">AI 번역/요약 옵션</label>
          <select
            value={aiMode}
            onChange={(e) => {
              setAiModeTouched(true);
              setAiMode(e.target.value as AIModeOption);
            }}
            className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-[16px] text-slate-900"
          >
            <option value="translate">AI 초록 한글 번역 (전체)</option>
            <option value="summary">AI 초록 한글 요약</option>
            <option value="none">AI 사용 안 함 (원문만)</option>
          </select>
        </div>

        <div className="md:col-span-2 flex items-end pb-2">
          {searchSource === 'pubmed' ? (
            <label className="inline-flex items-center gap-2 text-[15.5px] font-medium text-slate-800 cursor-pointer">
              <input
                type="checkbox"
                checked={freeFullText}
                onChange={(e) => setFreeFullText(e.target.checked)}
                className="h-5 w-5 rounded border-slate-300"
              />
              Free Full Text만
            </label>
          ) : (
            <div className="text-[14px] text-slate-600 leading-snug">
              연도 필터(<code>year_min</code>~<code>year_max</code>) 적용
            </div>
          )}
        </div>

        <div className="md:col-span-3 flex items-end justify-end">
          <button
            type="button"
            disabled={searching}
            onClick={() => void handleSearch()}
            className={`inline-flex w-full items-center justify-center gap-2 rounded-xl px-5 py-3 text-[16px] font-bold text-white shadow-xs disabled:opacity-50 cursor-pointer ${
              searchSource === 'consensus'
                ? 'bg-indigo-600 hover:bg-indigo-700'
                : 'bg-blue-700 hover:bg-blue-800'
            }`}
          >
            {searching ? <Loader2 className="h-5 w-5 animate-spin" /> : <Search className="h-5 w-5" />}
            {searching
              ? `${searchSource === 'consensus' ? 'Consensus' : 'PubMed'} 검색 / 번역 중...`
              : `${searchSource === 'consensus' ? 'Consensus' : 'PubMed'} 문헌 검색 실행`}
          </button>
        </div>

        {/* Consensus API Key Input Row — shown only when Consensus is selected */}
        {searchSource === 'consensus' && (
          <div className="md:col-span-12 rounded-xl border border-indigo-200 bg-indigo-50/60 px-4 py-3.5 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <KeyRound className="h-4 w-4 text-indigo-700" />
                <label
                  htmlFor="consensus-api-key-input"
                  className="text-[14.5px] font-bold text-indigo-950"
                >
                  Consensus API Key
                </label>
                {consensusEnvConfigured ? (
                  <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-[13px] font-bold text-emerald-800 ring-1 ring-emerald-200">
                    환경변수에 키 설정됨
                  </span>
                ) : consensusApiKey.trim() ? (
                  <span className="rounded-full bg-indigo-100 px-2.5 py-0.5 text-[13px] font-bold text-indigo-800 ring-1 ring-indigo-200">
                    입력한 키로 검색
                  </span>
                ) : (
                  <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-[13px] font-bold text-amber-900 ring-1 ring-amber-200">
                    키 미설정 (입력 필요)
                  </span>
                )}
              </div>
              <span className="text-[13px] text-indigo-900/80">
                새 키를 입력하고 검색하면 입력한 키를 우선 사용하며, <strong>저장</strong> 클릭 시 로컬 <code>.env</code>에 보관됩니다.
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div className="relative flex-1 min-w-[260px]">
                <input
                  id="consensus-api-key-input"
                  ref={consensusKeyInputRef}
                  type={showConsensusKey ? 'text' : 'password'}
                  autoComplete="off"
                  spellCheck={false}
                  value={consensusApiKey}
                  onChange={(e) => {
                    setConsensusApiKey(e.target.value);
                    if (consensusKeyNotice) setConsensusKeyNotice(null);
                  }}
                  placeholder={
                    consensusEnvConfigured
                      ? '환경변수 키 사용 중 · 다른 키로 검색/변경하려면 여기에 입력하세요'
                      : 'Consensus API Key를 입력하세요 (X-API-KEY)'
                  }
                  className="w-full rounded-lg border border-indigo-300 bg-white pl-3.5 pr-11 py-2 text-[15px] font-mono text-slate-900 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
                />
                <button
                  type="button"
                  onClick={() => setShowConsensusKey((v) => !v)}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-md p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800 cursor-pointer"
                  aria-label={showConsensusKey ? 'Consensus API Key 숨기기' : 'Consensus API Key 보기'}
                  title={showConsensusKey ? '키 숨기기' : '키 보기'}
                >
                  {showConsensusKey ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
              <button
                type="button"
                disabled={savingConsensusKey || !consensusApiKey.trim()}
                onClick={() => void handleSaveConsensusKey()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-700 px-4 py-2 text-[14.5px] font-bold text-white shadow-2xs hover:bg-indigo-800 disabled:opacity-50 cursor-pointer"
                title="입력한 Consensus API Key를 로컬 .env 파일에 저장합니다."
              >
                {savingConsensusKey ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Save className="h-4 w-4" />
                )}
                저장 (.env)
              </button>
            </div>

            {consensusKeyNotice && (
              <div className="flex items-center gap-1.5 text-[13.5px] font-semibold text-rose-700">
                <AlertTriangle className="h-4 w-4 shrink-0" />
                <span>{consensusKeyNotice}</span>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Query info & error */}
      {pm.queries_used && pm.queries_used.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-xl bg-slate-100 px-4 py-3 text-[14.5px] leading-relaxed text-slate-700">
          <span
            className={`rounded-md px-2.5 py-0.5 text-[14px] font-bold ${
              activeResultSite === 'Consensus'
                ? 'bg-indigo-600 text-white'
                : 'bg-blue-700 text-white'
            }`}
          >
            {activeResultSite}
          </span>
          <span className="font-bold text-slate-900">실행 검색식:</span>
          <code className="break-all text-[14.5px] text-slate-800">{pm.queries_used[0]}</code>
          {pm.searched_at && <span className="text-slate-500">· {pm.searched_at}</span>}
          {pm.ai_model_used && (
            <span className="rounded-md bg-indigo-100 px-2.5 py-0.5 text-[14px] font-semibold text-indigo-800">
              AI: {pm.ai_model_used}
            </span>
          )}
        </div>
      )}

      {pm.error_message && (
        <div
          className={`flex items-start gap-2.5 rounded-xl border px-4 py-3.5 text-[15.5px] leading-relaxed ${
            pm.source_status === 'api_error'
              ? 'border-rose-300 bg-rose-50 text-rose-950'
              : 'border-amber-200 bg-amber-50 text-amber-950'
          }`}
        >
          <AlertTriangle
            className={`h-5 w-5 shrink-0 mt-0.5 ${
              pm.source_status === 'api_error' ? 'text-rose-600' : 'text-amber-600'
            }`}
          />
          <div>
            <div className="font-bold">
              {pm.source_status === 'api_error'
                ? `${activeResultSite} 검색 오류 안내`
                : '문헌 번역 참고 안내'}
            </div>
            <div className="mt-0.5">{pm.error_message}</div>
          </div>
        </div>
      )}

      {/* Excel Download + Numbered Selection Bar (Step 4 core workflow!) */}
      {pm.articles.length > 0 && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50/50 px-4 py-3 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2.5">
            <div>
              <div className="text-[15px] font-bold text-emerald-950">
                [{activeResultSite}] 검색 결과 총 {pm.articles.length}편 (번호 1 ~ {pm.articles.length})
              </div>
              <div className="mt-0.5 text-[13px] text-emerald-800">
                ① Excel 파일로 내려받아 검토한 뒤 → ② 아래 칸에 채택할 문헌 번호(n개)를 입력하거나 표에서 직접 체크하세요.
              </div>
            </div>
            <a
              href={api.literatureExcelUrl(caseRecord.case_id)}
              onClick={(e) => handleDownloadClick(e, api.literatureExcelUrl(caseRecord.case_id), onToast)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-700 px-3.5 py-2 text-[14px] font-bold text-white shadow-xs hover:bg-emerald-800"
            >
              <FileSpreadsheet className="h-4 w-4" />
              문헌검색 결과 Excel (.xlsx) 다운로드
            </a>
          </div>

          <div className="flex flex-wrap items-center gap-2.5 border-t border-emerald-200/80 pt-2.5">
            <label className="text-[14px] font-bold text-slate-900">선택할 문헌 번호 입력:</label>
            <input
              type="text"
              value={numbersInput}
              onChange={(e) => setNumbersInput(e.target.value)}
              placeholder="예: 1, 3, 5-7"
              className="flex-1 min-w-[200px] rounded-lg border border-emerald-300 bg-white px-3 py-1.5 text-[14.5px] font-mono text-slate-900"
            />
            <button
              type="button"
              disabled={selecting}
              onClick={() => void handleApplyNumbers()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-1.5 text-[14px] font-bold text-white hover:bg-slate-800 disabled:opacity-50 cursor-pointer"
            >
              {selecting ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckSquare className="h-4 w-4" />}
              선택 번호 반영 ({selectedArticles.length}편 선택됨)
            </button>
          </div>
        </div>
      )}

      <ReferenceFilesPanel
        caseRecord={caseRecord}
        dirty={dirty}
        onCaseSynced={onCaseUpdated}
        onSaveCaseIfDirty={onSaveCaseIfDirty}
        onToast={onToast}
      />

      {/* Compact Results Table — Abstract height (~116px) matched to bibliographic info height, scrollable + expandable */}
      {pm.articles.length > 0 ? (
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-2xs">
          <table className="w-full min-w-[1120px] table-fixed divide-y divide-slate-200">
            <colgroup>
              <col className="w-[3.5%]" />
              <col className="w-[3.5%]" />
              <col className="w-[5.5%]" />
              <col className="w-[23%]" />
              <col className="w-[8%]" />
              <col className="w-[52%]" />
              <col className="w-[4.5%]" />
            </colgroup>
            <thead className="bg-slate-100 text-[13px] font-bold text-slate-800">
              <tr>
                <th className="px-1.5 py-2.5 text-center whitespace-nowrap">선택</th>
                <th className="px-1.5 py-2.5 text-center whitespace-nowrap">번호</th>
                <th className="px-1.5 py-2.5 text-center whitespace-nowrap">연도</th>
                <th className="px-3 py-2.5 text-left">논문명 (원문 / 한글) · 서지정보</th>
                <th className="px-1.5 py-2.5 text-center whitespace-nowrap">연구유형</th>
                <th className="px-3 py-2.5 text-left">초록 · 발췌문 (한글 번역 / 원문)</th>
                <th className="px-1.5 py-2.5 text-center whitespace-nowrap">링크</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200">
              {pm.articles.map((art, idx) => {
                const num = art.number ?? idx + 1;
                const rowKey = `${art.pmid}-${num}`;
                const hasTranslation = Boolean(art.abstract_ko && art.abstract_ko.trim());
                const hasOriginal = Boolean(art.abstract && art.abstract.trim());
                const primaryAbstract = hasTranslation
                  ? art.abstract_ko || ''
                  : hasOriginal
                    ? art.abstract || ''
                    : '(초록 없음)';
                const isExpanded = Boolean(expandedAbstracts[rowKey]);
                const canToggleExpand =
                  primaryAbstract.length > 160 ||
                  primaryAbstract.includes('\n') ||
                  (hasTranslation && hasOriginal);
                const artSource = art.source || activeResultSite;
                return (
                  <tr
                    key={rowKey}
                    className={art.selected_for_mrr ? 'bg-emerald-50/55' : 'hover:bg-slate-50/70'}
                  >
                    <td className="px-1.5 py-2.5 text-center align-top">
                      <input
                        type="checkbox"
                        checked={art.selected_for_mrr}
                        onChange={() => toggleArticleNumber(num)}
                        className="mt-0.5 h-4 w-4 rounded border-slate-300 text-emerald-600 cursor-pointer"
                      />
                    </td>
                    <td className="px-1.5 py-2.5 text-center align-top text-[13.5px] font-bold text-slate-900">
                      {num}
                    </td>
                    <td className="px-1.5 py-2.5 text-center align-top text-[12.5px] font-medium text-slate-700 whitespace-nowrap">
                      {art.pub_year || '-'}
                      {art.pub_month ? `.${String(art.pub_month).padStart(2, '0')}` : ''}
                    </td>
                    <td className="px-3 py-2.5 align-top break-words">
                      <div className="mb-1 flex flex-wrap items-center gap-1.5">
                        <span
                          className={`inline-block rounded px-1.5 py-0.5 text-[12px] font-bold leading-none ${
                            artSource === 'Consensus'
                              ? 'bg-indigo-100 text-indigo-800'
                              : 'bg-blue-100 text-blue-800'
                          }`}
                        >
                          {artSource}
                        </span>
                        <span className="text-[12px] text-slate-500">
                          ID: {art.pmid}
                          {art.doi ? ` · DOI: ${art.doi}` : ''}
                        </span>
                      </div>
                      <div className="text-[15px] font-bold text-slate-900 leading-snug">
                        {art.title}
                      </div>
                      {art.title_ko && (
                        <div className="mt-0.5 text-[14px] font-semibold text-indigo-800 leading-snug">
                          {art.title_ko}
                        </div>
                      )}
                      <div className="mt-1 text-[12.5px] leading-snug text-slate-600">
                        {art.citation || `${art.journal} ${art.pub_year}`}
                      </div>
                    </td>
                    <td className="px-1.5 py-2.5 text-center align-top">
                      {art.study_type ? (
                        <span className="inline-block rounded bg-slate-100 px-1.5 py-0.5 text-[12.5px] font-semibold text-slate-700 break-keep leading-snug">
                          {art.study_type}
                        </span>
                      ) : (
                        <span className="text-[12.5px] text-slate-400">-</span>
                      )}
                    </td>
                    <td className="px-3 py-2.5 align-top">
                      <div className="rounded-lg border border-slate-200/90 bg-slate-50/75 px-3 py-2">
                        <div
                          className={`abstract-scroll ${
                            isExpanded ? 'max-h-none' : 'max-h-[116px]'
                          } overflow-y-auto pr-1`}
                        >
                          <div className="text-[14px] leading-[1.58] text-slate-900 whitespace-pre-line break-words">
                            {primaryAbstract}
                          </div>
                          {hasTranslation && hasOriginal && (
                            <details className="mt-2 border-t border-slate-200/80 pt-1.5">
                              <summary className="cursor-pointer select-none text-[12.5px] font-semibold text-slate-600 hover:text-slate-900">
                                원문 초록/발췌문 보기
                              </summary>
                              <div className="mt-1.5 text-[13.5px] leading-[1.58] text-slate-700 whitespace-pre-line break-words">
                                {art.abstract}
                              </div>
                            </details>
                          )}
                        </div>
                        {canToggleExpand && (
                          <div className="mt-1.5 flex justify-end border-t border-slate-200/70 pt-1">
                            <button
                              type="button"
                              onClick={() => toggleAbstractExpand(rowKey)}
                              className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[12.5px] font-semibold text-indigo-700 hover:bg-indigo-50 cursor-pointer"
                            >
                              {isExpanded ? (
                                <>
                                  접기 <ChevronUp className="h-3.5 w-3.5" />
                                </>
                              ) : (
                                <>
                                  펼치기 <ChevronDown className="h-3.5 w-3.5" />
                                </>
                              )}
                            </button>
                          </div>
                        )}
                      </div>
                    </td>
                    <td className="px-1.5 py-2.5 text-center align-top">
                      {art.pubmed_url && (
                        <a
                          href={art.pubmed_url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center justify-center gap-0.5 rounded px-1.5 py-1 text-[12.5px] font-semibold text-blue-700 hover:bg-blue-50 hover:underline whitespace-nowrap"
                        >
                          보기 <ExternalLink className="h-3 w-3 shrink-0" />
                        </a>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-5 py-6 text-center text-[14.5px] text-slate-600">
          {pm.source_status === 'api_error'
            ? '오류로 인해 검색 결과가 초기화되었습니다. 위 안내 메시지를 확인한 뒤 다시 검색하거나 다른 검색 소스를 선택해 주세요.'
            : (
              <>
                아직 문헌 검색을 실행하지 않았거나 결과가 0건입니다. 위에서 <strong>PubMed</strong> 또는{' '}
                <strong>Consensus</strong>를 선택한 뒤 검색 버튼을 눌러 주세요.
              </>
            )}
        </div>
      )}
    </div>
  );
};
