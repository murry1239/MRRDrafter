import { downloadFile, isDesktopWebView } from './download';

function assertEqual(actual: unknown, expected: unknown, label: string): void {
  const a = JSON.stringify(actual);
  const e = JSON.stringify(expected);
  if (a !== e) throw new Error(`[${label}] expected ${e}, got ${a}`);
}

async function main(): Promise<void> {
  const g = globalThis as unknown as Record<string, unknown>;

  // 1) no window → not desktop
  delete g.window;
  assertEqual(isDesktopWebView(), false, 'no window');

  // 2) window without pywebview → not desktop
  g.window = {};
  assertEqual(isDesktopWebView(), false, 'no pywebview');

  // 3) pywebview present → routes to save_download
  const calls: Array<[string, string]> = [];
  g.window = {
    pywebview: {
      api: {
        save_download: async (url: string, name: string) => {
          calls.push([url, name]);
          return { ok: true, saved_path: 'C:/tmp/a.docx', filename: 'a.docx' };
        },
      },
    },
  };
  assertEqual(isDesktopWebView(), true, 'pywebview present');
  const res = await downloadFile('/api/cases/X/export/mrr-docx', 'a.docx');
  assertEqual(calls, [['/api/cases/X/export/mrr-docx', 'a.docx']], 'bridge call');
  assertEqual(res, { ok: true, savedPath: 'C:/tmp/a.docx' }, 'bridge result');

  // 4) cancelled
  g.window = {
    pywebview: { api: { save_download: async () => ({ ok: false, cancelled: true }) } },
  };
  const c = await downloadFile('/api/x');
  assertEqual(c.cancelled, true, 'cancelled');
  assertEqual(c.ok, false, 'cancelled ok');

  // 5) bridge throws → error result
  g.window = {
    pywebview: { api: { save_download: async () => { throw new Error('boom'); } } },
  };
  const f = await downloadFile('/api/x');
  assertEqual(f, { ok: false, error: 'boom' }, 'throw');

  // 6) browser mode → anchor click fallback
  const clicked: Array<{ href: string; download: string }> = [];
  g.window = {};
  g.document = {
    body: { appendChild: () => undefined },
    createElement: () => {
      const el = {
        href: '', download: '', rel: '', style: {} as Record<string, string>,
        click() { clicked.push({ href: el.href, download: el.download }); },
        remove() {},
      };
      return el;
    },
  };
  const b = await downloadFile('/api/y', 'y.xml');
  assertEqual(b, { ok: true }, 'browser result');
  assertEqual(clicked, [{ href: '/api/y', download: 'y.xml' }], 'browser click');

  console.log('download.test.ts: all assertions passed');
}

// An unhandled rejection makes node exit non-zero, so failures surface without needing @types/node.
void main();
