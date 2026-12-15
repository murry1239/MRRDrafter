import React, { useEffect, useState } from 'react';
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
} from 'lucide-react';
import { api } from '../api/client';
import type { CaseRecord, LiteratureSearchSource, SystemStatus } from '../types/case';

interface Props {
  caseRecord: CaseRecord;
  systemStatus: SystemStatus | null;
  onCaseUpdated: (updated: CaseRecord) => void;
  onOpenAISettings: () => void;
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
  onCaseUpdated,
  onOpenAISettings,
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
  }, [caseRecord.case_id]);

  // Keep numbers input synchronized with server selected_numbers
  useEffect(() => {
    const selNums = (pm.articles || [])
      .filter((a) => a.selected_for_mrr)
      .map((a, idx) => a.number ?? idx + 1);
    setNumbersInput(selNums.join(', '));
  }, [pm.selected_numbers?.join(','), pm.articles.length]);

  const handleSearch = async () => {
    if (!drugTerms.trim()) {
      onToast('error', '의심약물명(또는 성분명)을 입력해 주세요.');
      return;
    }
    const sourceLabel = searchSource === 'consensus' ? 'Consensus' : 'PubMed';
    setSearching(true);
    try {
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
      });
      onCaseUpdated(updated);
      const resPm = updated.medical_assessment.pubmed;
      if (resPm.source_status === 'api_error' && resPm.error_message) {
        onToast('error', resPm.error_message);
      } else {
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
      const updated = await api.selectLiteratureNumbers(caseRecord.case_id, {
        numbers_text: explicitNums ? undefined : rawText ?? numbersInput,
        selected_numbers: explicitNums,
      });
      onCaseUpdated(updated);
      const count = updated.medical_assessment.pubmed.selected_numbers?.length ?? 0;
      onToast('success', `선택한 문헌 ${count}편이 Step 6 평가 및 MRR 근거로 반영되었습니다.`);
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
            공개 논문 초록의 한글 번역/요약에만 AI를 사용합니다.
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
                {systemStatus?.consensus_api_key_configured ? (
                  <span className="rounded-md bg-emerald-100 px-2 py-0.5 text-[14px] font-semibold text-emerald-800">
                    키 설정됨
                  </span>
                ) : (
                  <span className="rounded-md bg-amber-100 px-2 py-0.5 text-[14px] font-semibold text-amber-800">
                    .env 키 필요
                  </span>
                )}
              </div>
              <p className="mt-1 text-[14.5px] text-slate-600">
                의미 기반 학술 논문 검색 · 핵심 요지(Takeaway)/초록 발췌 · <code>.env</code>의 <code>CONSENSUS_API_KEY</code> 사용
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

      {/* Excel Download + Numbered Selection Bar (Step 5 core workflow!) */}
      {pm.articles.length > 0 && (
        <div className="rounded-xl border-2 border-emerald-200 bg-emerald-50/50 p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="text-[17px] font-bold text-emerald-950">
                [{activeResultSite}] 검색 결과 총 {pm.articles.length}편 (번호 1 ~ {pm.articles.length})
              </div>
              <div className="mt-0.5 text-[15px] text-emerald-800">
                ① Excel 파일로 내려받아 검토한 뒤 → ② 아래 칸에 채택할 문헌 번호(n개)를 입력하거나 표에서 직접 체크하세요.
              </div>
            </div>
            <a
              href={api.literatureExcelUrl(caseRecord.case_id)}
              className="inline-flex items-center gap-2 rounded-xl bg-emerald-700 px-4 py-2.5 text-[15.5px] font-bold text-white shadow-xs hover:bg-emerald-800"
            >
              <FileSpreadsheet className="h-5 w-5" />
              문헌검색 결과 Excel (.xlsx) 다운로드
            </a>
          </div>

          <div className="flex flex-wrap items-center gap-3 border-t border-emerald-200/80 pt-3.5">
            <label className="text-[15.5px] font-bold text-slate-900">선택할 문헌 번호 입력:</label>
            <input
              type="text"
              value={numbersInput}
              onChange={(e) => setNumbersInput(e.target.value)}
              placeholder="예: 1, 3, 5-7"
              className="flex-1 min-w-[220px] rounded-lg border border-emerald-300 bg-white px-4 py-2.5 text-[16px] font-mono text-slate-900"
            />
            <button
              type="button"
              disabled={selecting}
              onClick={() => void handleApplyNumbers()}
              className="inline-flex items-center gap-2 rounded-xl bg-slate-900 px-4 py-2.5 text-[15.5px] font-bold text-white hover:bg-slate-800 disabled:opacity-50 cursor-pointer"
            >
              {selecting ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckSquare className="h-4 w-4" />}
              선택 번호 반영 ({selectedArticles.length}편 선택됨)
            </button>
          </div>
        </div>
      )}

      {/* Results Table — Abstract Translation Column occupies 57% of total width with 17.5px / 1.8 line-height */}
      {pm.articles.length > 0 ? (
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-2xs">
          <table className="w-full min-w-[1180px] table-fixed divide-y divide-slate-200">
            <colgroup>
              <col className="w-[3.5%]" />
              <col className="w-[3.5%]" />
              <col className="w-[5.5%]" />
              <col className="w-[18%]" />
              <col className="w-[8%]" />
              <col className="w-[57%]" />
              <col className="w-[4.5%]" />
            </colgroup>
            <thead className="bg-slate-100 text-[14.5px] font-bold text-slate-800">
              <tr>
                <th className="px-2 py-3.5 text-center whitespace-nowrap">선택</th>
                <th className="px-2 py-3.5 text-center whitespace-nowrap">번호</th>
                <th className="px-2 py-3.5 text-center whitespace-nowrap">연도</th>
                <th className="px-3.5 py-3.5 text-left">논문명 (원문 / 한글) · 서지정보</th>
                <th className="px-2 py-3.5 text-center whitespace-nowrap">연구유형</th>
                <th className="px-4 py-3.5 text-left">초록 · 발췌문 (한글 번역 / 원문)</th>
                <th className="px-2 py-3.5 text-center whitespace-nowrap">링크</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200">
              {pm.articles.map((art, idx) => {
                const num = art.number ?? idx + 1;
                const hasTranslation = Boolean(art.abstract_ko && art.abstract_ko.trim());
                const hasOriginal = Boolean(art.abstract && art.abstract.trim());
                const artSource = art.source || activeResultSite;
                return (
                  <tr
                    key={`${art.pmid}-${num}`}
                    className={art.selected_for_mrr ? 'bg-emerald-50/55' : 'hover:bg-slate-50/70'}
                  >
                    <td className="px-2 py-4 text-center align-top">
                      <input
                        type="checkbox"
                        checked={art.selected_for_mrr}
                        onChange={() => toggleArticleNumber(num)}
                        className="mt-1 h-5 w-5 rounded border-slate-300 text-emerald-600 cursor-pointer"
                      />
                    </td>
                    <td className="px-2 py-4 text-center align-top text-[16px] font-bold text-slate-900">
                      {num}
                    </td>
                    <td className="px-2 py-4 text-center align-top text-[15px] font-medium text-slate-700 whitespace-nowrap">
                      {art.pub_year || '-'}
                      {art.pub_month ? `.${String(art.pub_month).padStart(2, '0')}` : ''}
                    </td>
                    <td className="px-3.5 py-4 align-top break-words">
                      <div className="mb-1.5">
                        <span
                          className={`inline-block rounded-md px-2 py-0.5 text-[14px] font-bold ${
                            artSource === 'Consensus'
                              ? 'bg-indigo-100 text-indigo-800'
                              : 'bg-blue-100 text-blue-800'
                          }`}
                        >
                          {artSource}
                        </span>
                      </div>
                      <div className="text-[15.5px] font-bold text-slate-900 leading-snug">
                        {art.title}
                      </div>
                      {art.title_ko && (
                        <div className="mt-1.5 text-[15px] font-semibold text-indigo-800 leading-snug">
                          {art.title_ko}
                        </div>
                      )}
                      <div className="mt-2 text-[14px] leading-snug text-slate-600">
                        {art.citation || `${art.journal} ${art.pub_year}`}
                      </div>
                      <div className="mt-1 text-[14px] text-slate-500">
                        {artSource} ID: {art.pmid}
                        {art.doi ? ` · DOI: ${art.doi}` : ''}
                      </div>
                    </td>
                    <td className="px-2 py-4 text-center align-top text-[14.5px] font-medium text-slate-800">
                      {art.study_type ? (
                        <span className="inline-block rounded-md bg-slate-100 px-2 py-1 text-[14px] font-semibold text-slate-700 break-keep">
                          {art.study_type}
                        </span>
                      ) : (
                        <span className="text-slate-400">-</span>
                      )}
                    </td>
                    <td className="px-4 py-4 align-top">
                      <div className="abstract-scroll max-h-[460px] overflow-y-auto rounded-xl border border-slate-200/90 bg-slate-50/75 px-4 py-3.5">
                        <div className="text-[17.5px] leading-[1.8] text-slate-900 whitespace-pre-line break-words">
                          {hasTranslation
                            ? art.abstract_ko
                            : hasOriginal
                              ? art.abstract
                              : '(초록 없음)'}
                        </div>
                        {hasTranslation && hasOriginal && (
                          <details className="mt-3.5 border-t border-slate-200 pt-2.5">
                            <summary className="cursor-pointer select-none text-[14.5px] font-semibold text-slate-600 hover:text-slate-900">
                              원문 초록/발췌문 펼치기
                            </summary>
                            <div className="mt-2 text-[16.5px] leading-[1.75] text-slate-700 whitespace-pre-line break-words">
                              {art.abstract}
                            </div>
                          </details>
                        )}
                      </div>
                    </td>
                    <td className="px-1.5 py-4 text-center align-top">
                      {art.pubmed_url && (
                        <a
                          href={art.pubmed_url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center justify-center gap-0.5 rounded-lg px-1.5 py-1 text-[14.5px] font-semibold text-blue-700 hover:bg-blue-50 hover:underline whitespace-nowrap"
                        >
                          보기 <ExternalLink className="h-3.5 w-3.5 shrink-0" />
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
        <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-6 py-8 text-center text-[16px] text-slate-600">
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
