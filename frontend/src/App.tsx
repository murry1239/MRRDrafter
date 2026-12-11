import React, { useEffect, useState } from 'react';
import {
  FileText,
  Save,
  ArrowLeft,
  CheckCircle2,
  AlertCircle,
  Loader2,
  Sparkles,
  FileOutput,
  BookOpen,
  Pill,
  Activity,
  UserCheck,
  AlignLeft,
  Settings,
} from 'lucide-react';
import { api } from './api/client';
import type { CaseRecord, ExportValidationResult, SystemStatus } from './types/case';
import { UploadPanel } from './components/UploadPanel';
import { IcsrValidityBanner } from './components/IcsrValidityBanner';
import { SourceTextDrawer } from './components/SourceTextDrawer';
import { AISettingsModal } from './components/AISettingsModal';
import { CasePatientTab } from './components/tabs/CasePatientTab';
import { DrugsTab } from './components/tabs/DrugsTab';
import { EventsLabsTab } from './components/tabs/EventsLabsTab';
import { PubMedAssessmentTab } from './components/tabs/PubMedAssessmentTab';
import { NarrativeTab } from './components/tabs/NarrativeTab';
import { ExportPanel } from './components/ExportPanel';

type TabKey = 'patient' | 'drugs' | 'events' | 'pubmed' | 'narrative' | 'export';

export default function App() {
  const [systemStatus, setSystemStatus] = useState<SystemStatus | null>(null);
  const [recentCases, setRecentCases] = useState<CaseRecord[]>([]);
  const [activeCase, setActiveCase] = useState<CaseRecord | null>(null);
  const [dirty, setDirty] = useState(false);
  const [activeTab, setActiveTab] = useState<TabKey>('patient');
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [aiSettingsOpen, setAiSettingsOpen] = useState(false);

  const [busy, setBusy] = useState(false);
  const [busyMessage, setBusyMessage] = useState('');
  const [saving, setSaving] = useState(false);
  const [searchingPubmed, setSearchingPubmed] = useState(false);
  const [regeneratingNarr, setRegeneratingNarr] = useState(false);
  const [validation, setValidation] = useState<ExportValidationResult | null>(null);
  const [toast, setToast] = useState<{ type: 'success' | 'error'; text: string } | null>(null);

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

  const loadInitial = async () => {
    try {
      const [status, cases] = await Promise.all([api.getSystemStatus(), api.listCases()]);
      setSystemStatus(status);
      setRecentCases(cases);
    } catch (err) {
      showToast('error', `백엔드 연결 실패: ${(err as Error).message}`);
    }
  };

  useEffect(() => {
    void loadInitial();
  }, []);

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
    setActiveTab('patient');
    await refreshValidation(record.case_id);
  };

  const handleUploadPdf = async (file: File, runPubmed: boolean) => {
    setBusy(true);
    setBusyMessage(
      runPubmed
        ? 'SAE PDF → Markdown 변환 → AI E2B(R3) 추출 → PubMed 문헌 검색 중...'
        : 'SAE PDF → Markdown 변환 및 AI E2B(R3) 구조화 추출 중...',
    );
    try {
      const created = await api.uploadPdf(file, runPubmed);
      setRecentCases((prev) => [created, ...prev.filter((c) => c.case_id !== created.case_id)]);
      await openCase(created);
      showToast('success', `${created.case_id} 추출이 완료되었습니다.`);
    } catch (err) {
      showToast('error', `업로드/추출 오류: ${(err as Error).message}`);
    } finally {
      setBusy(false);
      setBusyMessage('');
    }
  };

  const handleRunTestMode = async (runPubmed: boolean) => {
    setBusy(true);
    setBusyMessage(
      runPubmed
        ? '테스트 모드: 샘플 SAE PDF → Markdown → E2B(R3) 추출 → 실제 PubMed 조회 중...'
        : '테스트 모드: 샘플 SAE PDF → Markdown 및 E2B(R3) 추출 중...',
    );
    try {
      const created = await api.runTestMode(runPubmed);
      setRecentCases((prev) => [created, ...prev.filter((c) => c.case_id !== created.case_id)]);
      await openCase(created);
      showToast('success', `테스트 케이스 ${created.case_id}가 준비되었습니다.`);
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

  const handleSave = async (): Promise<CaseRecord | null> => {
    if (!activeCase) return null;
    setSaving(true);
    try {
      const saved = await api.updateCase(activeCase);
      setActiveCase(saved);
      setDirty(false);
      setRecentCases((prev) => prev.map((c) => (c.case_id === saved.case_id ? saved : c)));
      await refreshValidation(saved.case_id);
      showToast('success', '검토 수정사항이 저장되었습니다.');
      return saved;
    } catch (err) {
      showToast('error', `저장 실패: ${(err as Error).message}`);
      return null;
    } finally {
      setSaving(false);
    }
  };

  const handleRunPubmedSearch = async (customQuery?: string) => {
    if (!activeCase) return;
    if (dirty) {
      await handleSave();
    }
    setSearchingPubmed(true);
    try {
      const updated = await api.runPubmedScreen(activeCase.case_id, customQuery);
      setActiveCase(updated);
      setDirty(false);
      showToast(
        'success',
        `PubMed 조회 완료: ${updated.medical_assessment.pubmed.articles.length}편의 실제 문헌이 로드되었습니다.`,
      );
    } catch (err) {
      showToast('error', `PubMed 검색 오류: ${(err as Error).message}`);
    } finally {
      setSearchingPubmed(false);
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
      setActiveCase(updated);
      setDirty(false);
      showToast('success', '수정된 E2B 데이터를 기반으로 영문/국문 Narrative가 재생성되었습니다.');
    } catch (err) {
      showToast('error', `Narrative 재생성 오류: ${(err as Error).message}`);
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
      setActiveCase(approved);
      setDirty(false);
      setRecentCases((prev) => prev.map((c) => (c.case_id === approved.case_id ? approved : c)));
      await refreshValidation(approved.case_id);
      showToast('success', '검토 승인이 완료되었습니다. 이제 MRR(.docx)과 E2B(R3) XML을 다운로드할 수 있습니다.');
    } catch (err) {
      showToast('error', `승인 오류: ${(err as Error).message}`);
    } finally {
      setSaving(false);
    }
  };

  const tabs: { key: TabKey; label: string; icon: React.ReactNode }[] = [
    { key: 'patient', label: '기본 / 보고자 / 환자', icon: <UserCheck className="h-3.5 w-3.5" /> },
    { key: 'drugs', label: '의심·병용약물 (G.k)', icon: <Pill className="h-3.5 w-3.5" /> },
    { key: 'events', label: '이상사례 · MedDRA · 검사', icon: <Activity className="h-3.5 w-3.5" /> },
    { key: 'pubmed', label: 'PubMed 문헌 & 3요소 평가', icon: <BookOpen className="h-3.5 w-3.5" /> },
    { key: 'narrative', label: 'EN / KO Narrative', icon: <AlignLeft className="h-3.5 w-3.5" /> },
    { key: 'export', label: '승인 & DOCX / XML 생성', icon: <FileOutput className="h-3.5 w-3.5" /> },
  ];

  return (
    <div className="min-h-screen bg-slate-50">
      {/* Top Navbar */}
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur-xs">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-3">
          <div className="flex items-center gap-3">
            {activeCase && (
              <button
                type="button"
                onClick={() => {
                  setActiveCase(null);
                  setValidation(null);
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50"
              >
                <ArrowLeft className="h-3.5 w-3.5" /> 케이스 목록
              </button>
            )}
            <div className="flex items-center gap-2">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-slate-900 text-xs font-extrabold text-white">
                MR
              </div>
              <div>
                <div className="text-sm font-bold text-slate-900 leading-tight">MRRDrafter 0.1</div>
                <div className="text-[11px] text-slate-500">
                  {activeCase ? `${activeCase.case_id} · ${activeCase.source_document.filename}` : 'Pharmacovigilance MRR & ICH E2B(R3)'}
                </div>
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={() => setAiSettingsOpen(true)}
              className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-[11px] font-semibold transition cursor-pointer ${
                systemStatus?.has_active_api_key
                  ? 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200 hover:bg-emerald-100'
                  : 'bg-amber-50 text-amber-800 ring-1 ring-amber-200 hover:bg-amber-100'
              }`}
              title="클릭하여 AI 프로바이더 및 API 키 설정"
            >
              <Settings className="h-3.5 w-3.5" />
              {systemStatus ? (
                systemStatus.has_active_api_key ? (
                  <span>
                    AI: {systemStatus.configured_llm_provider} ({systemStatus.configured_llm_model})
                  </span>
                ) : (
                  <span>
                    AI 설정 ({systemStatus.configured_llm_provider} · 키 미설정)
                  </span>
                )
              ) : (
                <span>AI 설정</span>
              )}
            </button>

            {activeCase && (
              <>
                <button
                  type="button"
                  onClick={() => setDrawerOpen(true)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                >
                  <FileText className="h-3.5 w-3.5 text-blue-600" />
                  원문 PDF 대조
                </button>
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => void handleSave()}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold text-white transition ${
                    dirty ? 'bg-blue-600 hover:bg-blue-700' : 'bg-slate-700 hover:bg-slate-800'
                  } disabled:opacity-50`}
                >
                  {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
                  {dirty ? '수정사항 저장*' : '저장됨'}
                </button>
              </>
            )}
          </div>
        </div>
      </header>

      {/* Toast */}
      {toast && (
        <div className="fixed bottom-5 right-5 z-50">
          <div
            className={`flex items-center gap-2 rounded-xl px-4 py-3 text-xs font-semibold shadow-lg ${
              toast.type === 'success'
                ? 'bg-emerald-900 text-white'
                : 'bg-rose-900 text-white'
            }`}
          >
            {toast.type === 'success' ? (
              <CheckCircle2 className="h-4 w-4 text-emerald-300" />
            ) : (
              <AlertCircle className="h-4 w-4 text-rose-300" />
            )}
            <span>{toast.text}</span>
          </div>
        </div>
      )}

      {/* Main Content */}
      {!activeCase ? (
        <UploadPanel
          systemStatus={systemStatus}
          recentCases={recentCases}
          busy={busy}
          busyMessage={busyMessage}
          onOpenAISettings={() => setAiSettingsOpen(true)}
          onUploadPdf={handleUploadPdf}
          onRunTestMode={handleRunTestMode}
          onSelectCase={(c) => void openCase(c)}
        />
      ) : (
        <main className="mx-auto max-w-7xl px-4 py-5 space-y-5">
          <IcsrValidityBanner caseRecord={activeCase} />

          {/* HITL Navigation Tabs */}
          <div className="flex flex-wrap gap-1.5 border-b border-slate-200 pb-2">
            {tabs.map((tab) => (
              <button
                key={tab.key}
                type="button"
                onClick={() => {
                  setActiveTab(tab.key);
                  if (tab.key === 'export') {
                    void refreshValidation(activeCase.case_id);
                  }
                }}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
                  activeTab === tab.key
                    ? 'bg-slate-900 text-white shadow-xs'
                    : 'bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-100'
                }`}
              >
                {tab.icon}
                {tab.label}
              </button>
            ))}
          </div>

          {/* Tab Panel */}
          <div>
            {activeTab === 'patient' && (
              <CasePatientTab caseRecord={activeCase} onChange={handleCaseChange} />
            )}
            {activeTab === 'drugs' && (
              <DrugsTab caseRecord={activeCase} onChange={handleCaseChange} />
            )}
            {activeTab === 'events' && (
              <EventsLabsTab caseRecord={activeCase} onChange={handleCaseChange} />
            )}
            {activeTab === 'pubmed' && (
              <PubMedAssessmentTab
                caseRecord={activeCase}
                searching={searchingPubmed}
                onChange={handleCaseChange}
                onRunPubmedSearch={handleRunPubmedSearch}
              />
            )}
            {activeTab === 'narrative' && (
              <NarrativeTab
                caseRecord={activeCase}
                regenerating={regeneratingNarr}
                onChange={handleCaseChange}
                onRegenerate={handleRegenerateNarratives}
              />
            )}
            {activeTab === 'export' && (
              <ExportPanel
                caseRecord={activeCase}
                validation={validation}
                saving={saving}
                onRefreshValidation={() => refreshValidation(activeCase.case_id)}
                onApprove={handleApprove}
              />
            )}
          </div>
        </main>
      )}

      {/* Original PDF Reference Drawer */}
      {activeCase && (
        <SourceTextDrawer
          open={drawerOpen}
          filename={activeCase.source_document.filename}
          markdownText={activeCase.source_document.markdown_text}
          pages={activeCase.source_document.raw_pages}
          onClose={() => setDrawerOpen(false)}
        />
      )}

      {/* AI Provider & API Key Settings Modal */}
      <AISettingsModal
        open={aiSettingsOpen}
        onClose={() => setAiSettingsOpen(false)}
        onSaved={refreshSystemStatus}
      />
    </div>
  );
}
