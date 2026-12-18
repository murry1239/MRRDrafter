"""Desktop (.exe) runtime: frozen-mode paths, launcher helpers, download bridge, logging."""

from __future__ import annotations

import logging
import socket
import sys
import types
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import runtime_paths as rp  # noqa: E402
import desktop_launcher as dl  # noqa: E402


@pytest.fixture
def frozen(tmp_path, monkeypatch):
    meipass = tmp_path / "_MEI123"
    exe_dir = tmp_path / "MRRDrafter"
    meipass.mkdir()
    exe_dir.mkdir()
    exe = exe_dir / "MRRDrafter.exe"
    exe.write_bytes(b"")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(meipass), raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    return meipass, exe_dir


# ----------------------------------------------------------------- runtime_paths
def test_dev_mode_paths():
    assert rp.is_frozen() is False
    repo = Path(rp.__file__).resolve().parents[2]
    assert rp.get_bundle_root() == repo
    assert rp.get_external_root() == repo
    assert rp.get_backend_root() == repo / "backend"
    assert rp.get_static_dir() == repo / "backend" / "static"
    assert rp.get_templates_dir() == repo / "templates"
    assert rp.get_profiles_dir().is_dir()
    assert rp.get_default_mrr_template_path().name == "mrr_v0_1_default.docx"
    assert rp.get_env_search_paths() == (repo / ".env", repo / "backend" / ".env")
    assert rp.get_env_file_path() == repo / ".env"


def test_frozen_bundle_and_external_paths(frozen):
    meipass, exe_dir = frozen
    assert rp.is_frozen() is True
    assert rp.get_bundle_root() == meipass
    assert rp.get_backend_root() == meipass / "backend"
    assert rp.get_static_dir() == meipass / "backend" / "static"
    assert rp.get_templates_dir() == meipass / "templates"
    assert rp.get_profiles_dir() == meipass / "backend" / "app" / "profiles"
    assert rp.get_default_mrr_template_path() == (
        meipass / "backend" / "app" / "exporters" / "mrr" / "templates" / "mrr_v0_1_default.docx"
    )
    assert rp.get_external_root() == exe_dir
    assert rp.get_env_file_path() == exe_dir / ".env"
    assert rp.get_env_search_paths() == (exe_dir / ".env",)
    assert rp.get_logs_dir() == exe_dir / "logs"
    assert rp.resolve_external_path("data/meddra.db") == exe_dir / "data" / "meddra.db"
    abs_p = exe_dir / "x"
    assert rp.resolve_external_path(abs_p) == abs_p


def test_resolve_external_path_dev_base(tmp_path):
    assert rp.resolve_external_path("a/b", dev_base=tmp_path) == tmp_path / "a" / "b"


def test_settings_frozen_loads_external_env(frozen, monkeypatch):
    _, exe_dir = frozen
    for key in ("GEMINI_MODEL", "DATA_DIR", "MEDDRA_DB_PATH"):
        monkeypatch.delenv(key, raising=False)
    (exe_dir / ".env").write_text(
        "GEMINI_MODEL=test-model-x\nDATA_DIR=./mydata\nMEDDRA_DB_PATH=db/custom.db\n",
        encoding="utf-8",
    )
    from app.config import get_settings

    get_settings.cache_clear()
    try:
        s = get_settings()
        assert s.gemini_model == "test-model-x"
        assert s.resolved_data_dir == exe_dir / "mydata"
        assert (exe_dir / "mydata").is_dir()
        assert s.resolved_meddra_db_path == exe_dir / "db" / "custom.db"
    finally:
        get_settings.cache_clear()


def test_settings_frozen_defaults_and_custom_template(frozen, monkeypatch):
    _, exe_dir = frozen
    for key in ("DATA_DIR", "MEDDRA_DB_PATH", "CUSTOM_MRR_TEMPLATE_PATH"):
        monkeypatch.delenv(key, raising=False)
    from app.config import Settings

    s = Settings(_env_file=None)
    assert s.resolved_data_dir == exe_dir / "data"
    assert s.resolved_meddra_db_path == exe_dir / "data" / "meddra.db"
    assert s.resolved_custom_mrr_template_path is None
    s2 = Settings(_env_file=None, CUSTOM_MRR_TEMPLATE_PATH="tpl/my.docx")
    assert s2.resolved_custom_mrr_template_path == exe_dir / "tpl" / "my.docx"


# ----------------------------------------------------------------- launcher helpers
def _unused_port_candidate() -> int:
    """Pick a loopback port without pre-binding it (avoids Windows rapid-rebind race)."""
    for cand in range(41000, 41200):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.05)
            if s.connect_ex(("127.0.0.1", cand)) != 0:
                return cand
    pytest.skip("no unused loopback port available")


def test_find_free_port_preferred_and_fallback():
    free = _unused_port_candidate()
    assert dl.find_free_port(free) == free
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen(1)
        taken = busy.getsockname()[1]
        other = dl.find_free_port(taken)
        assert other != taken
        assert 0 < other < 65536


def test_parse_content_disposition_filename():
    assert dl.parse_content_disposition_filename('attachment; filename="a.xml"') == "a.xml"
    assert dl.parse_content_disposition_filename("attachment; filename=b.docx") == "b.docx"
    h = "attachment; filename=\"fallback.docx\"; filename*=UTF-8''%EA%B2%80%ED%86%A0_%EB%B3%B4%EA%B3%A0%EC%84%9C.docx"
    assert dl.parse_content_disposition_filename(h) == "검토_보고서.docx"
    assert dl.parse_content_disposition_filename(None) == ""
    assert dl.parse_content_disposition_filename('attachment; filename="../../evil.xml"') == "evil.xml"


def test_file_types_for():
    assert dl.file_types_for("x.docx")[-1] == "All files (*.*)"
    assert "*.docx" in dl.file_types_for("x.docx")[0]
    assert dl.file_types_for("x.unknown") == ("All files (*.*)",)


class _FakeResp:
    def __init__(self, data: bytes, cd: str | None):
        self._data = data
        self.headers = {"Content-Disposition": cd} if cd else {}
        self.status = 200

    def read(self):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _install_fake_webview(monkeypatch):
    fake = types.ModuleType("webview")
    fake.SAVE_DIALOG = 20
    monkeypatch.setitem(sys.modules, "webview", fake)
    return fake


class _FakeWindow:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def create_file_dialog(self, dialog_type, **kw):
        self.calls.append((dialog_type, kw))
        return self.result


def test_bridge_rejects_external_urls():
    b = dl.DesktopBridge(8123)
    b._window = _FakeWindow(None)
    for bad in (
        "http://evil.example.com/api/x",
        "http://127.0.0.1:9999/api/x",
        "https://127.0.0.1:8123/api/x",
        "//evil.com/api/x",
        "/etc/passwd",
        "file:///C:/x",
        "",
    ):
        res = b.save_download(bad)
        assert res["ok"] is False and "error" in res, bad
    assert b._window.calls == []


def test_bridge_exposes_only_save_download_to_pywebview():
    """pywebview recursively introspects every non-underscore attribute on js_api.
    Exposing window/native objects causes infinite recursion & UI freeze."""
    b = dl.DesktopBridge(8123)
    b._window = _FakeWindow(None)
    public_attrs = [name for name in dir(b) if not name.startswith("_")]
    assert public_attrs == ["save_download"]


def test_frozen_meddra_db_accepts_exe_sibling_fallback(frozen):
    _, exe_dir = frozen
    from app.config import Settings

    s = Settings(_env_file=None)
    # Default when neither exists -> <exe_dir>/data/meddra.db
    assert s.resolved_meddra_db_path == exe_dir / "data" / "meddra.db"
    # Fallback when user places meddra.db directly beside MRRDrafter.exe
    sibling = exe_dir / "meddra.db"
    sibling.write_bytes(b"sqlite")
    assert s.resolved_meddra_db_path == sibling
    # Primary <exe_dir>/data/meddra.db wins when both exist
    primary = exe_dir / "data" / "meddra.db"
    primary.parent.mkdir(parents=True, exist_ok=True)
    primary.write_bytes(b"sqlite")
    assert s.resolved_meddra_db_path == primary


def test_bridge_saves_to_dialog_destination(tmp_path, monkeypatch):
    _install_fake_webview(monkeypatch)
    seen = {}

    def fake_urlopen(url, timeout=0):
        seen["url"] = url
        return _FakeResp(b"PAYLOAD", "attachment; filename*=UTF-8''%EA%B0%80.xml")

    monkeypatch.setattr(dl.urllib.request, "urlopen", fake_urlopen)
    dest = tmp_path / "out.xml"
    b = dl.DesktopBridge(8123)
    b._window = _FakeWindow((str(dest),))  # tuple shape
    res = b.save_download("/api/cases/X/export/e2b-xml", "fallback.xml")
    assert seen["url"] == "http://127.0.0.1:8123/api/cases/X/export/e2b-xml"
    assert res == {"ok": True, "saved_path": str(dest), "filename": "out.xml"}
    assert dest.read_bytes() == b"PAYLOAD"
    dialog_type, kw = b._window.calls[0]
    assert dialog_type == 20
    assert kw["save_filename"] == "가.xml"

    # absolute loopback URL with the right port + plain string result
    dest2 = tmp_path / "o2.docx"
    b._window = _FakeWindow(str(dest2))
    assert b.save_download("http://127.0.0.1:8123/api/x", "n.docx")["ok"] is True
    assert dest2.read_bytes() == b"PAYLOAD"


def test_bridge_cancelled(monkeypatch):
    _install_fake_webview(monkeypatch)
    monkeypatch.setattr(dl.urllib.request, "urlopen", lambda url, timeout=0: _FakeResp(b"x", None))
    b = dl.DesktopBridge(8123)
    b._window = _FakeWindow(None)
    assert b.save_download("/api/x", "a.pdf") == {"ok": False, "cancelled": True}


def test_setup_desktop_logging_and_none_streams(frozen, monkeypatch):
    _, exe_dir = frozen
    root = logging.getLogger()
    saved_handlers = list(root.handlers)
    saved_level = root.level
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    try:
        log_path = dl.setup_desktop_logging()
        assert log_path == exe_dir / "logs" / "mrrdrafter.log"
        assert sys.stdout is not None and sys.stderr is not None
        assert sys.stdout.isatty() is False
        print("hello-from-noconsole", file=sys.stdout, flush=True)
        dl.logger.info("direct-log-line")
        for h in root.handlers:
            h.flush()
        text = log_path.read_text(encoding="utf-8")
        assert "hello-from-noconsole" in text
        assert "direct-log-line" in text
    finally:
        for h in list(root.handlers):
            if h not in saved_handlers:
                root.removeHandler(h)
                h.close()
        root.setLevel(saved_level)
