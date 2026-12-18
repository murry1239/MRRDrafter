import React, { useRef, useState } from 'react';
import { Download, FileText, Loader2, Paperclip, FolderDown } from 'lucide-react';
import { api } from '../api/client';
import { handleDownloadClick } from '../utils/download';
import type { CaseRecord } from '../types/case';

interface Props {
  caseRecord: CaseRecord;
  dirty?: boolean;
  onCaseSynced: (updated: CaseRecord) => void;
  onSaveCaseIfDirty?: () => Promise<CaseRecord | null>;
  onToast: (type: 'success' | 'error', text: string) => void;
}

const BADGE: Record<string, { label: string; cls: string }> = {
  pdf: { label: '전문 PDF 저장됨', cls: 'bg-emerald-100 text-emerald-800' },
  xml: { label: '전문 XML 저장됨', cls: 'bg-teal-100 text-teal-800' },
  abstract_only: { label: '초록만 사용', cls: 'bg-amber-100 text-amber-900' },
};

/** 선택 문헌의 오픈액세스 원문을 PC의 data/cases/{case_id}/references/ 에 저장. 외부로는 공개 PMID/DOI만 조회됩니다. */
export const ReferenceFilesPanel: React.FC<Props> = ({
  caseRecord,
  dirty = false,
  onCaseSynced,
  onSaveCaseIfDirty,
  onToast,
}) => {
  const selected = caseRecord.medical_assessment.pubmed.articles.filter((a) => a.selected_for_mrr);
  const [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState<number | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const targetNo = useRef<number | null>(null);
  if (selected.length === 0) return null;

  const fetchAll = async () => {
    setBusy(true);
    try {
      if (dirty && onSaveCaseIfDirty) {
        const saved = await onSaveCaseIfDirty();
        if (!saved) return;
      }
      onCaseSynced(await api.fetchReferences(caseRecord.case_id));
      onToast('success', '선택 문헌 원문 확인을 마쳤습니다. (유료/비공개 문헌은 초록만 사용)');
    } catch (e) {
      onToast('error', `원문 다운로드 실패: ${(e as Error).message}`);
    } finally { setBusy(false); }
  };

  const onPick = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    const no = targetNo.current;
    e.target.value = '';
    if (!f || no == null) return;
    setUploading(no);
    try {
      if (dirty && onSaveCaseIfDirty) {
        const saved = await onSaveCaseIfDirty();
        if (!saved) return;
      }
      onCaseSynced(await api.uploadReferencePdf(caseRecord.case_id, no, f));
      onToast('success', `문헌 #${no} PDF를 저장했습니다. 전문 분석에 포함됩니다.`);
    } catch (err) {
      onToast('error', `PDF 첨부 실패: ${(err as Error).message}`);
    } finally { setUploading(null); }
  };

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-[15.5px] font-bold text-slate-900">선택 문헌 원문 (로컬 저장 · 오픈액세스만)</div>
        <button type="button" onClick={fetchAll} disabled={busy}
          className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-1.5 text-[14px] font-bold text-white hover:bg-slate-800 disabled:opacity-50 cursor-pointer">
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <FolderDown className="h-4 w-4" />}
          원문 자동 다운로드 (PMC · Unpaywall)
        </button>
      </div>
      <input ref={fileRef} type="file" accept="application/pdf,.pdf" className="hidden" onChange={onPick} />
      <ul className="space-y-1.5">
        {selected.map((a) => {
          const st = a.fulltext_status ? BADGE[a.fulltext_status] : null;
          const no = a.number ?? 0;
          return (
            <li key={a.pmid + no} className="flex flex-wrap items-center gap-2 text-[14.5px]">
              <span className="font-bold text-emerald-800">#{no}</span>
              <span className="min-w-[180px] flex-1 truncate text-slate-800" title={a.title}>{a.title_ko || a.title}</span>
              {st ? <span className={`rounded-full px-2.5 py-0.5 text-[12.5px] font-bold ${st.cls}`}>{st.label}{a.fulltext_source ? ` · ${a.fulltext_source}` : ''}</span>
                  : <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[12.5px] text-slate-600">미확인</span>}
              {a.extraction_basis && (
                <span className="rounded-full bg-indigo-50 px-2.5 py-0.5 text-[12.5px] font-semibold text-indigo-800 ring-1 ring-indigo-200">
                  분석근거: {a.extraction_basis}
                </span>
              )}
              {(a.fulltext_files || []).some((f) => f.endsWith('.pdf')) && (
                <a href={api.referenceFileUrl(caseRecord.case_id, no, 'pdf')} target="_blank" rel="noreferrer"
                  onClick={(e) => handleDownloadClick(e, api.referenceFileUrl(caseRecord.case_id, no, 'pdf'), onToast)}
                  className="inline-flex items-center gap-1 rounded-md bg-slate-100 px-2.5 py-1 text-[13px] font-semibold text-slate-800 hover:bg-slate-200">
                  <Download className="h-3.5 w-3.5" /> 원문 열기/다운로드
                </a>
              )}
              {(a.fulltext_files || []).some((f) => f.endsWith('.xml')) && (
                <a href={api.referenceFileUrl(caseRecord.case_id, no, 'xml')} target="_blank" rel="noreferrer"
                  onClick={(e) => handleDownloadClick(e, api.referenceFileUrl(caseRecord.case_id, no, 'xml'), onToast)}
                  className="inline-flex items-center gap-1 rounded-md bg-slate-100 px-2.5 py-1 text-[13px] font-semibold text-slate-800 hover:bg-slate-200">
                  <FileText className="h-3.5 w-3.5" /> XML
                </a>
              )}
              <button type="button" disabled={uploading === no}
                onClick={() => { targetNo.current = no; fileRef.current?.click(); }}
                className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-white px-2.5 py-1 text-[13px] font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50 cursor-pointer">
                {uploading === no ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Paperclip className="h-3.5 w-3.5" />} PDF 수동 첨부
              </button>
              {a.fulltext_status === 'abstract_only' && a.fulltext_note && (
                <span className="basis-full pl-8 text-[12.5px] text-amber-800">{a.fulltext_note}</span>
              )}
            </li>
          );
        })}
      </ul>
      <p className="text-[12.5px] text-slate-500">유료·비공개 논문은 사내 구독 경로로 받은 PDF를 [PDF 수동 첨부]로 올리면 같은 폴더에 저장되어 전문 분석에 포함됩니다. 작업 내역 삭제 시 함께 삭제됩니다.</p>
    </div>
  );
};
