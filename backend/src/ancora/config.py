"""Runtime configuration, read from environment variables (and an optional .env file)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, computed_field, field_validator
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
    # fastembed runs locally; voyage and openai use the API keys set below.
    embedding_provider: Literal["fastembed", "openai", "voyage", "fake"] = "fastembed"
    # For openai use e.g. text-embedding-3-large (shortened to embedding_dim).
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
    # Default provider for answers. Each knowledge base can override provider and model.
    # Providers authenticate only with the API keys below; nothing else is read.
    llm_provider: Literal["anthropic", "openai", "extractive"] = "anthropic"
    llm_max_tokens: int = 16000

    # Anthropic (Claude). Key read from ANCORA_ANTHROPIC_API_KEY or ANTHROPIC_API_KEY.
    anthropic_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("ANCORA_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY")
    )
    anthropic_model: str = "claude-opus-5-5"
    anthropic_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    anthropic_server_fallback: bool = True  # re-run declined requests on a fallback model

    # OpenAI, or any OpenAI-compatible server via openai_base_url (Azure, OpenRouter, vLLM,
    # Ollama...). Key read from ANCORA_OPENAI_API_KEY or OPENAI_API_KEY.
    openai_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("ANCORA_OPENAI_API_KEY", "OPENAI_API_KEY")
    )
    openai_base_url: str | None = None
    openai_model: str = "gpt-6.2-sol"
    # Sent as reasoning_effort; leave empty for models/servers that don't accept it.
    openai_reasoning_effort: str | None = "low"

    history_turns: int = 6  # previous messages sent with each question
    no_answer_message: str = (
        "I couldn't find that in the documents available to me. "
        "Could you rephrase the question or give more detail?"
    )

    @field_validator(
        "anthropic_api_key",
        "openai_api_key",
        "voyage_api_key",
        "openai_base_url",
        "openai_reasoning_effort",
        mode="before",
    )
    @classmethod
    def _blank_is_none(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    def secret(self, name: str) -> str | None:
        value = getattr(self, name)
        return value.get_secret_value() if value else None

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
