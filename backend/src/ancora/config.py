"""Runtime configuration, read from environment variables (and an optional .env file)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ANCORA_",
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- General ---------------------------------------------------------------------------
    env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    log_json: bool = False
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:8080"]

    # --- Infrastructure --------------------------------------------------------------------
    database_url: str = "postgresql+asyncpg://ancora:ancora@localhost:5433/ancora"
    redis_url: str = "redis://localhost:6380/0"
    storage_dir: Path = Path("./data/uploads")
    max_upload_mb: int = 100

    # --- Auth ------------------------------------------------------------------------------
    # Bootstrap key with full access. Use it to create scoped keys, then keep it secret.
    admin_api_key: SecretStr = SecretStr("dev-admin-key-change-me")
    rate_limit_per_minute: int = 120

    # --- Ingestion -------------------------------------------------------------------------
    chunk_size: int = 1000  # characters
    chunk_overlap: int = 150  # characters
    embedding_batch_size: int = 32
    worker_concurrency: int = 4
    job_timeout_seconds: int = 60 * 30
    job_max_tries: int = 3

    # --- Embeddings ------------------------------------------------------------------------
    embedding_provider: Literal["fastembed", "voyage", "fake"] = "fastembed"
    embedding_model: str = "intfloat/multilingual-e5-large"
    embedding_dim: int = 1024
    # Prefixes some models were trained with (E5 family). Empty means "auto-detect".
    embedding_query_prefix: str | None = None
    embedding_passage_prefix: str | None = None
    model_cache_dir: Path = Path("./data/models")
    voyage_api_key: SecretStr | None = None

    # --- Retrieval -------------------------------------------------------------------------
    fts_config: str = "simple"  # Postgres text search config used for keyword search
    retrieval_candidates: int = 40  # per retriever, before fusion
    top_k: int = 8  # chunks handed to the LLM
    reranker_model: str | None = "BAAI/bge-reranker-v2-m3-int8"  # empty disables reranking
    min_relevance: float = 0.0  # drop chunks below this (reranker or cosine) score

    # --- Generation ------------------------------------------------------------------------
    llm_provider: Literal["anthropic", "extractive"] = "anthropic"
    # Read without the ANCORA_ prefix. When empty, the SDK falls back to its own credential
    # chain (ANTHROPIC_AUTH_TOKEN, an `ant auth login` profile...).
    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
    llm_model: str = "claude-opus-5-5"
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    llm_max_tokens: int = 16000
    llm_server_fallback: bool = True  # re-run declined requests on a fallback model
    history_turns: int = 6  # previous messages sent with each question
    no_answer_message: str = (
        "I couldn't find that in the documents available to me. "
        "Could you rephrase the question or give more detail?"
    )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_test(self) -> bool:
        return self.env == "test"

    @property
    def query_prefix(self) -> str:
        if self.embedding_query_prefix is not None:
            return self.embedding_query_prefix
        return "query: " if "e5" in self.embedding_model.lower() else ""

    @property
    def passage_prefix(self) -> str:
        if self.embedding_passage_prefix is not None:
            return self.embedding_passage_prefix
        return "passage: " if "e5" in self.embedding_model.lower() else ""

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    supported_extensions: tuple[str, ...] = Field(
        default=(".pdf", ".docx", ".txt", ".md", ".markdown", ".html", ".htm", ".csv", ".json")
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
