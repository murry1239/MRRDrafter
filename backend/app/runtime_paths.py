"""Runtime path helpers that work in both normal Python (dev) and PyInstaller (frozen) modes.

* Bundle paths  – read-only assets shipped inside the app (static UI, templates, YAML profiles).
* External paths – user-writable files that live beside ``MRRDrafter.exe`` (.env, data/, logs/).

No network access and no business logic here; pure path resolution.
"""

from __future__ import annotations

import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _repo_root() -> Path:
    # backend/app/runtime_paths.py -> <repo>
    return Path(__file__).resolve().parents[2]


def get_bundle_root() -> Path:
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return _repo_root()


def get_external_root() -> Path:
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return _repo_root()


def get_backend_root() -> Path:
    if is_frozen():
        bundle = get_bundle_root()
        nested = bundle / "backend"
        if nested.exists() or not (bundle / "static").exists():
            return nested
        return bundle  # static/ placed at bundle top-level
    return Path(__file__).resolve().parent.parent


def get_static_dir() -> Path:
    return get_backend_root() / "static"


def get_templates_dir() -> Path:
    return get_bundle_root() / "templates"


def get_uploaded_mrr_template_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "mrr_template"


def get_profiles_dir() -> Path:
    return get_backend_root() / "app" / "profiles"


def get_default_mrr_template_path() -> Path:
    return get_backend_root() / "app" / "exporters" / "mrr" / "templates" / "mrr_v0_1_default.docx"


def get_app_icon_path() -> Path:
    return get_backend_root() / "assets" / "mrrdrafter.ico"


def get_env_file_path() -> Path:
    return get_external_root() / ".env"


def get_env_search_paths() -> tuple[Path, ...]:
    if is_frozen():
        return (get_external_root() / ".env",)
    return (get_external_root() / ".env", get_backend_root() / ".env")


def get_logs_dir() -> Path:
    return get_external_root() / "logs"


def resolve_external_path(raw: str | Path, *, dev_base: Path | None = None) -> Path:
    """Resolve a user-supplied path. Absolute paths pass through unchanged.

    Relative paths resolve against the folder beside the .exe when frozen, otherwise
    against ``dev_base`` (default: repository root).
    """
    p = Path(raw)
    if p.is_absolute():
        return p
    if is_frozen():
        return get_external_root() / p
    return (dev_base if dev_base is not None else get_external_root()) / p
