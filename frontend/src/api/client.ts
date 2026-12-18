import type {
  AIConnectionTestResponse,
  AIProviderId,
  AISettingsResponse,
  CaseRecord,
  ExportValidationResult,
  MedDRAHierarchyResponse,
  MedDRASearchResponse,
  MrrTemplateStatus,
  MedDRAStatusResponse,
  NarrativeReadinessResponse,
  SystemStatus,
} from '../types/case';

const API_BASE = import.meta.env.VITE_API_BASE_URL || '';

async function handleResponse<T>(resp: Response): Promise<T> {
  const rawText = await resp.text();
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    if (rawText) {
      try {
        const data = JSON.parse(rawText);
        detail = data.detail || JSON.stringify(data);
      } catch {
        detail = rawText;
      }
    }
    throw new Error(detail);
  }
  if (!rawText) {
    return {} as T;
  }
  try {
    return JSON.parse(rawText) as T;
  } catch {
    throw new Error(`서버 응답 JSON 파싱 실패: ${rawText.slice(0, 200)}`);
  }
}

export const api = {
  async getSystemStatus(): Promise<SystemStatus> {
    const resp = await fetch(`${API_BASE}/api/cases/system-status`);
    return handleResponse<SystemStatus>(resp);
  },

  async getMedDRAStatus(): Promise<MedDRAStatusResponse> {
    const resp = await fetch(`${API_BASE}/api/meddra/status`);
    return handleResponse<MedDRAStatusResponse>(resp);
  },

  async searchMedDRA(params: {
    q: string;
    version?: string;
    current_only?: boolean;
    limit?: number;
  }): Promise<MedDRASearchResponse> {
    const qs = new URLSearchParams();
    qs.set('q', params.q);
    if (params.version) qs.set('version', params.version);
    qs.set('current_only', String(params.current_only ?? true));
    qs.set('limit', String(params.limit ?? 30));
    const resp = await fetch(`${API_BASE}/api/meddra/search?${qs.toString()}`);
    return handleResponse<MedDRASearchResponse>(resp);
  },

  async getMedDRAHierarchy(ptCode: string, version?: string): Promise<MedDRAHierarchyResponse> {
    const qs = version ? `?version=${encodeURIComponent(version)}` : '';
    const resp = await fetch(`${API_BASE}/api/meddra/hierarchy/${encodeURIComponent(ptCode)}${qs}`);
    return handleResponse<MedDRAHierarchyResponse>(resp);
  },

  async getMrrTemplateStatus(): Promise<MrrTemplateStatus> {
    const resp = await fetch(`${API_BASE}/api/settings/mrr-template`);
    return handleResponse<MrrTemplateStatus>(resp);
  },

  async uploadMrrTemplate(file: File): Promise<MrrTemplateStatus> {
    const form = new FormData();
    form.append('file', file);
    const resp = await fetch(`${API_BASE}/api/settings/mrr-template`, { method: 'POST', body: form });
    return handleResponse<MrrTemplateStatus>(resp);
  },

  async deleteMrrTemplate(): Promise<MrrTemplateStatus> {
    const resp = await fetch(`${API_BASE}/api/settings/mrr-template`, { method: 'DELETE' });
    return handleResponse<MrrTemplateStatus>(resp);
  },

  async getAISettings(): Promise<AISettingsResponse> {
    const resp = await fetch(`${API_BASE}/api/settings/ai`);
    return handleResponse<AISettingsResponse>(resp);
  },

  async updateAISettings(payload: {
    active_provider: AIProviderId;
    model?: string;
    api_key?: string;
    clear_api_key?: boolean;
  }): Promise<AISettingsResponse> {
    const resp = await fetch(`${API_BASE}/api/settings/ai`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    return handleResponse<AISettingsResponse>(resp);
  },

  async testAIConnection(payload: {
    provider: AIProviderId;
    model?: string;
    api_key?: string;
  }): Promise<AIConnectionTestResponse> {
    const resp = await fetch(`${API_BASE}/api/settings/ai/test`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    return handleResponse<AIConnectionTestResponse>(resp);
  },

  async fetchAIModels(payload: {
    provider: AIProviderId;
    api_key?: string;
  }): Promise<{ models: string[] }> {
    const resp = await fetch(`${API_BASE}/api/settings/ai/models`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    return handleResponse<{ models: string[] }>(resp);
  },

  async listCases(): Promise<CaseRecord[]> {
    const resp = await fetch(`${API_BASE}/api/cases`);
    return handleResponse<CaseRecord[]>(resp);
  },

  async getCase(caseId: string): Promise<CaseRecord> {
    const resp = await fetch(`${API_BASE}/api/cases/${encodeURIComponent(caseId)}`);
    return handleResponse<CaseRecord>(resp);
  },

  async deleteCase(caseId: string): Promise<{ deleted: string }> {
    const resp = await fetch(`${API_BASE}/api/cases/${encodeURIComponent(caseId)}`, {
      method: 'DELETE',
    });
    return handleResponse<{ deleted: string }>(resp);
  },

  async deleteAllCases(): Promise<{ deleted_count: number }> {
    const resp = await fetch(`${API_BASE}/api/cases`, {
      method: 'DELETE',
    });
    return handleResponse<{ deleted_count: number }>(resp);
  },

  async uploadPdf(file: File, runPubmed = false): Promise<CaseRecord> {
    const form = new FormData();
    form.append('file', file);
    const resp = await fetch(`${API_BASE}/api/cases/upload?run_pubmed=${runPubmed}`, {
      method: 'POST',
      body: form,
    });
    return handleResponse<CaseRecord>(resp);
  },

  async uploadExcel(file: File): Promise<CaseRecord[]> {
    const form = new FormData();
    form.append('file', file);
    const resp = await fetch(`${API_BASE}/api/cases/upload-excel`, {
      method: 'POST',
      body: form,
    });
    return handleResponse<CaseRecord[]>(resp);
  },

  async runTestMode(runPubmed = false): Promise<CaseRecord> {
    const resp = await fetch(`${API_BASE}/api/cases/test-mode?run_pubmed=${runPubmed}`, {
      method: 'POST',
    });
    return handleResponse<CaseRecord>(resp);
  },

  async updateCase(caseRecord: CaseRecord): Promise<CaseRecord> {
    const resp = await fetch(`${API_BASE}/api/cases/${encodeURIComponent(caseRecord.case_id)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(caseRecord),
    });
    return handleResponse<CaseRecord>(resp);
  },

  async getDefaultLiteratureKeywords(caseId: string): Promise<{ drug_terms: string[]; ae_terms: string[] }> {
    const resp = await fetch(`${API_BASE}/api/cases/${encodeURIComponent(caseId)}/literature/default-keywords`);
    return handleResponse<{ drug_terms: string[]; ae_terms: string[] }>(resp);
  },

  async updateConsensusApiKey(payload: {
    api_key?: string;
    clear?: boolean;
  }): Promise<{ configured: boolean; key_preview: string; env_file: string }> {
    const resp = await fetch(`${API_BASE}/api/settings/consensus-key`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    return handleResponse<{ configured: boolean; key_preview: string; env_file: string }>(resp);
  },

  async searchLiterature4MRR(
    caseId: string,
    payload: {
      search_source: 'pubmed' | 'consensus';
      site?: 'PubMed' | 'Consensus' | 'KoreaMed' | 'RISS' | '국회도서관';
      drug_terms: string;
      ae_terms: string;
      date_from?: string;
      date_to?: string;
      free_full_text?: boolean;
      max_results?: number;
      ai_mode?: 'translate' | 'summary' | 'none';
      consensus_api_key?: string;
    },
  ): Promise<CaseRecord> {
    const resp = await fetch(`${API_BASE}/api/cases/${encodeURIComponent(caseId)}/literature/search`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    return handleResponse<CaseRecord>(resp);
  },

  async selectLiteratureNumbers(
    caseId: string,
    payload: { numbers_text?: string; selected_numbers?: number[] },
  ): Promise<CaseRecord> {
    const resp = await fetch(`${API_BASE}/api/cases/${encodeURIComponent(caseId)}/literature/select`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    return handleResponse<CaseRecord>(resp);
  },

  async getEgressLogs(limit = 30): Promise<{
    policy: string;
    allowed_llm_tasks: string[];
    logs: Array<{
      ts: string;
      destination: string;
      task: string;
      items: number;
      chars: number;
      note: string;
    }>;
  }> {
    const resp = await fetch(`${API_BASE}/api/settings/egress-log?limit=${limit}`);
    return handleResponse(resp);
  },

  async regenerateNarratives(caseId: string): Promise<CaseRecord> {
    const resp = await fetch(`${API_BASE}/api/cases/${encodeURIComponent(caseId)}/regenerate-narratives`, {
      method: 'POST',
    });
    return handleResponse<CaseRecord>(resp);
  },

  async getNarrativeReadiness(caseId: string): Promise<NarrativeReadinessResponse> {
    const resp = await fetch(`${API_BASE}/api/cases/${encodeURIComponent(caseId)}/narrative/readiness`);
    return handleResponse<NarrativeReadinessResponse>(resp);
  },

  async setNarrativeMode(caseId: string, mode: 'ai' | 'manual'): Promise<CaseRecord> {
    const resp = await fetch(`${API_BASE}/api/cases/${encodeURIComponent(caseId)}/narrative/mode`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode }),
    });
    return handleResponse<CaseRecord>(resp);
  },

  async saveNarrative(caseId: string, payload: { ko: string; en: string }): Promise<CaseRecord> {
    const resp = await fetch(`${API_BASE}/api/cases/${encodeURIComponent(caseId)}/narrative`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    return handleResponse<CaseRecord>(resp);
  },

  async getLiteratureSurveyReadiness(
    caseId: string,
    terms?: { drug_terms?: string[]; ae_terms?: string[] },
  ): Promise<{ ready: boolean; missing: string[] }> {
    const qs = new URLSearchParams();
    if (terms?.drug_terms?.length) qs.set('drug_terms', terms.drug_terms.join(', '));
    if (terms?.ae_terms?.length) qs.set('ae_terms', terms.ae_terms.join(', '));
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    const resp = await fetch(`${API_BASE}/api/cases/${encodeURIComponent(caseId)}/literature-survey/readiness${suffix}`);
    return handleResponse(resp);
  },

  async saveLiteratureSurvey(caseId: string, text: string): Promise<CaseRecord> {
    const resp = await fetch(`${API_BASE}/api/cases/${encodeURIComponent(caseId)}/literature-survey`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    });
    return handleResponse<CaseRecord>(resp);
  },

  async fetchReferences(caseId: string): Promise<CaseRecord> {
    const resp = await fetch(`${API_BASE}/api/cases/${encodeURIComponent(caseId)}/references/fetch`, { method: 'POST' });
    return handleResponse<CaseRecord>(resp);
  },

  async uploadReferencePdf(caseId: string, number: number, file: File): Promise<CaseRecord> {
    const fd = new FormData();
    fd.append('file', file);
    const resp = await fetch(`${API_BASE}/api/cases/${encodeURIComponent(caseId)}/references/${number}/upload`, { method: 'POST', body: fd });
    return handleResponse<CaseRecord>(resp);
  },

  referenceFileUrl(caseId: string, number: number, kind: 'pdf' | 'xml'): string {
    return `${API_BASE}/api/cases/${encodeURIComponent(caseId)}/references/${number}/file?kind=${kind}`;
  },

  literatureSummarizeUrl(caseId: string): string {
    return `${API_BASE}/api/cases/${encodeURIComponent(caseId)}/literature-survey/summarize`;
  },

  narrativeStreamUrl(caseId: string, langs = 'ko,en'): string {
    return `${API_BASE}/api/cases/${encodeURIComponent(caseId)}/narrative/stream?langs=${encodeURIComponent(langs)}`;
  },

  async approveCase(caseId: string, reviewerName: string, reviewerNotes: string): Promise<CaseRecord> {
    const resp = await fetch(`${API_BASE}/api/cases/${encodeURIComponent(caseId)}/approve`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        reviewer_name: reviewerName,
        reviewer_notes: reviewerNotes || null,
        approved_for_export: true,
      }),
    });
    return handleResponse<CaseRecord>(resp);
  },

  async validateE2B(caseId: string): Promise<ExportValidationResult> {
    const resp = await fetch(`${API_BASE}/api/cases/${encodeURIComponent(caseId)}/validate-e2b`);
    return handleResponse<ExportValidationResult>(resp);
  },

  async fetchE2BXmlText(caseId: string): Promise<string> {
    const resp = await fetch(`${API_BASE}/api/cases/${encodeURIComponent(caseId)}/export/e2b-xml`);
    if (!resp.ok) {
      throw new Error(`XML 조회 실패 (HTTP ${resp.status})`);
    }
    return resp.text();
  },

  samplePdfUrl(): string {
    return `${API_BASE}/api/cases/sample-pdf`;
  },

  caseJsonUrl(caseId: string): string {
    return `${API_BASE}/api/cases/${encodeURIComponent(caseId)}/export/json`;
  },

  literatureExcelUrl(caseId: string): string {
    return `${API_BASE}/api/cases/${encodeURIComponent(caseId)}/export/literature-excel`;
  },

  mrrDocxUrl(caseId: string): string {
    return `${API_BASE}/api/cases/${encodeURIComponent(caseId)}/export/mrr-docx`;
  },

  e2bXmlUrl(caseId: string): string {
    return `${API_BASE}/api/cases/${encodeURIComponent(caseId)}/export/e2b-xml`;
  },
};
