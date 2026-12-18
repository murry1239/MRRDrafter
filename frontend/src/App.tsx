import React, { useEffect, useRef, useState } from 'react';
import {
  FileText,
  Save,
  CheckCircle2,
  AlertCircle,
  Loader2,
  Pill,
  Activity,
  UserCheck,
  AlignLeft,
  Settings,
  Upload,
  FileSpreadsheet,
  ShieldCheck,
  Braces,
  FileCode2,
  Play,
  RefreshCw,
  Eye,
  EyeOff,
  Trash2,
  X,
  Database,
  ChevronRight,
  Maximize2,
  Minimize2,
} from 'lucide-react';
import { api } from './api/client';
import { handleDownloadClick } from './utils/download';
import type { CaseRecord, ExportValidationResult, SystemStatus } from './types/case';
import { IcsrValidityBanner } from './components/IcsrValidityBanner';
import { SourceTextDrawer } from './components/SourceTextDrawer';
import { AISettingsModal } from './components/AISettingsModal';
import { MedDRABrowserModal } from './components/MedDRABrowserModal';
import { CasePatientTab } from './components/tabs/CasePatientTab';
import { DrugsTab } from './components/tabs/DrugsTab';
import { EventsLabsTab } from './components/tabs/EventsLabsTab';
import { NarrativeTab } from './components/tabs/NarrativeTab';
import { Literature4MRRSection } from './components/Literature4MRRSection';
import { UserAssessmentSection } from './components/UserAssessmentSection';
import type { LiteratureSearchTerms } from './utils/literatureTerms';

type ParseSubTab = 'patient' | 'drugs' | 'events' | 'narrative' | 'json';

export default function App() {
  const [systemStatus, setSystemStatus] = useState<SystemStatus | null>(null);
  const [recentCases, setRecentCases] = useState<CaseRecord[]>([]);
  const [activeCase, setActiveCase] = useState<CaseRecord | null>(null);
  const [dirty, setDirty] = useState(false);
  const [parseTab, setParseTab] = useState<ParseSubTab>('patient');
  const [canvasExpanded, setCanvasExpanded] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [aiSettingsOpen, setAiSettingsOpen] = useState(false);
  const [meddraLookupOpen, setMeddraLookupOpen] = useState(false);

  const [busy, setBusy] = useState(false);
  const [busyMessage, setBusyMessage] = useState('');
  const [saving, setSaving] = useState(false);
  const [regeneratingNarr, setRegeneratingNarr] = useState(false);
  const [validation, setValidation] = useState<ExportValidationResult | null>(null);
  const [xmlPreview, setXmlPreview] = useState<string | null>(null);
  const [loadingXml, setLoadingXml] = useState(false);
  const [searchedLitTermsByCase, setSearchedLitTermsByCase] = useState<
    Record<string, LiteratureSearchTerms>
  >({});
  const [toast, setToast] = useState<{ type: 'success' | 'error'; text: string } | null>(null);

  const pdfInputRef = useRef<HTMLInputElement | null>(null);
  const excelInputRef = useRef<HTMLInputElement | null>(null);
  const canvasScrollRef = useRef<HTMLDivElement | null>(null);

  const showToast = (type: 'success' | 'error', text: string) => {
    setToast({ type, text });
    setTimeout(() => setToast(null), 4500);
  };

  const refreshSystemStatus = async () => {
    try {
      const status = await api.getSystemStatus();
      setSystemStatus(status);
    } catch {
      // ignore
    }
  };

  const refreshValidation = async (caseId: string) => {
    try {
      const res = await api.validateE2B(caseId);
      setValidation(res);
    } catch {
      // ignore transient
    }
  };

  const openCase = async (record: CaseRecord) => {
    setActiveCase(record);
    setDirty(false);
    setXmlPreview(null);
    await refreshValidation(record.case_id);
  };

  const loadInitial = async () => {
    try {
      const [status, cases] = await Promise.all([api.getSystemStatus(), api.listCases()]);
      setSystemStatus(status);
      setRecentCases(cases);
      if (cases.length > 0 && !activeCase) {
        await openCase(cases[0]);
      }
    } catch (err) {
      showToast('error', `백엔드 연결 실패: ${(err as Error).message}`);
    }
  };

  useEffect(() => {
    void loadInitial();
  }, []);

  const handleUploadPdf = async (file: File) => {
    setBusy(true);
    setBusyMessage('100% 로컬 Zero-AI 파이프라인: pdfplumber + Pydantic으로 PDF → JSON 파싱 중...');
    try {
      const created = await api.uploadPdf(file, false);
      setRecentCases((prev) => [created, ...prev.filter((c) => c.case_id !== created.case_id)]);
      await openCase(created);
      showToast('success', `${created.case_id} 로컬 PDF 파싱(Zero-AI)이 완료되었습니다.`);
    } catch (err) {
      showToast('error', `PDF 파싱 오류: ${(err as Error).message}`);
    } finally {
      setBusy(false);
      setBusyMessage('');
    }
  };

  const handleUploadExcel = async (file: File) => {
    setBusy(true);
    setBusyMessage('100% 로컬 Zero-AI 파이프라인: openpyxl + Pydantic으로 다건 SAE Excel → JSON 파싱 중...');
    try {
      const createdList = await api.uploadExcel(file);
      const createdIds = new Set(createdList.map((c) => c.case_id));
      setRecentCases((prev) => [...createdList, ...prev.filter((c) => !createdIds.has(c.case_id))]);
      if (createdList.length > 0) {
        await openCase(createdList[0]);
      }
      showToast(
        'success',
        `Excel 파일에서 총 ${createdList.length}건의 SAE 케이스를 로컬 파싱(Zero-AI)했습니다.`,
      );
    } catch (err) {
      showToast('error', `Excel 파싱 오류: ${(err as Error).message}`);
    } finally {
      setBusy(false);
      setBusyMessage('');
    }
  };

  const handleRunTestMode = async () => {
    setBusy(true);
    setBusyMessage('테스트 모드: 샘플 CDMS SAE PDF → 100% 로컬 Zero-AI JSON 파싱 중...');
    try {
      const created = await api.runTestMode(false);
      setRecentCases((prev) => [created, ...prev.filter((c) => c.case_id !== created.case_id)]);
      await openCase(created);
      showToast('success', `샘플 케이스 ${created.case_id} 로컬 파싱이 완료되었습니다.`);
    } catch (err) {
      showToast('error', `테스트 모드 오류: ${(err as Error).message}`);
    } finally {
      setBusy(false);
      setBusyMessage('');
    }
  };

  const handleCaseChange = (updated: CaseRecord) => {
    setActiveCase(updated);
    setDirty(true);
  };

  const handleCaseSyncedFromServer = (updated: CaseRecord) => {
    setActiveCase(updated);
    setDirty(false);
    setRecentCases((prev) => prev.map((c) => (c.case_id === updated.case_id ? updated : c)));
  };

  const handleSave = async (): Promise<CaseRecord | null> => {
    if (!activeCase) return null;
    setSaving(true);
    try {
      const saved = await api.updateCase(activeCase);
      handleCaseSyncedFromServer(saved);
      await refreshValidation(saved.case_id);
      if (xmlPreview !== null) {
        const xml = await api.fetchE2BXmlText(saved.case_id);
        setXmlPreview(xml);
      }
      showToast('success', '검토 수정사항이 저장되었습니다.');
      return saved;
    } catch (err) {
      showToast('error', `저장 실패: ${(err as Error).message}`);
      return null;
    } finally {
      setSaving(false);
    }
  };

  const handleRegenerateNarratives = async () => {
    if (!activeCase) return;
    if (dirty) {
      await handleSave();
    }
    setRegeneratingNarr(true);
    try {
      const updated = await api.regenerateNarratives(activeCase.case_id);
      handleCaseSyncedFromServer(updated);
      showToast('success', '로컬 E2B JSON 기반으로 영문/국문 Narrative가 갱신되었습니다 (Zero-AI).');
    } catch (err) {
      showToast('error', `Narrative 갱신 오류: ${(err as Error).message}`);
    } finally {
      setRegeneratingNarr(false);
    }
  };

  const handleApprove = async (reviewerName: string, reviewerNotes: string) => {
    if (!activeCase) return;
    setSaving(true);
    try {
      if (dirty) {
        await api.updateCase(activeCase);
      }
      const approved = await api.approveCase(activeCase.case_id, reviewerName, reviewerNotes);
      handleCaseSyncedFromServer(approved);
      await refreshValidation(approved.case_id);
      showToast('success', '검토 승인이 완료되었습니다. E2B(R3) XML 및 MRR(.docx)을 내려받으세요.');
    } catch (err) {
      showToast('error', `승인 오류: ${(err as Error).message}`);
    } finally {
      setSaving(false);
    }
  };

  const handleToggleXmlPreview = async () => {
    if (!activeCase) return;
    if (xmlPreview !== null) {
      setXmlPreview(null);
      return;
    }
    if (dirty) {
      await handleSave();
    }
    setLoadingXml(true);
    try {
      const xml = await api.fetchE2BXmlText(activeCase.case_id);
      setXmlPreview(xml);
    } catch (err) {
      showToast('error', `XML 미리보기 실패: ${(err as Error).message}`);
    } finally {
      setLoadingXml(false);
    }
  };

  const handleDeleteCase = async (target: CaseRecord) => {
    const label = target.source_document.batch_label || target.case_id;
    if (
      !window.confirm(
        `케이스 [${label}]을(를) 삭제하시겠습니까?\n(로컬에 저장된 케이스 JSON 및 업로드 원본 파일도 함께 삭제됩니다.)`,
      )
    ) {
      return;
    }
    try {
      await api.deleteCase(target.case_id);
      const remaining = recentCases.filter((c) => c.case_id !== target.case_id);
      setRecentCases(remaining);
      setSearchedLitTermsByCase((prev) => {
        if (!(target.case_id in prev)) return prev;
        const next = { ...prev };
        delete next[target.case_id];
        return next;
      });
      if (activeCase?.case_id === target.case_id) {
        if (remaining.length > 0) {
          await openCase(remaining[0]);
        } else {
          setActiveCase(null);
          setValidation(null);
          setXmlPreview(null);
          setDirty(false);
        }
      }
      showToast('success', `케이스 [${label}]이(가) 삭제되었습니다.`);
    } catch (err) {
      showToast('error', `케이스 삭제 실패: ${(err as Error).message}`);
    }
  };

  const handleDeleteAllCases = async () => {
    if (recentCases.length === 0) return;
    if (
      !window.confirm(
        `저장된 모든 SAE 케이스(${recentCases.length}건)와 업로드 원본 파일을 삭제하시겠습니까?\n(AI API 키 설정은 유지됩니다.)`,
      )
    ) {
      return;
    }
    try {
      const res = await api.deleteAllCases();
      setRecentCases([]);
      setActiveCase(null);
      setSearchedLitTermsByCase({});
      setValidation(null);
      setXmlPreview(null);
      setDirty(false);
      showToast('success', `총 ${res.deleted_count}건의 SAE 케이스를 모두 삭제했습니다.`);
    } catch (err) {
      showToast('error', `전체 삭제 실패: ${(err as Error).message}`);
    }
  };

  const scrollToStep = (id: string) => {
    document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const parseSubTabs: {
    key: ParseSubTab;
    label: string;
    badge?: string;
    icon: React.ReactNode;
  }[] = [
    {
      key: 'patient',
      label: '기본 / 보고자 / 환자',
      badge: activeCase ? `병력 ${activeCase.e2b.patient.d_7_1_r_medical_history.length}` : undefined,
      icon: <UserCheck className="h-4 w-4 shrink-0" />,
    },
    {
      key: 'drugs',
      label: '의심·병용약물 (G.k)',
      badge: activeCase ? `${activeCase.e2b.drugs.length}건` : undefined,
      icon: <Pill className="h-4 w-4 shrink-0" />,
    },
    {
      key: 'events',
      label: '이상사례 · MedDRA · 검사',
      badge: activeCase
        ? `AE ${activeCase.e2b.reactions.length} · 검사 ${activeCase.e2b.tests_and_procedures.length}`
        : undefined,
      icon: <Activity className="h-4 w-4 shrink-0" />,
    },
    {
      key: 'narrative',
      label: 'EN / KO Narrative',
      badge: 'Ollama',
      icon: <AlignLeft className="h-4 w-4 shrink-0" />,
    },
    {
      key: 'json',
      label: 'Pydantic JSON 원문',
      badge: 'JSON',
      icon: <Braces className="h-4 w-4 shrink-0" />,
    },
  ];

  const handleSelectParseTab = (nextKey: ParseSubTab) => {
    setParseTab(nextKey);
    canvasScrollRef.current?.scrollTo({ top: 0, behavior: 'smooth' });
  };

  const activeParseTabIndex = parseSubTabs.findIndex((t) => t.key === parseTab);
  const activeParseTabMeta = parseSubTabs[activeParseTabIndex] || parseSubTabs[0];

  return (
    <div className="min-h-screen bg-slate-50 pb-20 text-[16.5px] leading-relaxed text-slate-900">
      {/* Sticky Unified Top Header */}
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur-xs shadow-2xs">
        <div className="mx-auto max-w-[1600px] px-5 py-3 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-3 min-w-0">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-slate-900 text-[15px] font-extrabold text-white">
                MR
              </div>
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[19px] font-extrabold text-slate-900 leading-tight">
                    MRRDrafter 0.2
                  </span>
                  <span className="rounded-full bg-emerald-50 px-3 py-0.5 text-[14px] font-bold text-emerald-800 ring-1 ring-emerald-200">
                    🔒 100% Zero-AI · Zero-PII 로컬 파싱
                  </span>
                </div>
                <div className="mt-0.5 truncate text-[14.5px] text-slate-600">
                  {activeCase
                    ? `${activeCase.case_id} · ${activeCase.source_document.batch_label || activeCase.source_document.filename}`
                    : '단일 화면 1~5단계 통합 워크플로우 (외부 AI는 문헌 검색·번역·문헌 분석에만 사용)'}
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                onClick={() => setMeddraLookupOpen(true)}
                className={`inline-flex items-center gap-2 rounded-full px-3.5 py-2 text-[14.5px] font-semibold transition cursor-pointer ${
                  systemStatus?.meddra_available
                    ? 'bg-emerald-50 text-emerald-900 ring-1 ring-emerald-200 hover:bg-emerald-100'
                    : 'bg-amber-50 text-amber-900 ring-1 ring-amber-200 hover:bg-amber-100'
                }`}
                title={
                  systemStatus?.meddra_message ||
                  '오프라인 로컬 MedDRA DB 상태 확인 및 용어 검색'
                }
              >
                <Database className="h-4 w-4" />
                {systemStatus?.meddra_available
                  ? `MedDRA ${systemStatus.meddra_active_version || '29.1'}`
                  : 'MedDRA DB 미적재'}
              </button>

              <button
                type="button"
                onClick={() => setAiSettingsOpen(true)}
                className={`inline-flex items-center gap-2 rounded-full px-3.5 py-2 text-[14.5px] font-semibold transition cursor-pointer ${
                  systemStatus?.has_active_api_key
                    ? 'bg-indigo-50 text-indigo-800 ring-1 ring-indigo-200 hover:bg-indigo-100'
                    : 'bg-amber-50 text-amber-900 ring-1 ring-amber-200 hover:bg-amber-100'
                }`}
                title="4단계 문헌 번역 및 5단계 [문헌조사] 외부 AI(Zero-PII) 설정"
              >
                <Settings className="h-4 w-4" />
                {systemStatus?.has_active_api_key
                  ? `문헌 AI: ${systemStatus.configured_llm_provider}`
                  : '문헌검색기 AI 설정'}
              </button>

              {activeCase && (
                <>
                  <button
                    type="button"
                    onClick={() => setDrawerOpen(true)}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-[15px] font-semibold text-slate-800 hover:bg-slate-50 cursor-pointer"
                  >
                    <FileText className="h-4 w-4 text-blue-600" />
                    원문 대조
                  </button>
                  <button
                    type="button"
                    disabled={saving}
                    onClick={() => void handleSave()}
                    className={`inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-[15px] font-bold text-white transition cursor-pointer ${
                      dirty ? 'bg-blue-600 hover:bg-blue-700' : 'bg-slate-800 hover:bg-slate-900'
                    } disabled:opacity-50`}
                  >
                    {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
                    {dirty ? '수정사항 저장*' : '저장됨'}
                  </button>
                </>
              )}
            </div>
          </div>

          {/* Step Jump Bar — Clean second row so enlarged 14.5px pills never crowd or clip */}
          <nav className="flex flex-wrap items-center gap-1.5 border-t border-slate-100 pt-2 text-[14.5px] font-semibold text-slate-700">
            <button
              type="button"
              onClick={() => scrollToStep('step-1')}
              className="rounded-lg bg-slate-100 px-3 py-1.5 hover:bg-slate-200 hover:text-slate-950 cursor-pointer"
            >
              1. 업로드
            </button>
            <button
              type="button"
              onClick={() => scrollToStep('step-2')}
              className="rounded-lg bg-slate-100 px-3 py-1.5 hover:bg-slate-200 hover:text-slate-950 cursor-pointer"
            >
              2. 로컬 JSON 및 수정
            </button>
            <button
              type="button"
              onClick={() => scrollToStep('step-3')}
              className="rounded-lg bg-slate-100 px-3 py-1.5 hover:bg-slate-200 hover:text-blue-800 cursor-pointer"
            >
              3. E2B XML
            </button>
            <button
              type="button"
              onClick={() => scrollToStep('step-4')}
              className="rounded-lg bg-indigo-50 px-3 py-1.5 text-indigo-800 hover:bg-indigo-100 cursor-pointer"
            >
              4. 문헌검색기4MRR
            </button>
            <button
              type="button"
              onClick={() => scrollToStep('step-5')}
              className="rounded-lg bg-emerald-50 px-3 py-1.5 text-emerald-800 hover:bg-emerald-100 cursor-pointer"
            >
              5. 인과성·예측성
            </button>
          </nav>
        </div>
      </header>

      {/* Toast */}
      {toast && (
        <div className="fixed bottom-6 right-6 z-50">
          <div
            className={`flex items-center gap-2.5 rounded-xl px-5 py-3.5 text-[15.5px] font-semibold shadow-xl ${
              toast.type === 'success' ? 'bg-emerald-900 text-white' : 'bg-rose-900 text-white'
            }`}
          >
            {toast.type === 'success' ? (
              <CheckCircle2 className="h-5 w-5 text-emerald-300" />
            ) : (
              <AlertCircle className="h-5 w-5 text-rose-300" />
            )}
            <span>{toast.text}</span>
          </div>
        </div>
      )}

      {/* Single-Screen Vertical 1~5 Workspace */}
      <main className="mx-auto max-w-[1600px] px-5 py-6 space-y-7">
        {/* ================= STEP 1: PDF (Default) + Multi-SAE Excel Upload ================= */}
        <section
          id="step-1"
          className="scroll-mt-32 rounded-2xl border border-slate-200 bg-white p-6 shadow-2xs space-y-5"
        >
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <div className="flex items-center gap-2.5">
                <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-slate-900 text-[15px] font-bold text-white">
                  1
                </span>
                <h2 className="text-[21px] font-bold text-slate-900 leading-snug">
                  1. SAE Report 입력 파일 업로드 (PDF 기본 · 다건 Excel 지원)
                </h2>
              </div>
              <p className="mt-1.5 text-[15.5px] text-slate-600">
                모든 과제에서 제공되는 <strong>PDF 분석이 기본</strong>이며, CDMS 다건 SAE 데이터셋 Excel(<code>.xlsx</code>)도 지원합니다.
                업로드 즉시 <strong>100% 로컬 Python(pdfplumber / openpyxl + Pydantic)</strong>으로 외부 전송 없이 JSON 변환됩니다.
              </p>
            </div>
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleRunTestMode()}
              className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-slate-50 px-4 py-2.5 text-[15px] font-semibold text-slate-800 hover:bg-slate-100 disabled:opacity-50 cursor-pointer"
            >
              <Play className="h-4 w-4 text-blue-600" />
              샘플 PDF 테스트 모드
            </button>
          </div>

          {busy && (
            <div className="flex items-center gap-2.5 rounded-xl border border-blue-200 bg-blue-50 px-4 py-3.5 text-[15.5px] font-semibold text-blue-950">
              <Loader2 className="h-5 w-5 animate-spin text-blue-600" />
              <span>{busyMessage}</span>
            </div>
          )}

          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {/* PDF Upload (Primary/Default) */}
            <div
              onClick={() => !busy && pdfInputRef.current?.click()}
              className="flex cursor-pointer items-center gap-4 rounded-xl border-2 border-dashed border-blue-300 bg-blue-50/40 p-5 transition hover:border-blue-500 hover:bg-blue-50"
            >
              <input
                ref={pdfInputRef}
                type="file"
                accept=".pdf"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) void handleUploadPdf(f);
                  e.target.value = '';
                }}
              />
              <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-blue-600 text-white">
                <Upload className="h-6 w-6" />
              </div>
              <div>
                <div className="flex flex-wrap items-center gap-2 text-[17px] font-bold text-slate-900">
                  SAE Report PDF 업로드
                  <span className="rounded-md bg-blue-600 px-2 py-0.5 text-[14px] font-bold text-white">기본</span>
                </div>
                <div className="mt-1 text-[15px] text-slate-600">
                  단건 CDMS SAE PDF → pdfplumber + 취소선/삭제행 자동 제외 → Pydantic JSON
                </div>
              </div>
            </div>

            {/* Excel Multi-SAE Upload */}
            <div
              onClick={() => !busy && excelInputRef.current?.click()}
              className="flex cursor-pointer items-center gap-4 rounded-xl border-2 border-dashed border-emerald-300 bg-emerald-50/40 p-5 transition hover:border-emerald-500 hover:bg-emerald-50"
            >
              <input
                ref={excelInputRef}
                type="file"
                accept=".xlsx,.xlsm"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) void handleUploadExcel(f);
                  e.target.value = '';
                }}
              />
              <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-emerald-600 text-white">
                <FileSpreadsheet className="h-6 w-6" />
              </div>
              <div>
                <div className="flex flex-wrap items-center gap-2 text-[17px] font-bold text-slate-900">
                  CDMS SAE Excel 데이터셋 업로드
                  <span className="rounded-md bg-emerald-100 px-2 py-0.5 text-[14px] font-bold text-emerald-800">
                    다건 SAE 일괄 파싱
                  </span>
                </div>
                <div className="mt-1 text-[15px] text-slate-600">
                  SAE_PI/RI/SI/AE/IP/CM/LB/MH/NC 시트 기준 · 여러 SAE 케이스를 한 번에 로컬 JSON 변환
                </div>
              </div>
            </div>
          </div>

          {/* Loaded Cases Selector (with per-case X delete & bulk Delete All) */}
          {recentCases.length > 0 && (
            <div className="border-t border-slate-200 pt-4">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-[15.5px] font-bold text-slate-800">
                <div className="flex flex-wrap items-center gap-2">
                  <span>작업 중인 SAE 케이스 선택 ({recentCases.length}건)</span>
                  <span className="text-[14.5px] font-normal text-slate-500">
                    · 케이스 클릭으로 전환, × 버튼으로 개별 삭제
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => void handleDeleteAllCases()}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-1.5 text-[14.5px] font-semibold text-rose-700 hover:bg-rose-100 transition cursor-pointer"
                >
                  <Trash2 className="h-4 w-4" />
                  전체 삭제 ({recentCases.length}건)
                </button>
              </div>
              <div className="abstract-scroll flex flex-wrap gap-2.5 max-h-48 overflow-y-auto pr-1">
                {recentCases.map((c) => {
                  const isActive = activeCase?.case_id === c.case_id;
                  const rx = c.e2b.reactions[0];
                  const isExcel = c.source_document.source_format === 'excel';
                  return (
                    <div
                      key={c.case_id}
                      className={`inline-flex items-center rounded-xl border text-[15px] transition ${
                        isActive
                          ? 'border-slate-900 bg-slate-900 text-white shadow-xs'
                          : 'border-slate-200 bg-slate-50 text-slate-800 hover:bg-slate-100'
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => void openCase(c)}
                        className="inline-flex items-center gap-2 px-3.5 py-2 text-left cursor-pointer"
                      >
                        <span
                          className={`rounded-md px-2 py-0.5 text-[14px] font-bold uppercase ${
                            isExcel
                              ? isActive
                                ? 'bg-emerald-500 text-white'
                                : 'bg-emerald-100 text-emerald-800'
                              : isActive
                                ? 'bg-blue-500 text-white'
                                : 'bg-blue-100 text-blue-800'
                          }`}
                        >
                          {isExcel ? 'XLSX' : 'PDF'}
                        </span>
                        <span className="font-semibold">
                          {c.source_document.batch_label ||
                            `${c.e2b.study.subject_id || c.case_id} · ${rx?.term_en || rx?.e_i_1_1a_verbatim_term || c.source_document.filename}`}
                        </span>
                        {c.review_metadata.approved_for_export && (
                          <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                        )}
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleDeleteCase(c)}
                        title="이 케이스 삭제"
                        className={`mr-1.5 rounded-lg p-1.5 transition cursor-pointer ${
                          isActive
                            ? 'text-slate-300 hover:bg-slate-700 hover:text-rose-300'
                            : 'text-slate-400 hover:bg-rose-100 hover:text-rose-700'
                        }`}
                      >
                        <X className="h-4 w-4" />
                      </button>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </section>

        {!activeCase ? (
          <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-12 text-center text-[17px] text-slate-600">
            위 <strong className="text-slate-900">Step 1</strong>에서 SAE PDF 또는 Excel 파일을 업로드하거나{' '}
            <strong className="text-slate-900">샘플 PDF 테스트 모드</strong>를 실행하면,
            이 화면 아래에 <strong className="text-slate-900">Step 2~5 전체 작업 영역</strong>이 바로 펼쳐집니다.
          </div>
        ) : (
          <>
            {/* ================= STEP 2: Zero-AI Local JSON Parsing & Review ================= */}
            <section
              id="step-2"
              className="scroll-mt-32 rounded-2xl border border-slate-200 bg-white p-6 shadow-2xs space-y-5"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2.5">
                    <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-slate-900 text-[15px] font-bold text-white">
                      2
                    </span>
                    <h2 className="text-[21px] font-bold text-slate-900 leading-snug">
                      2. 100% Zero-AI · Zero-PII 로컬 파싱 결과 (Pydantic JSON 검토 및 수정)
                    </h2>
                  </div>
                  <p className="mt-1.5 text-[15px] text-slate-600">
                    파싱 엔진: <code>{activeCase.source_document.llm_model_used || 'python-pdfplumber-pydantic'}</code> ·
                    외부 AI API 호출 없음 (환자 개인정보 100% 로컬 처리)
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <a
                    href={api.caseJsonUrl(activeCase.case_id)}
                    onClick={(e) => handleDownloadClick(e, api.caseJsonUrl(activeCase.case_id), showToast)}
                    className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-[15px] font-semibold text-slate-800 hover:bg-slate-50"
                  >
                    <Braces className="h-4 w-4 text-slate-600" />
                    JSON 다운로드
                  </a>
                </div>
              </div>

              <IcsrValidityBanner caseRecord={activeCase} />

              {/* Left-Pinned 5-Tab Navigation + Connected Compact Scrollable Canvas */}
              <div className="flex flex-col lg:flex-row items-stretch">
                {/* Left Fixed / Sticky Vertical Tab Rail */}
                <aside
                  aria-label="파싱 항목 탐색"
                  className="lg:w-[272px] shrink-0 lg:sticky lg:top-[132px] lg:self-start flex flex-row lg:flex-col gap-1.5 overflow-x-auto lg:overflow-visible pb-2 lg:pb-0 z-10"
                >
                  {parseSubTabs.map((t, idx) => {
                    const isActive = parseTab === t.key;
                    return (
                      <button
                        key={t.key}
                        type="button"
                        onClick={() => handleSelectParseTab(t.key)}
                        className={`group relative flex items-center justify-between gap-2 text-left transition cursor-pointer shrink-0 lg:shrink px-3.5 py-3 text-[14.5px] ${
                          isActive
                            ? 'bg-white text-slate-950 font-bold border-2 border-slate-900 rounded-xl lg:rounded-l-xl lg:rounded-r-none lg:border-r-0 lg:-mr-[2px] shadow-2xs'
                            : 'bg-slate-100/85 text-slate-700 font-semibold border border-slate-200 rounded-xl lg:mr-2 hover:bg-slate-200/75 hover:text-slate-950'
                        }`}
                      >
                        {isActive && (
                          <span
                            aria-hidden="true"
                            className="hidden lg:block absolute left-0 top-2 bottom-2 w-1 rounded-r-full bg-blue-600"
                          />
                        )}
                        <span className="flex items-center gap-2 min-w-0">
                          <span
                            className={`inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-md text-[12px] font-bold ${
                              isActive
                                ? 'bg-slate-900 text-white'
                                : 'bg-white text-slate-600 ring-1 ring-slate-200'
                            }`}
                          >
                            {idx + 1}
                          </span>
                          <span className={isActive ? 'text-blue-700' : 'text-slate-500'}>
                            {t.icon}
                          </span>
                          <span className="truncate">{t.label}</span>
                        </span>
                        <span className="flex items-center gap-1 shrink-0">
                          {t.badge && (
                            <span
                              className={`rounded-full px-2 py-0.5 text-[11.5px] font-semibold ${
                                isActive
                                  ? 'bg-blue-50 text-blue-800 ring-1 ring-blue-200'
                                  : 'bg-white/90 text-slate-600 ring-1 ring-slate-200/80'
                              }`}
                            >
                              {t.badge}
                            </span>
                          )}
                          {isActive && (
                            <ChevronRight className="hidden lg:block h-4 w-4 text-slate-900 shrink-0" />
                          )}
                        </span>
                      </button>
                    );
                  })}

                  {/* Quick Prev / Next Item Controls pinned inside Left Rail */}
                  <div className="hidden lg:flex items-center gap-1.5 pt-2 mr-2">
                    <button
                      type="button"
                      disabled={activeParseTabIndex <= 0}
                      onClick={() =>
                        activeParseTabIndex > 0 &&
                        handleSelectParseTab(parseSubTabs[activeParseTabIndex - 1].key)
                      }
                      className="flex-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-[13px] font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-40 cursor-pointer"
                    >
                      ← 이전 항목
                    </button>
                    <button
                      type="button"
                      disabled={activeParseTabIndex >= parseSubTabs.length - 1}
                      onClick={() =>
                        activeParseTabIndex < parseSubTabs.length - 1 &&
                        handleSelectParseTab(parseSubTabs[activeParseTabIndex + 1].key)
                      }
                      className="flex-1 rounded-lg bg-slate-900 px-2.5 py-1.5 text-[13px] font-semibold text-white hover:bg-slate-800 disabled:opacity-40 cursor-pointer"
                    >
                      다음 항목 →
                    </button>
                  </div>
                </aside>

                {/* Right Connected Compact Canvas */}
                <div className="flex-1 min-w-0 rounded-2xl lg:rounded-tl-none border-2 border-slate-900 bg-white shadow-xs flex flex-col overflow-hidden">
                  {/* Compact Canvas Header */}
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50/90 px-4 py-2.5">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="text-blue-700">{activeParseTabMeta.icon}</span>
                      <span className="text-[15.5px] font-bold text-slate-900 truncate">
                        {activeParseTabMeta.label}
                      </span>
                      {activeParseTabMeta.badge && (
                        <span className="rounded-full bg-white px-2.5 py-0.5 text-[12.5px] font-semibold text-slate-700 ring-1 ring-slate-200">
                          {activeParseTabMeta.badge}
                        </span>
                      )}
                    </div>

                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => setCanvasExpanded((v) => !v)}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-[13px] font-semibold text-slate-700 hover:bg-slate-100 cursor-pointer"
                        title={
                          canvasExpanded
                            ? '캔버스 높이를 고정(스크롤) 모드로 축소합니다.'
                            : '캔버스 내부 스크롤을 해제해 전체 내용을 펼칩니다.'
                        }
                      >
                        {canvasExpanded ? (
                          <>
                            <Minimize2 className="h-3.5 w-3.5" />
                            컴팩트 캔버스
                          </>
                        ) : (
                          <>
                            <Maximize2 className="h-3.5 w-3.5" />
                            전체 펼치기
                          </>
                        )}
                      </button>
                    </div>
                  </div>

                  {/* Scrollable Connected Canvas Body */}
                  <div
                    ref={canvasScrollRef}
                    className={`p-4 sm:p-5 bg-white ${
                      canvasExpanded
                        ? 'overflow-visible'
                        : 'abstract-scroll h-[620px] max-h-[68vh] overflow-y-auto'
                    }`}
                  >
                    {parseTab === 'patient' && (
                      <CasePatientTab caseRecord={activeCase} onChange={handleCaseChange} />
                    )}
                    {parseTab === 'drugs' && (
                      <DrugsTab caseRecord={activeCase} onChange={handleCaseChange} />
                    )}
                    {parseTab === 'events' && (
                      <EventsLabsTab caseRecord={activeCase} onChange={handleCaseChange} />
                    )}
                    {parseTab === 'narrative' && (
                      <NarrativeTab
                        caseRecord={activeCase}
                        dirty={dirty}
                        regenerating={regeneratingNarr}
                        onChange={handleCaseChange}
                        onCaseSynced={(saved) => {
                          handleCaseSyncedFromServer(saved);
                          void refreshValidation(saved.case_id);
                        }}
                        onSaveCaseIfDirty={handleSave}
                        onRegenerate={handleRegenerateNarratives}
                        onToast={showToast}
                      />
                    )}
                    {parseTab === 'json' && (
                      <div className="abstract-scroll rounded-xl border border-slate-200 bg-slate-950 p-5 text-emerald-300 overflow-x-auto max-h-[540px] overflow-y-auto">
                        <pre className="font-mono text-[14px] leading-relaxed">
                          {JSON.stringify(activeCase.e2b, null, 2)}
                        </pre>
                      </div>
                    )}
                  </div>
                </div>
              </div>
            </section>

            {/* ================= STEP 3: JSON -> E2B(R3) XML ================= */}
            <section
              id="step-3"
              className="scroll-mt-32 rounded-2xl border border-slate-200 bg-white p-6 shadow-2xs space-y-5"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2.5">
                    <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-blue-700 text-[15px] font-bold text-white">
                      3
                    </span>
                    <h2 className="text-[21px] font-bold text-slate-900 leading-snug">
                      3. E2B XML (JSON → ICH E2B(R3) XML 검증 및 작성)
                    </h2>
                  </div>
                  <p className="mt-1.5 text-[15px] text-slate-600">
                    Step 2에서 확정된 Pydantic JSON으로부터 HL7 v3 ICSR (<code>MCCI_IN200100UV01</code> / <code>PORR_IN049016UV</code>) XML을 100% 로컬로 생성합니다.
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-2.5">
                  <button
                    type="button"
                    onClick={() => void refreshValidation(activeCase.case_id)}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-[15px] font-semibold text-slate-800 hover:bg-slate-50 cursor-pointer"
                  >
                    <RefreshCw className="h-4 w-4" />
                    재검증
                  </button>
                  <button
                    type="button"
                    disabled={loadingXml}
                    onClick={() => void handleToggleXmlPreview()}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-blue-300 bg-blue-50 px-4 py-2.5 text-[15px] font-semibold text-blue-800 hover:bg-blue-100 cursor-pointer"
                  >
                    {loadingXml ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : xmlPreview !== null ? (
                      <EyeOff className="h-4 w-4" />
                    ) : (
                      <Eye className="h-4 w-4" />
                    )}
                    {xmlPreview !== null ? 'XML 미리보기 닫기' : 'XML 미리보기'}
                  </button>
                  <a
                    href={api.e2bXmlUrl(activeCase.case_id)}
                    onClick={(e) => handleDownloadClick(e, api.e2bXmlUrl(activeCase.case_id), showToast)}
                    className="inline-flex items-center gap-2 rounded-xl bg-blue-700 px-5 py-2.5 text-[15.5px] font-bold text-white hover:bg-blue-800"
                  >
                    <FileCode2 className="h-5 w-5" />
                    E2B(R3) XML 다운로드
                  </a>
                </div>
              </div>

              {validation && (
                <div
                  className={`rounded-xl border px-5 py-4 text-[15.5px] ${
                    validation.is_valid_for_e2b
                      ? 'border-emerald-200 bg-emerald-50/60 text-emerald-950'
                      : 'border-rose-200 bg-rose-50 text-rose-950'
                  }`}
                >
                  <div className="flex items-center gap-2 font-bold">
                    <ShieldCheck className="h-5 w-5" />
                    {validation.is_valid_for_e2b
                      ? `E2B(R3) 필수 구조 검증 통과 (오류 0건 · 참고/경고 ${validation.warning_count}건)`
                      : `E2B(R3) 오류 ${validation.error_count}건 · 경고 ${validation.warning_count}건`}
                  </div>
                  {validation.issues.length > 0 && (
                    <ul className="mt-2.5 space-y-1.5 text-[14.5px]">
                      {validation.issues.map((iss, i) => (
                        <li key={i}>
                          <span className="font-mono font-semibold">[{iss.code}]</span> {iss.message}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}

              {xmlPreview !== null && (
                <div className="abstract-scroll rounded-xl border border-slate-200 bg-slate-950 p-5 text-sky-200 overflow-x-auto max-h-[480px] overflow-y-auto">
                  <pre className="font-mono text-[14.5px] leading-relaxed">{xmlPreview}</pre>
                </div>
              )}
            </section>

            {/* ================= STEP 4: 문헌검색기4MRR (ONLY AI) + Excel + Number Selection ================= */}
            <section
              id="step-4"
              className="scroll-mt-32 rounded-2xl border border-indigo-200 bg-white p-6 shadow-2xs space-y-5"
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <div className="flex flex-wrap items-center gap-2.5">
                    <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-indigo-600 text-[15px] font-bold text-white">
                      4
                    </span>
                    <h2 className="text-[21px] font-bold text-slate-900 leading-snug">
                      4. 문헌검색기4MRR ([의심약물명 + 이상사례명]) · Excel 검토 및 선택 번호 입력
                    </h2>
                    <span className="rounded-full bg-indigo-100 px-3 py-0.5 text-[14px] font-bold text-indigo-800">
                      외부 AI 사용 구간(Zero-PII)
                    </span>
                  </div>
                  <p className="mt-1.5 text-[15px] text-slate-600">
                    LTR-ID(<code>문헌검색기4MRR</code> 브랜치)와 동일한 방식으로 문헌을 검색·번역하고 Excel로 출력합니다.
                    엑셀 검토 후 채택할 문헌의 <strong>번호(n개)</strong>를 입력해 주세요.
                  </p>
                </div>
              </div>

              <Literature4MRRSection
                caseRecord={activeCase}
                systemStatus={systemStatus}
                dirty={dirty}
                onCaseUpdated={handleCaseSyncedFromServer}
                onSearchExecuted={(terms) =>
                  setSearchedLitTermsByCase((prev) => ({
                    ...prev,
                    [activeCase.case_id]: terms,
                  }))
                }
                onSaveCaseIfDirty={handleSave}
                onOpenAISettings={() => setAiSettingsOpen(true)}
                onRefreshSystemStatus={refreshSystemStatus}
                onToast={showToast}
              />
            </section>

            {/* ================= STEP 5: User Causality & Expectedness Judgment + Final Exports ================= */}
            <section
              id="step-5"
              className="scroll-mt-32 rounded-2xl border border-emerald-200 bg-white p-6 shadow-2xs space-y-5"
            >
              <div>
                <div className="flex items-center gap-2.5">
                  <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-emerald-700 text-[15px] font-bold text-white">
                    5
                  </span>
                  <h2 className="text-[21px] font-bold text-slate-900 leading-snug">
                    5. 인과성 평가 · 예측성 평가 및 최종 MRR / XML 출력
                  </h2>
                </div>
                <p className="mt-1.5 text-[15px] text-slate-600">
                  Step 1~4의 로컬 파싱 데이터, E2B(R3) XML, 선택한 근거 문헌을 바탕으로 인과성·예측성을 작성하고 최종 MRR / XML 산출물을 내려받으세요. Case Narrative는 Step 2의 Narrative 탭에서 작성한 내용이 그대로 반영됩니다.
                </p>
              </div>

              <UserAssessmentSection
                caseRecord={activeCase}
                searchedLiteratureTerms={searchedLitTermsByCase[activeCase.case_id] ?? null}
                validation={validation}
                systemStatus={systemStatus}
                dirty={dirty}
                saving={saving}
                onChange={handleCaseChange}
                onCaseSynced={(saved) => {
                  handleCaseSyncedFromServer(saved);
                  void refreshValidation(saved.case_id);
                }}
                onSaveCaseIfDirty={handleSave}
                onOpenAISettings={() => setAiSettingsOpen(true)}
                onApprove={handleApprove}
                onToast={showToast}
              />
            </section>
          </>
        )}
      </main>

      {/* Original PDF/Excel Reference Drawer */}
      {activeCase && (
        <SourceTextDrawer
          open={drawerOpen}
          filename={activeCase.source_document.filename}
          markdownText={activeCase.source_document.markdown_text}
          pages={activeCase.source_document.raw_pages}
          onClose={() => setDrawerOpen(false)}
        />
      )}

      {/* AI Provider & API Key Settings Modal (Used ONLY for 문헌검색기4MRR) */}
      <AISettingsModal
        open={aiSettingsOpen}
        onClose={() => setAiSettingsOpen(false)}
        onSaved={refreshSystemStatus}
      />

      {/* Offline Local MedDRA Browser (Quick Lookup Mode) */}
      <MedDRABrowserModal
        open={meddraLookupOpen}
        targetLabel="오프라인 MedDRA 용어 조회 (읽기 전용)"
        onClose={() => setMeddraLookupOpen(false)}
      />
    </div>
  );
}
