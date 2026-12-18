# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for the MRRDrafter standalone Windows desktop app (--onedir, --noconsole).
# Build:  build_exe.bat   (or: pyinstaller --clean --noconfirm build_exe.spec)
#
# Runtime assets bundled READ-ONLY. User-writable files (.env, data/, logs/, meddra.db)
# are NEVER bundled; they live beside MRRDrafter.exe (see backend/app/runtime_paths.py).
import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = os.path.abspath(SPECPATH)

datas = [
    (os.path.join(ROOT, 'backend', 'static'), 'backend/static'),
    (os.path.join(ROOT, 'backend', 'assets'), 'backend/assets'),
    (os.path.join(ROOT, 'templates'), 'templates'),
    (os.path.join(ROOT, 'backend', 'app', 'profiles'), 'backend/app/profiles'),
    (os.path.join(ROOT, 'backend', 'app', 'exporters', 'mrr', 'templates'),
     'backend/app/exporters/mrr/templates'),
]
# Third-party package data (best effort; skipped when a package is absent)
for _pkg in ('docxtpl', 'docx', 'pdfplumber', 'pdfminer', 'reportlab', 'webview',
             'google.genai', 'certifi'):
    try:
        datas += collect_data_files(_pkg)
    except Exception:
        pass

hiddenimports = [
    'uvicorn', 'uvicorn.logging', 'uvicorn.loops', 'uvicorn.loops.auto',
    'uvicorn.protocols', 'uvicorn.protocols.http', 'uvicorn.protocols.http.auto',
    'uvicorn.protocols.http.h11_impl', 'uvicorn.protocols.websockets',
    'uvicorn.protocols.websockets.auto', 'uvicorn.lifespan', 'uvicorn.lifespan.on',
    'fastapi', 'starlette', 'pydantic', 'pydantic_settings',
    'multipart', 'python_multipart', 'dotenv', 'httpx',
    'pdfplumber', 'pdfminer', 'fitz', 'pymupdf',
    'docx', 'docxtpl', 'jinja2', 'openpyxl', 'lxml', 'lxml.etree', 'reportlab', 'yaml',
    'webview', 'clr',  # clr = pythonnet (Edge WebView2 on Windows)
    'google.genai', 'openai', 'anthropic',
]
hiddenimports += collect_submodules('app')
hiddenimports += collect_submodules('webview')

a = Analysis(
    [os.path.join(ROOT, 'backend', 'desktop_launcher.py')],
    pathex=[os.path.join(ROOT, 'backend')],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=['pytest', '_pytest', 'tkinter', 'matplotlib'],
    noarchive=False,
)
pyz = PYZ(a.pure)

_ICON_PATH = os.path.join(ROOT, 'backend', 'assets', 'mrrdrafter.ico')

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,   # onedir (NOT onefile)
    name='MRRDrafter',
    icon=_ICON_PATH if os.path.isfile(_ICON_PATH) else None,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,           # --noconsole
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name='MRRDrafter',
)
