import React, { useEffect, useState } from 'react';
import {
  X,
  KeyRound,
  ExternalLink,
  CheckCircle2,
  AlertCircle,
  Loader2,
  Eye,
  EyeOff,
  RefreshCw,
  PlugZap,
  Trash2,
  ShieldCheck,
  History,
} from 'lucide-react';
import { api } from '../api/client';
import type {
  AIConnectionTestResponse,
  AIProviderId,
  AIProviderOption,
  AISettingsResponse,
} from '../types/case';

interface AISettingsModalProps {
  open: boolean;
  onClose: () => void;
  onSaved: () => Promise<void>;
}

const CUSTOM_MODEL = '__custom__';

export const AISettingsModal: React.FC<AISettingsModalProps> = ({ open, onClose, onSaved }) => {
  const [settings, setSettings] = useState<AISettingsResponse | null>(null);
  const [selectedProvider, setSelectedProvider] = useState<AIProviderId>('gemini');
  const [apiKeyInput, setApiKeyInput] = useState('');
  const [showKey, setShowKey] = useState(false);
  const [modelSelect, setModelSelect] = useState('');
  const [customModel, setCustomModel] = useState('');
  const [fetchedModels, setFetchedModels] = useState<Record<string, string[]>>({});

  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [loadingModels, setLoadingModels] = useState(false);
  const [testResult, setTestResult] = useState<AIConnectionTestResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [showEgressLog, setShowEgressLog] = useState(false);
  const [egressLogs, setEgressLogs] = useState<
    Array<{ ts: string; destination: string; task: string; items: number; chars: number; note: string }>
  >([]);
  const [loadingLogs, setLoadingLogs] = useState(false);

  const loadEgressLogs = async () => {
    setLoadingLogs(true);
    try {
      const data = await api.getEgressLogs(20);
      setEgressLogs(data.logs || []);
    } catch {
      setEgressLogs([]);
    } finally {
      setLoadingLogs(false);
    }
  };

  const loadSettings = async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const data = await api.getAISettings();
      setSettings(data);
      setSelectedProvider(data.active_provider);
      const activeOpt = data.providers.find((p) => p.id === data.active_provider);
      if (activeOpt) {
        setModelSelect(activeOpt.selected_model);
        setCustomModel(activeOpt.selected_model);
      }
      setApiKeyInput('');
    } catch (err) {
      setErrorMsg((err as Error).message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (open) {
      setTestResult(null);
      setShowEgressLog(false);
      void loadSettings();
    }
  }, [open]);

  if (!open) return null;

  const currentOpt: AIProviderOption | undefined = settings?.providers.find(
    (p) => p.id === selectedProvider,
  );

  const modelChoices = Array.from(
    new Set([
      ...(fetchedModels[selectedProvider] || []),
      ...(currentOpt?.suggested_models || []),
      ...(currentOpt?.selected_model ? [currentOpt.selected_model] : []),
    ]),
  );

  const effectiveModel =
    modelSelect === CUSTOM_MODEL ? customModel.trim() : modelSelect.trim();

  const handleSelectProvider = (pid: AIProviderId) => {
    setSelectedProvider(pid);
    setApiKeyInput('');
    setTestResult(null);
    setErrorMsg(null);
    const opt = settings?.providers.find((p) => p.id === pid);
    if (opt) {
      setModelSelect(opt.selected_model);
      setCustomModel(opt.selected_model);
    }
  };

  const handleSave = async (clearKey = false) => {
    setSaving(true);
    setErrorMsg(null);
    try {
      const updated = await api.updateAISettings({
        active_provider: selectedProvider,
        model: effectiveModel || currentOpt?.default_model,
        api_key: clearKey ? undefined : apiKeyInput.trim() || undefined,
        clear_api_key: clearKey,
      });
      setSettings(updated);
      setApiKeyInput('');
      await onSaved();
      if (!clearKey) {
        setTestResult({
          ok: true,
          provider: selectedProvider,
          model: updated.active_model,
          message: '설정이 이 PC(backend/data/ai_settings.json)에 저장되어 즉시 적용되었습니다.',
        });
      }
    } catch (err) {
      setErrorMsg((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const handleTest = async () => {
    setTesting(true);
    setTestResult(null);
    setErrorMsg(null);
    try {
      const res = await api.testAIConnection({
        provider: selectedProvider,
        model: effectiveModel || currentOpt?.default_model,
        api_key: apiKeyInput.trim() || undefined,
      });
      setTestResult(res);
    } catch (err) {
      setTestResult({
        ok: false,
        provider: selectedProvider,
        model: effectiveModel,
        message: (err as Error).message,
      });
    } finally {
      setTesting(false);
    }
  };

  const handleFetchModels = async () => {
    setLoadingModels(true);
    setErrorMsg(null);
    try {
      const res = await api.fetchAIModels({
        provider: selectedProvider,
        api_key: apiKeyInput.trim() || undefined,
      });
      setFetchedModels((prev) => ({ ...prev, [selectedProvider]: res.models }));
      if (res.models.length > 0 && !res.models.includes(effectiveModel)) {
        setModelSelect(res.models[0]);
      }
    } catch (err) {
      setErrorMsg((err as Error).message);
    } finally {
      setLoadingModels(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4 backdrop-blur-[1px]">
      <div className="flex max-h-[92vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl bg-white shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-blue-600 text-white">
              <KeyRound className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900">AI 모델 및 API 키 설정</h2>
              <p className="text-xs text-slate-500">
                원하는 AI(Gemini · ChatGPT · Claude)를 선택하고 API 키를 입력하면 이 PC에만 안전하게 저장됩니다.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto px-6 py-5 space-y-5">
          {loading || !settings ? (
            <div className="flex items-center justify-center py-12 text-xs text-slate-500 gap-2">
              <Loader2 className="h-4 w-4 animate-spin" /> 설정 불러오는 중...
            </div>
          ) : (
            <>
              {/* 1. Provider Selection Cards */}
              <div>
                <label className="mb-2 block text-xs font-bold text-slate-700">
                  1. 사용할 AI 선택
                </label>
                <div className="grid gap-2.5 sm:grid-cols-2">
                  {settings.providers.map((opt) => {
                    const active = opt.id === selectedProvider;
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        onClick={() => handleSelectProvider(opt.id)}
                        className={`rounded-xl border p-3.5 text-left transition ${
                          active
                            ? 'border-blue-600 bg-blue-50/60 ring-2 ring-blue-100'
                            : 'border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-bold text-slate-900">{opt.name}</span>
                          <span
                            className={`rounded-full px-2 py-0.5 text-[14px] font-semibold ${
                              opt.id === 'gemini'
                                ? 'bg-emerald-100 text-emerald-800'
                                : opt.id === 'mock'
                                ? 'bg-slate-100 text-slate-600'
                                : 'bg-indigo-100 text-indigo-800'
                            }`}
                          >
                            {opt.badge}
                          </span>
                        </div>
                        <div className="mt-1.5 flex items-center justify-between text-[14px]">
                          <span className="text-slate-500 truncate">{opt.selected_model}</span>
                          {opt.id !== 'mock' && (
                            <span
                              className={
                                opt.has_key
                                  ? 'font-semibold text-emerald-700'
                                  : 'text-amber-600'
                              }
                            >
                              {opt.has_key ? '● 키 저장됨' : '○ 키 미입력'}
                            </span>
                          )}
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* 2. API Key & Official Issuance Link */}
              {currentOpt && (
                <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-bold text-slate-900">{currentOpt.label}</span>
                    {currentOpt.key_url && (
                      <a
                        href={currentOpt.key_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-2.5 py-1 text-[14px] font-semibold text-white hover:bg-blue-700"
                      >
                        {currentOpt.key_url_label}
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    )}
                  </div>
                  <p className="text-[14px] text-slate-600">{currentOpt.help_text}</p>

                  {currentOpt.id !== 'mock' && (
                    <>
                      <div>
                        <div className="mb-1 flex items-center justify-between">
                          <label className="text-[14px] font-semibold text-slate-700">
                            API 키 입력 ({currentOpt.name})
                          </label>
                          {currentOpt.has_key && (
                            <span className="inline-flex items-center gap-1 text-[14px] font-semibold text-emerald-700">
                              <CheckCircle2 className="h-3 w-3" />
                              저장된 키: {currentOpt.key_preview} ({currentOpt.key_source === 'ui' ? 'UI 저장' : '.env'})
                            </span>
                          )}
                        </div>
                        <div className="flex gap-2">
                          <div className="relative flex-1">
                            <input
                              type={showKey ? 'text' : 'password'}
                              className="w-full rounded-lg border border-slate-300 bg-white py-2 pl-3 pr-9 text-xs text-slate-900 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
                              value={apiKeyInput}
                              onChange={(e) => setApiKeyInput(e.target.value)}
                              placeholder={
                                currentOpt.has_key
                                  ? '새 API 키를 입력하면 기존 키를 덮어씁니다 (비워두면 기존 키 유지)'
                                  : `${currentOpt.name} API 키를 붙여넣어 주세요`
                              }
                            />
                            <button
                              type="button"
                              onClick={() => setShowKey((prev) => !prev)}
                              className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600"
                              title="키 보기/숨기기"
                            >
                              {showKey ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                            </button>
                          </div>
                          {currentOpt.has_key && currentOpt.key_source === 'ui' && (
                            <button
                              type="button"
                              disabled={saving}
                              onClick={() => void handleSave(true)}
                              className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-100"
                              title="저장된 API 키 삭제"
                            >
                              <Trash2 className="h-3.5 w-3.5" /> 삭제
                            </button>
                          )}
                        </div>
                      </div>

                      {/* Model Picker + Fetch Live Models */}
                      <div className="grid gap-2.5 sm:grid-cols-3">
                        <div className="sm:col-span-2">
                          <label className="mb-1 block text-[14px] font-semibold text-slate-700">
                            사용할 모델 선택
                          </label>
                          <select
                            className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-900 focus:border-blue-500 focus:outline-none"
                            value={modelChoices.includes(modelSelect) ? modelSelect : CUSTOM_MODEL}
                            onChange={(e) => {
                              const val = e.target.value;
                              setModelSelect(val);
                              if (val !== CUSTOM_MODEL) {
                                setCustomModel(val);
                              }
                            }}
                          >
                            {modelChoices.map((m) => (
                              <option key={m} value={m}>
                                {m}
                              </option>
                            ))}
                            <option value={CUSTOM_MODEL}>✏️ 직접 모델명 입력</option>
                          </select>
                        </div>
                        <div className="flex items-end">
                          <button
                            type="button"
                            disabled={loadingModels || (!apiKeyInput.trim() && !currentOpt.has_key)}
                            onClick={() => void handleFetchModels()}
                            className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-50"
                          >
                            {loadingModels ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <RefreshCw className="h-3.5 w-3.5" />
                            )}
                            모델 불러오기
                          </button>
                        </div>
                      </div>

                      {modelSelect === CUSTOM_MODEL && (
                        <div>
                          <label className="mb-1 block text-[14px] font-semibold text-slate-700">
                            직접 모델명 입력
                          </label>
                          <input
                            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 focus:border-blue-500 focus:outline-none"
                            value={customModel}
                            onChange={(e) => setCustomModel(e.target.value)}
                            placeholder={currentOpt.default_model}
                          />
                        </div>
                      )}
                    </>
                  )}
                </div>
              )}

              {/* Zero-PII & Literature-Only AI Policy Banner + Egress Audit Log */}
              <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 p-3.5 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-start gap-2 text-[14px] text-emerald-950">
                    <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700" />
                    <span>
                      <strong>외부 AI 전송 제한 정책:</strong> 이 API 키는 오직{' '}
                      <strong>4단계 공개 논문 초록 번역·요약</strong>,{' '}
                      <strong>5단계 [문헌 저장 및 요약] 선택 문헌 분석(Zero-PII 화이트리스트: 4단계 검색 의심약물명·이상사례명(미검색 시 추출값)·선택 공개 문헌 + 5단계 인과성 등급·사유, 예측성 판정·참조유형·사유(날짜 자동 제외)만 전송)</strong>,
                      연결 테스트에만 사용됩니다. SAE 원문·환자·사례 데이터는 로컬에서만 처리되며 외부 AI로 절대 전송되지 않습니다.
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      const next = !showEgressLog;
                      setShowEgressLog(next);
                      if (next) void loadEgressLogs();
                    }}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-300 bg-white px-2.5 py-1 text-[13.5px] font-semibold text-emerald-800 hover:bg-emerald-100 cursor-pointer"
                  >
                    <History className="h-3.5 w-3.5" />
                    {showEgressLog ? '전송 감사 로그 닫기' : '외부 전송 감사 로그 보기'}
                  </button>
                </div>

                {showEgressLog && (
                  <div className="rounded-lg border border-emerald-200 bg-white p-2.5 text-[13px]">
                    {loadingLogs ? (
                      <div className="flex items-center gap-1.5 py-2 text-slate-500">
                        <Loader2 className="h-3.5 w-3.5 animate-spin" /> 감사 로그 불러오는 중...
                      </div>
                    ) : egressLogs.length === 0 ? (
                      <div className="py-1.5 text-slate-500">
                        기록된 외부 전송 내역이 없습니다. (<code>backend/data/egress_log.jsonl</code>)
                      </div>
                    ) : (
                      <div className="max-h-40 overflow-y-auto">
                        <table className="w-full text-left border-collapse">
                          <thead>
                            <tr className="border-b border-slate-200 text-slate-500">
                              <th className="py-1 pr-2">시각 (UTC)</th>
                              <th className="py-1 pr-2">목적지</th>
                              <th className="py-1 pr-2">작업</th>
                              <th className="py-1 text-right">건수/글자</th>
                            </tr>
                          </thead>
                          <tbody>
                            {egressLogs.map((rec, i) => (
                              <tr key={i} className="border-b border-slate-100 text-slate-700">
                                <td className="py-1 pr-2 font-mono text-[12px] whitespace-nowrap">{rec.ts}</td>
                                <td className="py-1 pr-2 truncate max-w-[180px]">{rec.destination}</td>
                                <td className="py-1 pr-2 font-mono text-[12px]">{rec.task}</td>
                                <td className="py-1 text-right whitespace-nowrap">
                                  {rec.items}건 / {rec.chars}자
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Quick All-3 API Key Issuance Links */}
              <div className="rounded-xl border border-slate-200 bg-white p-3.5">
                <div className="mb-2 text-[14px] font-bold text-slate-700">
                  API 키 발급 바로가기 (Gemini · Claude · ChatGPT)
                </div>
                <div className="flex flex-wrap gap-2">
                  <a
                    href="https://aistudio.google.com/api-keys"
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[14px] font-semibold text-emerald-800 hover:bg-emerald-100"
                  >
                    🆓 Gemini (Google AI Studio) <ExternalLink className="h-3 w-3" />
                  </a>
                  <a
                    href="https://console.anthropic.com/settings/keys"
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1 text-[14px] font-semibold text-amber-900 hover:bg-amber-100"
                  >
                    💳 Claude (Anthropic Console) <ExternalLink className="h-3 w-3" />
                  </a>
                  <a
                    href="https://platform.openai.com/api-keys"
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[14px] font-semibold text-indigo-800 hover:bg-indigo-100"
                  >
                    💳 ChatGPT (OpenAI Platform) <ExternalLink className="h-3 w-3" />
                  </a>
                </div>
              </div>

              {errorMsg && (
                <div className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
                  <span>{errorMsg}</span>
                </div>
              )}

              {testResult && (
                <div
                  className={`flex items-start gap-2 rounded-lg border p-3 text-xs ${
                    testResult.ok
                      ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
                      : 'border-rose-200 bg-rose-50 text-rose-900'
                  }`}
                >
                  {testResult.ok ? (
                    <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
                  ) : (
                    <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
                  )}
                  <span>{testResult.message}</span>
                </div>
              )}
            </>
          )}
        </div>

        {/* Footer Actions */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 bg-slate-50 px-6 py-3.5">
          <button
            type="button"
            disabled={testing || loading}
            onClick={() => void handleTest()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-50"
          >
            {testing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <PlugZap className="h-3.5 w-3.5 text-blue-600" />}
            연결 테스트
          </button>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100"
            >
              닫기
            </button>
            <button
              type="button"
              disabled={saving || loading}
              onClick={() => void handleSave(false)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-4 py-2 text-xs font-bold text-white shadow-xs hover:bg-blue-700 disabled:opacity-50"
            >
              {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              저장 및 적용
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
