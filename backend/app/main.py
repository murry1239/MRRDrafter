"""MRRDrafter_0.1 FastAPI Backend Entry Point (also serves pre-built React UI on /)."""

from __future__ import annotations

import traceback
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes_cases import router as cases_router
from app.api.routes_export import router as export_router
from app.api.routes_meddra import router as meddra_router
from app.api.routes_pubmed import router as pubmed_router
from app.api.routes_references import router as references_router
from app.api.routes_settings import router as settings_router
from app.config import get_settings
from app.runtime_paths import get_static_dir


STATIC_DIR = get_static_dir()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="MRRDrafter_0.2 API",
        description="Zero-AI Local CDMS SAE (PDF/Excel) -> ICH E2B(R3) XML & PV08B-V03 MRR (.docx) + Offline MedDRA 29.1 + Literature-Only AI Translation",
        version="0.2.0",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list + ["http://localhost:8000", "http://127.0.0.1:8000"],
        allow_origin_regex=r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-E2B-Valid", "X-E2B-Error-Count", "X-E2B-Warning-Count", "Content-Disposition"],
    )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        traceback.print_exc()
        return JSONResponse(
            status_code=500,
            content={"detail": f"서버 처리 오류 ({type(exc).__name__}): {exc}"},
        )

    app.include_router(cases_router)
    app.include_router(meddra_router)
    app.include_router(pubmed_router)
    app.include_router(references_router)
    app.include_router(export_router)
    app.include_router(settings_router)

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "MRRDrafter_0.2"}

    # Serve pre-built React frontend bundle directly from FastAPI so end-users do not need Node.js
    if STATIC_DIR.exists() and (STATIC_DIR / "index.html").exists():
        assets_dir = STATIC_DIR / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def serve_spa(full_path: str):
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = STATIC_DIR / full_path
            if full_path and candidate.is_file():
                return FileResponse(str(candidate))
            return FileResponse(str(STATIC_DIR / "index.html"))

    return app


app = create_app()
