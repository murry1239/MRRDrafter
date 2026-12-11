"""MRRDrafter_0.1 FastAPI Backend Entry Point."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes_cases import router as cases_router
from app.api.routes_export import router as export_router
from app.api.routes_pubmed import router as pubmed_router
from app.config import get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="MRRDrafter_0.1 API",
        description="CDMS SAE PDF -> ICH E2B(R3) Extraction, PubMed Evidence Screening, HITL Review, MRR (.docx) & E2B(R3) (.xml) Generator",
        version="0.1.0",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list + ["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-E2B-Valid", "X-E2B-Error-Count", "X-E2B-Warning-Count", "Content-Disposition"],
    )

    app.include_router(cases_router)
    app.include_router(pubmed_router)
    app.include_router(export_router)

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "MRRDrafter_0.1"}

    return app


app = create_app()
