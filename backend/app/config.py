"""Application configuration loaded from environment variables (.env)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.runtime_paths import (
    get_backend_root,
    get_env_search_paths,
    get_external_root,
    is_frozen,
    resolve_external_path,
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM configuration (defaults to Google Gemini free tier, matching AraBoJaPV)
    llm_provider: Literal["gemini", "openai", "anthropic", "mock"] = Field(
        default="gemini",
        alias="LLM_PROVIDER",
    )
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-3.5-flash-lite", alias="GEMINI_MODEL")

    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    openai_model: str = Field(default="gpt-4o-mini", alias="OPENAI_MODEL")

    anthropic_api_key: str = Field(default="", alias="ANTHROPIC_API_KEY")
    anthropic_model: str = Field(default="claude-3-5-sonnet-latest", alias="ANTHROPIC_MODEL")

    # PubMed NCBI E-utilities
    ncbi_email: str = Field(default="mrrdrafter@example.com", alias="NCBI_EMAIL")
    ncbi_api_key: str = Field(default="", alias="NCBI_API_KEY")
    ncbi_tool_name: str = Field(default="MRRDrafter_0.2", alias="NCBI_TOOL_NAME")
    pubmed_max_results: int = Field(default=8, alias="PUBMED_MAX_RESULTS")

    # 로컬 AI (Ollama) — 마지막 서술문(narrative) 단계에서만 사용. 주소는 본인 PC(127.0.0.1)만 허용.
    ollama_base_url: str = Field(default="http://127.0.0.1:11434", alias="OLLAMA_BASE_URL")
    ollama_model: str = Field(default="qwen3:4b-instruct", alias="OLLAMA_MODEL")  # 비사고(instruct) 모델 권장. ":cloud" 태그는 차단됨

    # 선택 문헌 오픈액세스 원문 조회(Unpaywall은 이메일 파라미터 필수). 전송되는 것은 공개 DOI/PMID뿐.
    unpaywall_email: str = Field(default="", alias="UNPAYWALL_EMAIL")

    # Consensus Official REST API
    consensus_api_key: str = Field(default="", alias="CONSENSUS_API_KEY")

    # Server & storage
    backend_host: str = Field(default="127.0.0.1", alias="BACKEND_HOST")
    backend_port: int = Field(default=8000, alias="BACKEND_PORT")
    cors_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173",
        alias="CORS_ORIGINS",
    )
    data_dir: str = Field(default="./data", alias="DATA_DIR")
    meddra_db_path: str = Field(default="data/meddra.db", alias="MEDDRA_DB_PATH")
    custom_mrr_template_path: str = Field(default="", alias="CUSTOM_MRR_TEMPLATE_PATH")

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def resolved_data_dir(self) -> Path:
        path = Path(self.data_dir)
        if not path.is_absolute():
            if is_frozen():
                path = get_external_root() / path  # <exe_dir>/data (never inside _MEIPASS)
            else:
                path = get_backend_root() / path
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def resolved_meddra_db_path(self) -> Path:
        raw = (self.meddra_db_path or "data/meddra.db").strip()
        p = Path(raw)
        if p.is_absolute():
            return p
        if is_frozen():
            # Primary: <exe_dir>/data/meddra.db; fallback: <exe_dir>/meddra.db (beside MRRDrafter.exe)
            primary = get_external_root() / p
            if primary.exists():
                return primary
            sibling = get_external_root() / p.name
            if sibling.exists():
                return sibling
            return primary
        # Resolve relative to project root (<MRRDrafter>/data/meddra.db)
        primary = get_external_root() / p
        if primary.exists():
            return primary
        # Graceful fallback if user copied meddra.db into backend/data/meddra.db
        backend_alt = get_backend_root() / p
        if backend_alt.exists():
            return backend_alt
        return primary

    @property
    def resolved_custom_mrr_template_path(self) -> Path | None:
        """Custom MRR template path (relative paths resolve beside the .exe / repo root)."""
        raw = (self.custom_mrr_template_path or "").strip()
        if not raw:
            return None
        return resolve_external_path(raw)

    def has_active_llm_key(self) -> bool:
        if self.llm_provider == "gemini":
            return bool(self.gemini_api_key.strip())
        if self.llm_provider == "openai":
            return bool(self.openai_api_key.strip())
        if self.llm_provider == "anthropic":
            return bool(self.anthropic_api_key.strip())
        return False


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings(_env_file=tuple(str(p) for p in get_env_search_paths()))
