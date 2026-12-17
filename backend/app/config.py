"""Environment-driven settings. Secrets stay in the environment, never in code."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# Repo root, so `python main.py` from backend/ still reads the project .env and ./data.
_REPO_ROOT = Path(__file__).resolve().parents[2]


def normalize_database_url(url: str) -> str:
    """Accept postgres URLs from Supabase and local Postgres and force the asyncpg driver."""
    value = url.strip()
    if value.startswith("postgresql+asyncpg://"):
        rewritten = value
    elif value.startswith("postgres://"):
        rewritten = "postgresql+asyncpg://" + value[len("postgres://") :]
    elif value.startswith("postgresql://"):
        rewritten = "postgresql+asyncpg://" + value[len("postgresql://") :]
    else:
        rewritten = value
    if "sslmode=" in rewritten:
        rewritten = rewritten.replace("sslmode=", "ssl=")
    return rewritten


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(_REPO_ROOT / ".env"), ".env"),
        extra="ignore",
        env_file_encoding="utf-8",
    )

    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    gemini_fallback_model: str = ""
    gemini_embed_pace_seconds: float = 0.25
    gemini_embed_retry_limit: int = 5
    # Text-LLM provider for the router fallback, generation, verifier, and suggest-actions.
    # "openai" uses openai_model through the OpenAI SDK; "gemini" keeps gemini_model.
    # Embeddings stay on Gemini and reranking stays on Cohere either way.
    llm_provider: Literal["gemini", "openai"] = "openai"
    openai_api_key: str = ""
    openai_model: str = "gpt-6.2-sol"
    # gpt-6.2-sol accepts low, medium, high, xhigh, max. Empty uses the model default.
    openai_reasoning_effort: str = "low"
    embedding_model: str = "gemini-embedding-2"
    embedding_dimensionality: int = 768

    typesafe_api_key: str = ""
    typesafe_model: str = "jev-latest"
    typesafe_base_url: str = "https://api.typesafe.ai"
    decision_confidence_threshold: float = 0.6

    database_url: str = "postgresql+asyncpg://reps:reps@localhost:5432/reps"
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str = ""
    qdrant_collection: str = "reps_chunks"

    cors_origins: str = "http://localhost:8080,http://localhost:5173"
    data_dir: str = "./data"
    ingest_on_startup: bool = False
    rate_limit_per_minute: int = 60
    search_rate_limit_per_minute: int = 20
    max_body_bytes: int = 1_048_576
    llm_timeout_seconds: float = 30.0
    # astream does not honor llm_timeout_seconds. This bounds the whole generation call.
    stream_timeout_seconds: float = 45.0
    # Wall clock for one search: routing, retrieval, verification, streaming, and the trace write.
    request_timeout_seconds: float = 90.0
    qdrant_timeout_seconds: float = 20.0
    log_level: str = "INFO"

    retrieval_prefetch_limit: int = 50
    retrieval_result_limit: int = 8
    rerank_top_n: int = 8
    rerank_score_floor: float | None = None
    cohere_api_key: str = ""
    cohere_rerank_model: str = "rerank-v5.0-pro"
    cohere_rerank_timeout_seconds: float = 2.0
    hnsw_ef: int = 64

    # Gemini 3.8 Flash: 1,048,576 input tokens, 65,536 output tokens.
    gemini_input_token_limit: int = 1_048_576
    gemini_output_token_reserve: int = 65_536
    context_budget_ratio: float = 0.9
    recent_messages_to_keep: int = 4
    checkpoint_database_url: str = ""

    # Per-tenant HNSW. m=0 disables the global graph; payload_m builds one graph per company.
    hnsw_m: int = 0
    hnsw_payload_m: int = 16

    @field_validator("database_url")
    @classmethod
    def _rewrite_database_url(cls, value: str) -> str:
        return normalize_database_url(value)

    @field_validator("rerank_score_floor", mode="before")
    @classmethod
    def _empty_floor(cls, value):
        if value is None or value == "":
            return None
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def data_path(self) -> Path:
        path = Path(self.data_dir)
        if not path.is_absolute():
            path = _REPO_ROOT / path
        return path.resolve()

    @property
    def database_path(self) -> Path:
        return self.data_path / "database"

    @property
    def assets_path(self) -> Path:
        return self.data_path / "assets"

    @property
    def raw_path(self) -> Path:
        return self.data_path / "raw_assets"

    def llm_ready(self) -> bool:
        """True when the configured text-LLM provider has its API key."""
        if self.llm_provider == "openai":
            return bool(self.openai_api_key)
        return bool(self.gemini_api_key)

    def token_budget(self) -> int:
        usable = self.gemini_input_token_limit - self.gemini_output_token_reserve
        return max(1, int(usable * self.context_budget_ratio))

    def checkpoint_url(self) -> str:
        """psycopg URL for the LangGraph Postgres checkpointer."""
        if self.checkpoint_database_url.strip():
            return self.checkpoint_database_url.strip()
        url = self.database_url
        prefix = "postgresql+asyncpg://"
        if url.startswith(prefix):
            url = "postgresql://" + url[len(prefix) :]
        if "ssl=" in url and "sslmode=" not in url:
            url = url.replace("ssl=", "sslmode=")
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()
