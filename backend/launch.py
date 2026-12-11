"""Cross-platform launcher for MRRDrafter 0.1 unified FastAPI server.

Starts Uvicorn on http://127.0.0.1:8000 and automatically opens the user's
default web browser as soon as /api/health responds 200 OK.
"""

from __future__ import annotations

import os
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

import uvicorn


BACKEND_DIR = Path(__file__).resolve().parent
HOST = "127.0.0.1"
PORT = 8000
URL = f"http://{HOST}:{PORT}"


def _open_browser_when_ready() -> None:
    health_url = f"{URL}/api/health"
    for _ in range(40):
        time.sleep(0.5)
        try:
            with urllib.request.urlopen(health_url, timeout=1) as resp:
                if resp.status == 200:
                    print(f"\n[OK] Server is ready! Opening browser: {URL}\n", flush=True)
                    webbrowser.open(URL)
                    return
        except Exception:
            continue
    print(f"\n[INFO] Open this URL in your browser: {URL}\n", flush=True)


def main() -> None:
    os.chdir(BACKEND_DIR)
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))

    print("============================================================", flush=True)
    print("  MRRDrafter 0.1 Server Starting...", flush=True)
    print(f"  Web UI : {URL}", flush=True)
    print(f"  API Doc: {URL}/docs", flush=True)
    print("  Press Ctrl+C or close this window to stop the server.", flush=True)
    print("============================================================\n", flush=True)

    threading.Thread(target=_open_browser_when_ready, daemon=True).start()
    uvicorn.run("app.main:app", host=HOST, port=PORT, reload=False)


if __name__ == "__main__":
    main()
