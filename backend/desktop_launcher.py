"""MRRDrafter standalone Windows desktop launcher (pywebview + Edge WebView2 + local Uvicorn).

Zero-AI / Zero-PII: this module only starts the existing local FastAPI app on 127.0.0.1 and
shows it in a native window. It never logs API keys or case data and only talks to loopback.
"""

from __future__ import annotations

import io
import logging
import os
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Optional
from urllib.parse import unquote, urlparse

_THIS_DIR = Path(__file__).resolve().parent
if not getattr(sys, "frozen", False) and str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

from app.runtime_paths import (  # noqa: E402
    get_app_icon_path,
    get_bundle_root,
    get_env_file_path,
    get_external_root,
    get_logs_dir,
    is_frozen,
)

APP_TITLE = "MRRDrafter 0.2"
HOST = "127.0.0.1"
PREFERRED_PORT = 8000
LOG_FILENAME = "mrrdrafter.log"
SINGLE_INSTANCE_MUTEX = "Local\\MRRDrafter_Desktop_SingleInstance_v02"
_ERROR_ALREADY_EXISTS = 183

logger = logging.getLogger("mrrdrafter.desktop")

LOADING_HTML = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>MRRDrafter 0.2</title>
<style>body{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;
font-family:'Malgun Gothic','맑은 고딕',Arial,sans-serif;background:#f8fafc;color:#334155}
.box{text-align:center}.spin{width:36px;height:36px;margin:0 auto 18px;border:4px solid #cbd5e1;
border-top-color:#2563eb;border-radius:50%;animation:s 1s linear infinite}@keyframes s{to{transform:rotate(360deg)}}</style>
</head><body><div class="box"><div class="spin"></div>
<h2>MRRDrafter 0.2 로컬 서버를 시작하는 중...</h2><p>잠시만 기다려 주세요.</p></div></body></html>"""

ERROR_HTML_TEMPLATE = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>MRRDrafter 0.2</title>
<style>body{{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;
font-family:'Malgun Gothic','맑은 고딕',Arial,sans-serif;background:#fef2f2;color:#7f1d1d}}
.box{{max-width:640px;padding:24px}}code{{background:#fee2e2;padding:2px 6px;border-radius:4px;word-break:break-all}}</style>
</head><body><div class="box"><h2>로컬 서버를 시작하지 못했습니다.</h2>
<p>자세한 원인은 로그 파일을 확인해 주세요.</p><p><code>{log_path}</code></p></div></body></html>"""


# --------------------------------------------------------------------------- logging
class _LogWriter(io.TextIOBase):
    """File-like object forwarding writes to a logger (used when stdout/stderr are None)."""

    def __init__(self, level: int = logging.INFO) -> None:
        self._level = level
        self._buf = ""

    def writable(self) -> bool:
        return True

    def isatty(self) -> bool:
        return False

    def write(self, s: str) -> int:
        if not s:
            return 0
        self._buf += s
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            if line.strip():
                logger.log(self._level, line.rstrip())
        return len(s)

    def flush(self) -> None:
        if self._buf.strip():
            logger.log(self._level, self._buf.rstrip())
        self._buf = ""


def setup_desktop_logging(
    log_dir: Optional[Path] = None, *, level: int = logging.INFO
) -> Path:
    """Configure rotating file logging; make sys.stdout/stderr safe under --noconsole."""
    log_dir = Path(log_dir) if log_dir is not None else get_logs_dir()
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / LOG_FILENAME

    root = logging.getLogger()
    for h in list(root.handlers):
        if getattr(h, "_mrrdrafter_desktop", False):
            root.removeHandler(h)
            h.close()
    handler = RotatingFileHandler(
        log_path, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    handler._mrrdrafter_desktop = True  # type: ignore[attr-defined]
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    root.addHandler(handler)
    root.setLevel(level)

    if sys.stdout is None:
        sys.stdout = _LogWriter(logging.INFO)
    if sys.stderr is None:
        sys.stderr = _LogWriter(logging.ERROR)
    return log_path


def log_startup_environment(port: int) -> None:
    """Log non-sensitive runtime facts (never API keys, never case data)."""
    meddra = None
    try:
        from app.config import get_settings

        meddra = get_settings().resolved_meddra_db_path
    except Exception as exc:  # pragma: no cover - diagnostics only
        logger.warning("settings load failed: %s", type(exc).__name__)
    logger.info("mode=%s", "frozen" if is_frozen() else "dev")
    logger.info("bundle_root=%s", get_bundle_root())
    logger.info("external_root=%s", get_external_root())
    logger.info(".env exists=%s", get_env_file_path().exists())
    logger.info("meddra.db exists=%s", bool(meddra and Path(meddra).exists()))
    logger.info("port=%s", port)


# --------------------------------------------------------------------------- single instance
def acquire_single_instance_lock(mutex_name: str = SINGLE_INSTANCE_MUTEX) -> tuple[Any, bool]:
    """Acquire a Windows named mutex. Returns ``(handle, already_running)``."""
    if sys.platform != "win32":
        return None, False
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        handle = kernel32.CreateMutexW(None, False, mutex_name)
        last_error = kernel32.GetLastError()
        if last_error == _ERROR_ALREADY_EXISTS:
            if handle:
                kernel32.CloseHandle(ctypes.c_void_p(handle))
            return None, True
        return handle, False
    except Exception:  # pragma: no cover - never block startup on lock failure
        logger.exception("single-instance lock failed; continuing without lock")
        return None, False


def release_single_instance_lock(handle: Any) -> None:
    if not handle or sys.platform != "win32":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.ReleaseMutex(ctypes.c_void_p(handle))
        kernel32.CloseHandle(ctypes.c_void_p(handle))
    except Exception:  # pragma: no cover
        logger.exception("single-instance lock release failed")


def focus_existing_window(title: str = APP_TITLE) -> bool:
    """Restore & foreground an already-open app window. Returns False if none found."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, title)
        if not hwnd:
            return False
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:  # pragma: no cover
        return False


def notify_already_running() -> None:
    if focus_existing_window(APP_TITLE):
        return
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(
            None,
            "MRRDrafter 0.2가 이미 실행 중입니다.\n잠시 후 기존 창을 확인해 주세요.",
            APP_TITLE,
            0x40,  # MB_OK | MB_ICONINFORMATION
        )
    except Exception:  # pragma: no cover
        pass


# --------------------------------------------------------------------------- port
def find_free_port(preferred: int = PREFERRED_PORT, host: str = HOST) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((host, preferred))
            return preferred
        except OSError:
            pass
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return int(s.getsockname()[1])


# --------------------------------------------------------------------------- download helpers
_CD_STAR_RE = re.compile(r"filename\*\s*=\s*([^;]+)", re.IGNORECASE)
_CD_PLAIN_RE = re.compile(r'filename\s*=\s*("([^"]*)"|[^;]+)', re.IGNORECASE)

_FILE_TYPES: dict[str, str] = {
    ".docx": "Word 문서 (*.docx)",
    ".xml": "XML 파일 (*.xml)",
    ".xlsx": "Excel 통합 문서 (*.xlsx)",
    ".pdf": "PDF 파일 (*.pdf)",
    ".json": "JSON 파일 (*.json)",
}


def _safe_filename(name: str) -> str:
    name = name.replace("\\", "/").split("/")[-1]
    name = re.sub(r'[<>:"|?*\x00-\x1f]', "_", name).strip(" .")
    return name


def parse_content_disposition_filename(header: Optional[str]) -> str:
    """Extract filename from Content-Disposition (RFC 5987 ``filename*`` preferred)."""
    if not header:
        return ""
    m = _CD_STAR_RE.search(header)
    if m:
        value = m.group(1).strip().strip('"')
        parts = value.split("'", 2)
        if len(parts) == 3:
            charset = parts[0] or "utf-8"
            try:
                return _safe_filename(unquote(parts[2], encoding=charset))
            except (LookupError, UnicodeDecodeError):
                pass
        else:
            return _safe_filename(unquote(value))
    m = _CD_PLAIN_RE.search(header)
    if m:
        raw = m.group(2) if m.group(2) is not None else m.group(1)
        return _safe_filename(raw.strip().strip('"'))
    return ""


def file_types_for(filename: str) -> tuple[str, ...]:
    ext = Path(filename).suffix.lower()
    types: list[str] = []
    if ext in _FILE_TYPES:
        types.append(f"{_FILE_TYPES[ext].split(' (')[0]} (*{ext})")
    types.append("All files (*.*)")
    return tuple(types)


def _normalize_dialog_result(result: Any) -> Optional[str]:
    if not result:
        return None
    if isinstance(result, (list, tuple)):
        result = result[0] if result else None
    return str(result) if result else None


class DesktopBridge:
    """Exposed to JavaScript via pywebview ``js_api``.

    IMPORTANT: pywebview recursively introspects every non-underscore attribute on
    ``js_api`` to expose nested objects to JS. Keep ALL internal state (especially
    ``_window``!) prefixed with ``_`` so pywebview never walks into the native
    WinForms/WebView2 object graph (which causes infinite recursion and UI freeze).
    """

    def __init__(self, port: int, host: str = HOST) -> None:
        self._port = port
        self._host = host
        self._window: Any = None

    def _resolve_url(self, url: str) -> Optional[str]:
        base = f"http://{self._host}:{self._port}"
        if not isinstance(url, str) or not url:
            return None
        if url.startswith("/") and not url.startswith("//"):
            return base + url if url.startswith("/api/") else None
        parsed = urlparse(url)
        if (
            parsed.scheme == "http"
            and parsed.hostname == self._host
            and parsed.port == self._port
            and not parsed.username
        ):
            return url
        return None

    def save_download(self, url: str, suggested_filename: str = "") -> dict:
        try:
            full_url = self._resolve_url(url)
            if full_url is None:
                return {"ok": False, "error": "허용되지 않은 다운로드 주소입니다."}
            with urllib.request.urlopen(full_url, timeout=120) as resp:  # noqa: S310 - loopback only
                data = resp.read()
                cd = resp.headers.get("Content-Disposition")
            filename = (
                parse_content_disposition_filename(cd)
                or _safe_filename(suggested_filename or "")
                or _safe_filename(unquote(Path(urlparse(full_url).path).name))
                or "download"
            )
            if self._window is None:
                return {"ok": False, "error": "앱 창이 준비되지 않았습니다."}
            import webview  # lazy: GUI dependency only needed at runtime

            save_type = getattr(
                getattr(webview, "FileDialog", None),
                "SAVE",
                getattr(webview, "SAVE_DIALOG", 20),
            )
            chosen = _normalize_dialog_result(
                self._window.create_file_dialog(
                    save_type, save_filename=filename, file_types=file_types_for(filename)
                )
            )
            if not chosen:
                return {"ok": False, "cancelled": True}
            dest = Path(chosen)
            dest.write_bytes(data)
            logger.info("saved download: %s (%d bytes)", dest.name, len(data))
            return {"ok": True, "saved_path": str(dest), "filename": dest.name}
        except urllib.error.HTTPError as exc:
            logger.warning("download HTTP error: %s", exc.code)
            return {"ok": False, "error": f"서버 오류 (HTTP {exc.code})"}
        except Exception as exc:
            logger.exception("save_download failed")
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


# --------------------------------------------------------------------------- server
def start_server(fastapi_app: Any, port: int) -> tuple[Any, threading.Thread]:
    import uvicorn

    config = uvicorn.Config(
        fastapi_app, host=HOST, port=port, log_config=None, access_log=False
    )
    server = uvicorn.Server(config)
    # Signal handlers can only be installed from the main thread.
    server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
    thread = threading.Thread(target=server.run, name="uvicorn", daemon=True)
    thread.start()
    return server, thread


def wait_for_health(port: int, timeout: float = 20.0) -> bool:
    url = f"http://{HOST}:{port}/api/health"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.3)
    return False


def main() -> int:
    log_path = setup_desktop_logging()
    mutex_handle, already_running = acquire_single_instance_lock()
    if already_running:
        logger.info("duplicate instance detected; activating existing window and exiting")
        notify_already_running()
        logging.shutdown()
        return 0
    port = find_free_port(PREFERRED_PORT, HOST)
    log_startup_environment(port)

    state: dict[str, Any] = {"server": None, "thread": None, "closing": False}
    try:
        import webview

        if not is_frozen():
            os.chdir(_THIS_DIR)

        bridge = DesktopBridge(port)
        window = webview.create_window(
            APP_TITLE,
            html=LOADING_HTML,
            js_api=bridge,
            width=1360,
            height=880,
            min_size=(1024, 700),
        )
        bridge._window = window

        def on_closed() -> None:
            state["closing"] = True
            srv = state.get("server")
            if srv is not None:
                srv.should_exit = True

        window.events.closed += on_closed

        def on_webview_ready(win: Any) -> None:
            try:
                # Import FastAPI app & start Uvicorn in background thread so the
                # loading window appears immediately instead of stalling 4-5s.
                from app.main import app as fastapi_app  # direct object: no dynamic string import

                if state["closing"]:
                    return
                server, thread = start_server(fastapi_app, port)
                state["server"] = server
                state["thread"] = thread
                if state["closing"]:
                    server.should_exit = True
                    return
                if wait_for_health(port, 25.0):
                    if not state["closing"]:
                        win.load_url(f"http://{HOST}:{port}")
                else:
                    logger.error("server health check timed out")
                    if not state["closing"]:
                        win.load_html(ERROR_HTML_TEMPLATE.format(log_path=str(log_path)))
            except Exception:
                logger.exception("background startup failed")
                if not state["closing"]:
                    win.load_html(ERROR_HTML_TEMPLATE.format(log_path=str(log_path)))

        gui = "edgechromium" if sys.platform == "win32" else None
        if sys.platform == "win32":
            try:
                import ctypes

                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MRRDrafter.Desktop.0.2")
            except Exception:
                pass
        icon_path = get_app_icon_path()
        icon_arg = str(icon_path) if icon_path.is_file() else None
        webview.start(on_webview_ready, window, gui=gui, icon=icon_arg)
        return 0
    except Exception:
        logger.exception("desktop launcher failed")
        return 1
    finally:
        release_single_instance_lock(mutex_handle)
        srv = state.get("server")
        thr = state.get("thread")
        if srv is not None:
            srv.should_exit = True
        if thr is not None:
            thr.join(timeout=5)
        logging.shutdown()


if __name__ == "__main__":
    rc = main()
    # On Windows, pythonnet / WebView2 COM threads can keep interpreter teardown
    # hanging after Uvicorn & logging have already shut down cleanly.
    if is_frozen():
        os._exit(rc)
    sys.exit(rc)
