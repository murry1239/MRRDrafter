import React, { useEffect, useRef, useState } from 'react';
import {
  X,
  Search,
  Database,
  CheckCircle2,
  AlertTriangle,
  Loader2,
  ChevronRight,
  Layers,
} from 'lucide-react';
import { api } from '../api/client';
import type {
  MedDRAHierarchyResponse,
  MedDRASearchItem,
  MedDRAStatusResponse,
} from '../types/case';

export interface MedDRABrowserModalProps {
  open: boolean;
  /** Target field label shown in modal header, e.g. "이상사례 (E.i.2.1)" */
  targetLabel?: string;
  /** Initial verbatim term (EN or KO) pre-populated into the search box */
  initialQuery?: string;
  /** Callback invoked when reviewer clicks [적용]. Omit for read-only lookup mode. */
  onSelect?: (item: MedDRASearchItem) => void;
  onClose: () => void;
}

export const MedDRABrowserModal: React.FC<MedDRABrowserModalProps> = ({
  open,
  targetLabel,
  initialQuery = '',
  onSelect,
  onClose,
}) => {
  const [status, setStatus] = useState<MedDRAStatusResponse | null>(null);
  const [selectedVersion, setSelectedVersion] = useState<string>('');
  const [query, setQuery] = useState<string>('');
  const [currentOnly, setCurrentOnly] = useState<boolean>(true);
  const [searching, setSearching] = useState<boolean>(false);
  const [results, setResults] = useState<MedDRASearchItem[]>([]);
  const [searchMessage, setSearchMessage] = useState<string | null>(null);

  const [activeItem, setActiveItem] = useState<MedDRASearchItem | null>(null);
  const [hierarchy, setHierarchy] = useState<MedDRAHierarchyResponse | null>(null);
  const [loadingHierarchy, setLoadingHierarchy] = useState<boolean>(false);

  const inputRef = useRef<HTMLInputElement | null>(null);

  // Load MedDRA DB status & initialize query whenever modal opens
  useEffect(() => {
    if (!open) return;
    const cleanInit = (initialQuery || '')
      .replace(/\[\[(.*?)\]\]/g, ' $1 ')
      .replace(/\s+/g, ' ')
      .trim();
    // If verbatim contains both Korean and English like "흉통 Chest pain", prefer English term if present, else full string
    const enMatch = (initialQuery || '').match(/\[\[(.*?)\]\]/);
    const startTerm = enMatch ? enMatch[1].trim() : cleanInit;

    setQuery(startTerm);
    setResults([]);
    setActiveItem(null);
    setHierarchy(null);
    setSearchMessage(null);

    let cancelled = false;
    api
      .getMedDRAStatus()
      .then((st) => {
        if (cancelled) return;
        setStatus(st);
        if (st.active_version) {
          setSelectedVersion(st.active_version);
        }
      })
      .catch(() => {
        if (cancelled) return;
        setStatus({
          available: false,
          db_path: 'data/meddra.db',
          active_version: null,
          languages: null,
          llt_count: 0,
          pt_count: 0,
          soc_count: 0,
          versions: [],
          message: 'MedDRA 상태 조회에 실패했습니다.',
        });
      });

    setTimeout(() => inputRef.current?.focus(), 60);
    return () => {
      cancelled = true;
    };
  }, [open, initialQuery]);

  // Debounced live search when query / version / currentOnly / status changes
  useEffect(() => {
    if (!open || !status?.available) return;
    const trimmed = query.trim();
    if (!trimmed) {
      setResults([]);
      setActiveItem(null);
      setHierarchy(null);
      setSearchMessage('한국어명, 영문명 또는 8자리 LLT/PT 코드를 입력하세요.');
      return;
    }

    let cancelled = false;
    const timer = setTimeout(async () => {
      setSearching(true);
      setSearchMessage(null);
      try {
        const res = await api.searchMedDRA({
          q: trimmed,
          version: selectedVersion || status.active_version || undefined,
          current_only: currentOnly,
          limit: 40,
        });
        if (cancelled) return;
        setResults(res.items || []);
        if (!res.items || res.items.length === 0) {
          setActiveItem(null);
          setHierarchy(null);
          setSearchMessage(res.message || `'${trimmed}'에 일치하는 MedDRA 용어가 없습니다.`);
        } else {
          setActiveItem(res.items[0]);
        }
      } catch (err) {
        if (cancelled) return;
        setResults([]);
        setSearchMessage(`검색 오류: ${(err as Error).message}`);
      } finally {
        if (!cancelled) setSearching(false);
      }
    }, 220);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [open, status?.available, status?.active_version, query, selectedVersion, currentOnly]);

  // Fetch full PT -> HLT -> HLGT -> SOC hierarchy whenever activeItem changes
  useEffect(() => {
    if (!open || !activeItem?.pt_code || !status?.available) {
      setHierarchy(null);
      return;
    }
    let cancelled = false;
    setLoadingHierarchy(true);
    api
      .getMedDRAHierarchy(activeItem.pt_code, activeItem.version || selectedVersion || undefined)
      .then((h) => {
        if (!cancelled) setHierarchy(h);
      })
      .catch(() => {
        if (!cancelled) setHierarchy(null);
      })
      .finally(() => {
        if (!cancelled) setLoadingHierarchy(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, activeItem?.pt_code, activeItem?.version, selectedVersion, status?.available]);

  if (!open) return null;

  const handleApply = (item: MedDRASearchItem) => {
    if (onSelect) {
      onSelect(item);
    }
    onClose();
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/55 p-4 backdrop-blur-[1px]"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="flex h-[88vh] w-full max-w-6xl flex-col overflow-hidden rounded-2xl bg-white shadow-2xl">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-slate-50 px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-600 text-white">
              <Database className="h-5 w-5" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-[19px] font-extrabold text-slate-900">
                  MedDRA 오프라인 용어 검색 및 코딩
                </h2>
                {targetLabel && (
                  <span className="rounded-md bg-indigo-100 px-2.5 py-0.5 text-[14px] font-bold text-indigo-800">
                    대상: {targetLabel}
                  </span>
                )}
                {status?.available ? (
                  <span className="rounded-full bg-emerald-100 px-3 py-0.5 text-[14px] font-bold text-emerald-800">
                    MedDRA {status.active_version} ({status.languages}) · LLT{' '}
                    {status.llt_count.toLocaleString()}건
                  </span>
                ) : (
                  <span className="rounded-full bg-amber-100 px-3 py-0.5 text-[14px] font-bold text-amber-900">
                    MedDRA DB 미적재
                  </span>
                )}
              </div>
              <p className="mt-0.5 text-[14px] text-slate-600">
                100% 오프라인 로컬 SQLite DB 검색 (외부 전송 없음 · 한국어명 / 영문명 / 8자리 코드 통합 검색)
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-2 text-slate-500 hover:bg-slate-200 hover:text-slate-900 cursor-pointer"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Missing DB Notice */}
        {status && !status.available ? (
          <div className="flex-1 overflow-y-auto p-8">
            <div className="mx-auto max-w-2xl rounded-2xl border border-amber-300 bg-amber-50 p-6 space-y-4">
              <div className="flex items-start gap-3">
                <AlertTriangle className="mt-0.5 h-6 w-6 shrink-0 text-amber-600" />
                <div>
                  <h3 className="text-[18px] font-bold text-amber-950">
                    MedDRA 로컬 DB가 아직 적재되지 않았습니다
                  </h3>
                  <p className="mt-1 text-[15px] text-amber-900">
                    {status.message}
                  </p>
                </div>
              </div>
              <div className="rounded-xl border border-amber-200 bg-white p-4 text-[14.5px] text-slate-800 space-y-2.5">
                <div className="font-bold text-slate-900">적용 방법 (택 1):</div>
                <div>
                  <strong>방법 1 (기존 DB 복사):</strong> 이미 생성된 <code>meddra.db</code> 파일을 아래 경로에 복사한 뒤 모달을 다시 여세요.
                  <pre className="mt-1 rounded-lg bg-slate-900 px-3 py-2 text-[13.5px] text-emerald-300 overflow-x-auto">
                    {status.db_path}
                  </pre>
                </div>
                <div>
                  <strong>방법 2 (공식 ASCII 파일로 직접 생성):</strong> 프로젝트 폴더에서 아래 명령을 실행하세요.
                  <pre className="mt-1 rounded-lg bg-slate-900 px-3 py-2 text-[13.5px] text-emerald-300 overflow-x-auto">
                    python scripts/load_meddra.py
                  </pre>
                </div>
              </div>
            </div>
          </div>
        ) : (
          <>
            {/* Search Controls Bar */}
            <div className="flex flex-wrap items-center gap-3 border-b border-slate-200 bg-white px-6 py-3.5">
              <div className="relative flex-1 min-w-[260px]">
                <Search className="pointer-events-none absolute left-3.5 top-1/2 h-5 w-5 -translate-y-1/2 text-slate-400" />
                <input
                  ref={inputRef}
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="예: 흉통, Chest pain, 두통, 10019211 (한국어 · 영문 · 8자리 코드)"
                  className="w-full rounded-xl border border-slate-300 bg-white py-2.5 pl-11 pr-10 text-[16.5px] text-slate-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200"
                />
                {query && (
                  <button
                    type="button"
                    onClick={() => setQuery('')}
                    className="absolute right-3 top-1/2 -translate-y-1/2 rounded p-1 text-slate-400 hover:text-slate-700 cursor-pointer"
                  >
                    <X className="h-4 w-4" />
                  </button>
                )}
              </div>

              {status && status.versions.length > 1 && (
                <select
                  value={selectedVersion}
                  onChange={(e) => setSelectedVersion(e.target.value)}
                  className="rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-[15px] font-semibold text-slate-800"
                >
                  {status.versions.map((v) => (
                    <option key={v.version} value={v.version}>
                      v{v.version} ({v.languages})
                    </option>
                  ))}
                </select>
              )}

              <label className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-[15px] font-semibold text-slate-800 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={currentOnly}
                  onChange={(e) => setCurrentOnly(e.target.checked)}
                  className="h-4.5 w-4.5 rounded border-slate-300 text-indigo-600"
                />
                Current LLT만 보기
              </label>

              {searching && (
                <span className="inline-flex items-center gap-1.5 text-[14.5px] font-semibold text-indigo-700">
                  <Loader2 className="h-4 w-4 animate-spin" /> 검색 중...
                </span>
              )}
            </div>

            {/* Split Body: Left Results (55%) / Right Full Hierarchy Detail (45%) */}
            <div className="grid flex-1 min-h-0 grid-cols-1 divide-y divide-slate-200 lg:grid-cols-12 lg:divide-x lg:divide-y-0">
              {/* Left: Search Results */}
              <div className="flex flex-col min-h-0 lg:col-span-7">
                <div className="flex items-center justify-between border-b border-slate-100 bg-slate-50/70 px-5 py-2 text-[14px] font-semibold text-slate-600">
                  <span>검색 결과 ({results.length}건)</span>
                  <span>정렬: 코드 일치 → 명칭 일치 → 접두사 → 부분 일치</span>
                </div>

                <div className="flex-1 overflow-y-auto divide-y divide-slate-100">
                  {results.length === 0 ? (
                    <div className="px-6 py-12 text-center text-[15.5px] text-slate-500">
                      {searching ? '검색 중입니다...' : searchMessage || '검색 결과가 없습니다.'}
                    </div>
                  ) : (
                    results.map((item) => {
                      const isSelected = activeItem?.llt_code === item.llt_code;
                      const isNonCurrent = item.llt_currency !== 'Y';
                      return (
                        <button
                          key={`${item.version}-${item.llt_code}`}
                          type="button"
                          onClick={() => setActiveItem(item)}
                          onDoubleClick={() => {
                            if (onSelect) handleApply(item);
                          }}
                          className={`w-full px-5 py-3.5 text-left transition cursor-pointer ${
                            isSelected
                              ? 'bg-indigo-50/90 ring-1 ring-inset ring-indigo-300'
                              : isNonCurrent
                                ? 'bg-slate-50/70 hover:bg-slate-100/80'
                                : 'bg-white hover:bg-slate-50'
                          }`}
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="rounded-md bg-slate-900 px-2 py-0.5 font-mono text-[14px] font-bold text-white">
                                {item.llt_code}
                              </span>
                              <span
                                className={`text-[16px] font-bold ${
                                  isNonCurrent ? 'text-slate-500 line-through' : 'text-slate-900'
                                }`}
                              >
                                {item.llt_name_en || item.llt_name_ko}
                              </span>
                              {item.llt_name_ko && item.llt_name_en && (
                                <span
                                  className={`text-[15.5px] font-semibold ${
                                    isNonCurrent ? 'text-slate-400' : 'text-indigo-800'
                                  }`}
                                >
                                  ({item.llt_name_ko})
                                </span>
                              )}
                            </div>

                            {isNonCurrent ? (
                              <span className="rounded-full bg-slate-200 px-2.5 py-0.5 text-[13px] font-bold text-slate-600">
                                Non-Current
                              </span>
                            ) : (
                              <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-[13px] font-bold text-emerald-800">
                                Current
                              </span>
                            )}
                          </div>

                          <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[14.5px] text-slate-600">
                            <span>
                              <strong className="text-slate-700">PT:</strong> {item.pt_name_en}
                              {item.pt_name_ko ? ` (${item.pt_name_ko})` : ''}{' '}
                              <span className="font-mono text-[13.5px] text-slate-500">[{item.pt_code}]</span>
                            </span>
                            {item.primary_soc_name_en && (
                              <span className="text-slate-500">
                                · <strong>SOC:</strong> {item.primary_soc_name_en}
                                {item.primary_soc_name_ko ? ` (${item.primary_soc_name_ko})` : ''}
                              </span>
                            )}
                          </div>
                        </button>
                      );
                    })
                  )}
                </div>
              </div>

              {/* Right: Hierarchy Detail */}
              <div className="flex flex-col min-h-0 bg-slate-50/50 lg:col-span-5">
                <div className="flex items-center gap-2 border-b border-slate-100 bg-slate-50 px-5 py-2 text-[14px] font-bold text-slate-700">
                  <Layers className="h-4 w-4 text-indigo-600" />
                  <span>선택 용어 상세 계층 (SOC → HLGT → HLT → PT → LLT)</span>
                </div>

                <div className="flex-1 overflow-y-auto p-5 space-y-4">
                  {!activeItem ? (
                    <div className="py-12 text-center text-[15px] text-slate-500">
                      좌측 검색 결과에서 항목을 클릭하면 전체 계층 구조를 확인할 수 있습니다.
                    </div>
                  ) : (
                    <>
                      {/* Selected LLT Summary Card */}
                      <div className="rounded-xl border border-indigo-200 bg-white p-4 space-y-2 shadow-2xs">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="text-[14px] font-bold uppercase tracking-wide text-indigo-700">
                            선택된 LLT (MedDRA v{activeItem.version})
                          </span>
                          <span className="rounded-md bg-indigo-600 px-2.5 py-0.5 font-mono text-[14px] font-bold text-white">
                            LLT {activeItem.llt_code}
                          </span>
                        </div>
                        <div className="text-[17px] font-extrabold text-slate-900">
                          {activeItem.llt_name_en}
                          {activeItem.llt_name_ko && (
                            <span className="ml-2 text-[16px] font-bold text-indigo-700">
                              / {activeItem.llt_name_ko}
                            </span>
                          )}
                        </div>
                        <div className="text-[15px] text-slate-700">
                          <strong>PT:</strong> {activeItem.pt_name_en}
                          {activeItem.pt_name_ko ? ` (${activeItem.pt_name_ko})` : ''}{' '}
                          <span className="font-mono text-[14px] text-slate-500">[{activeItem.pt_code}]</span>
                        </div>
                        <div className="text-[14.5px] text-slate-600">
                          <strong>Primary SOC:</strong> {activeItem.primary_soc_name_en || '-'}
                          {activeItem.primary_soc_name_ko ? ` (${activeItem.primary_soc_name_ko})` : ''}
                        </div>
                      </div>

                      {/* Hierarchy Paths */}
                      {loadingHierarchy ? (
                        <div className="flex items-center gap-2 py-6 text-[15px] text-slate-500">
                          <Loader2 className="h-4 w-4 animate-spin" /> 계층 구조 불러오는 중...
                        </div>
                      ) : hierarchy && hierarchy.paths.length > 0 ? (
                        <div className="space-y-3">
                          <div className="text-[14.5px] font-bold text-slate-800">
                            SOC 계층 경로 ({hierarchy.paths.length}건 · Primary / Secondary 구분)
                          </div>
                          {hierarchy.paths.map((p, idx) => {
                            const isPrimary = p.primary_soc_fg === 'Y';
                            return (
                              <div
                                key={`${p.soc_code}-${p.hlgt_code}-${p.hlt_code}-${idx}`}
                                className={`rounded-xl border p-3.5 text-[14.5px] space-y-1.5 ${
                                  isPrimary
                                    ? 'border-emerald-300 bg-emerald-50/60'
                                    : 'border-slate-200 bg-white'
                                }`}
                              >
                                <div className="flex items-center justify-between gap-2">
                                  <span
                                    className={`rounded-md px-2 py-0.5 text-[13px] font-bold ${
                                      isPrimary
                                        ? 'bg-emerald-600 text-white'
                                        : 'bg-slate-200 text-slate-700'
                                    }`}
                                  >
                                    {isPrimary ? 'Primary SOC' : 'Secondary SOC'}
                                  </span>
                                  <span className="font-mono text-[13px] text-slate-500">
                                    {p.soc_abbrev ? `${p.soc_abbrev} · ` : ''}SOC {p.soc_code}
                                  </span>
                                </div>
                                <div className="space-y-1 pt-1 text-slate-800">
                                  <div className="flex items-start gap-1.5">
                                    <span className="w-12 shrink-0 font-bold text-slate-500">SOC</span>
                                    <span className="font-semibold">
                                      {p.soc_name_en}
                                      {p.soc_name_ko ? ` (${p.soc_name_ko})` : ''}
                                    </span>
                                  </div>
                                  <div className="flex items-start gap-1.5 pl-2">
                                    <ChevronRight className="mt-1 h-3.5 w-3.5 shrink-0 text-slate-400" />
                                    <span className="w-12 shrink-0 font-bold text-slate-500">HLGT</span>
                                    <span>
                                      {p.hlgt_name_en}
                                      {p.hlgt_name_ko ? ` (${p.hlgt_name_ko})` : ''}
                                    </span>
                                  </div>
                                  <div className="flex items-start gap-1.5 pl-4">
                                    <ChevronRight className="mt-1 h-3.5 w-3.5 shrink-0 text-slate-400" />
                                    <span className="w-10 shrink-0 font-bold text-slate-500">HLT</span>
                                    <span>
                                      {p.hlt_name_en}
                                      {p.hlt_name_ko ? ` (${p.hlt_name_ko})` : ''}
                                    </span>
                                  </div>
                                  <div className="flex items-start gap-1.5 pl-6">
                                    <ChevronRight className="mt-1 h-3.5 w-3.5 shrink-0 text-slate-400" />
                                    <span className="w-8 shrink-0 font-bold text-indigo-700">PT</span>
                                    <span className="font-bold text-indigo-900">
                                      {p.pt_name_en}
                                      {p.pt_name_ko ? ` (${p.pt_name_ko})` : ''}
                                    </span>
                                  </div>
                                  <div className="flex items-start gap-1.5 pl-8">
                                    <ChevronRight className="mt-1 h-3.5 w-3.5 shrink-0 text-indigo-500" />
                                    <span className="w-8 shrink-0 font-bold text-emerald-700">LLT</span>
                                    <span className="font-bold text-emerald-900">
                                      {activeItem.llt_name_en}
                                      {activeItem.llt_name_ko ? ` (${activeItem.llt_name_ko})` : ''} [{activeItem.llt_code}]
                                    </span>
                                  </div>
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      ) : null}

                      {/* Sibling LLTs under the same PT */}
                      {hierarchy && hierarchy.llts.length > 0 && (
                        <div className="space-y-2">
                          <div className="text-[14px] font-bold text-slate-700">
                            동일 PT 하위 LLT 목록 ({hierarchy.llts.length}건)
                          </div>
                          <div className="flex flex-wrap gap-1.5 max-h-36 overflow-y-auto rounded-xl border border-slate-200 bg-white p-2.5">
                            {hierarchy.llts.slice(0, 40).map((l) => {
                              const isCur = l.llt_code === activeItem.llt_code;
                              return (
                                <button
                                  key={l.llt_code}
                                  type="button"
                                  onClick={() =>
                                    setActiveItem({
                                      ...activeItem,
                                      llt_code: l.llt_code,
                                      llt_name_en: l.llt_name_en,
                                      llt_name_ko: l.llt_name_ko,
                                      llt_currency: l.llt_currency,
                                    })
                                  }
                                  className={`rounded-lg border px-2.5 py-1 text-[13.5px] transition cursor-pointer ${
                                    isCur
                                      ? 'border-indigo-500 bg-indigo-600 font-bold text-white'
                                      : l.llt_currency !== 'Y'
                                        ? 'border-slate-200 bg-slate-100 text-slate-400 hover:bg-slate-200'
                                        : 'border-slate-200 bg-slate-50 text-slate-700 hover:border-indigo-300 hover:bg-indigo-50'
                                  }`}
                                >
                                  {l.llt_name_en}
                                  {l.llt_name_ko ? ` (${l.llt_name_ko})` : ''} · {l.llt_code}
                                </button>
                              );
                            })}
                          </div>
                        </div>
                      )}
                    </>
                  )}
                </div>
              </div>
            </div>
          </>
        )}

        {/* Footer */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 bg-slate-50 px-6 py-3.5">
          <div className="text-[14px] text-slate-600">
            {activeItem ? (
              <span>
                선택됨: <strong className="font-mono text-slate-900">{activeItem.llt_code}</strong>{' '}
                {activeItem.llt_name_en}
                {activeItem.llt_name_ko ? ` (${activeItem.llt_name_ko})` : ''} →{' '}
                <strong className="text-indigo-800">{activeItem.pt_name_en}</strong>
              </span>
            ) : (
              <span>항목을 선택하고 [적용]을 누르면 MedDRA 버전·LLT 코드·LLT/PT/SOC가 자동 반영됩니다.</span>
            )}
          </div>
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={onClose}
              className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-[15px] font-semibold text-slate-700 hover:bg-slate-100 cursor-pointer"
            >
              닫기
            </button>
            {onSelect && (
              <button
                type="button"
                disabled={!activeItem}
                onClick={() => activeItem && handleApply(activeItem)}
                className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-5 py-2 text-[15.5px] font-bold text-white shadow-xs hover:bg-indigo-700 disabled:opacity-40 cursor-pointer"
              >
                <CheckCircle2 className="h-4.5 w-4.5" />
                적용
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
