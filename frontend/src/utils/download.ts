/** WebView(pywebview) 안에서는 브라우저 다운로드가 동작하지 않으므로 Python 브리지의 Save As 대화상자를 사용한다. */

export interface DownloadResult {
  ok: boolean;
  cancelled?: boolean;
  savedPath?: string;
  error?: string;
}

interface PywebviewSaveResult {
  ok: boolean;
  cancelled?: boolean;
  saved_path?: string;
  filename?: string;
  error?: string;
}

interface PywebviewApi {
  save_download?: (url: string, suggestedFilename: string) => Promise<PywebviewSaveResult>;
}

declare global {
  interface Window {
    pywebview?: { api?: PywebviewApi };
  }
}

export function isDesktopWebView(): boolean {
  return typeof window !== 'undefined' && Boolean(window.pywebview?.api?.save_download);
}

export async function downloadFile(url: string, suggestedFilename?: string): Promise<DownloadResult> {
  if (isDesktopWebView()) {
    try {
      const res = await window.pywebview!.api!.save_download!(url, suggestedFilename || '');
      return {
        ok: Boolean(res?.ok),
        cancelled: res?.cancelled,
        savedPath: res?.saved_path,
        error: res?.error,
      };
    } catch (err) {
      return { ok: false, error: (err as Error).message };
    }
  }
  // 일반 브라우저: 기존 동작 유지 (보이지 않는 <a download> 클릭)
  const a = document.createElement('a');
  a.href = url;
  if (suggestedFilename) a.download = suggestedFilename;
  a.rel = 'noreferrer';
  a.style.display = 'none';
  document.body.appendChild(a);
  a.click();
  a.remove();
  return { ok: true };
}

type ToastFn = (type: 'success' | 'error', text: string) => void;

/**
 * <a href download> 의 onClick 핸들러. WebView에서만 기본 동작을 막고 Save As 로 대체하며,
 * 일반 브라우저에서는 아무것도 하지 않아 기존 링크 동작이 그대로 유지된다.
 */
export function handleDownloadClick(
  e: { preventDefault: () => void },
  url: string,
  onToast?: ToastFn,
  suggestedFilename?: string,
): void {
  if (!isDesktopWebView()) return;
  e.preventDefault();
  void downloadFile(url, suggestedFilename).then((res) => {
    if (res.cancelled) return;
    if (res.ok) onToast?.('success', `파일 저장 완료: ${res.savedPath ?? ''}`);
    else onToast?.('error', `파일 저장 실패: ${res.error ?? '알 수 없는 오류'}`);
  });
}
