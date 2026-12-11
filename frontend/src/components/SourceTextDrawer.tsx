import React from 'react';
import { X, FileText } from 'lucide-react';
import type { ExtractedPage } from '../types/case';

interface SourceTextDrawerProps {
  open: boolean;
  filename: string;
  pages: ExtractedPage[];
  onClose: () => void;
}

export const SourceTextDrawer: React.FC<SourceTextDrawerProps> = ({
  open,
  filename,
  pages,
  onClose,
}) => {
  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/35 backdrop-blur-[1px]">
      <div className="flex h-full w-full max-w-2xl flex-col bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3.5">
          <div className="flex items-center gap-2">
            <FileText className="h-4 w-4 text-blue-600" />
            <div>
              <h3 className="text-sm font-semibold text-slate-900">원문 PDF 추출 텍스트 및 표 대조</h3>
              <p className="text-xs text-slate-500">{filename} ({pages.length} 페이지)</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-6">
          {pages.map((page) => (
            <div key={page.page_number} className="rounded-xl border border-slate-200 bg-slate-50/70 p-4">
              <div className="mb-2 text-xs font-bold uppercase tracking-wider text-blue-700">
                Page {page.page_number}
              </div>
              <pre className="whitespace-pre-wrap font-sans text-xs leading-relaxed text-slate-800">
                {page.text || '(추출된 텍스트 없음)'}
              </pre>

              {page.tables.length > 0 && (
                <div className="mt-4 space-y-3">
                  <div className="text-xs font-semibold text-slate-700">
                    파싱된 표 ({page.tables.length})
                  </div>
                  {page.tables.map((tbl, tIdx) => (
                    <div key={tIdx} className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
                      <table className="w-full text-left text-xs">
                        <tbody>
                          {tbl.map((row, rIdx) => (
                            <tr
                              key={rIdx}
                              className={rIdx === 0 ? 'bg-slate-100 font-semibold' : 'border-t border-slate-100'}
                            >
                              {row.map((cell, cIdx) => (
                                <td key={cIdx} className="px-2 py-1.5 align-top text-slate-700">
                                  {cell}
                                </td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
