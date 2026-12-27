from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


_PACKAGE_DIR = Path(__file__).resolve().parent
_BUNDLED = _PACKAGE_DIR / "_bundled"


def _env_aliases(name: str) -> AliasChoices:
    return AliasChoices(f"DEVSTUDIO_{name}", f"DEV_AGENT_{name}")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="DEVSTUDIO_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Paths & Database
    db_path: str = Field(default="./data/devstudio.db", validation_alias=_env_aliases("DB_PATH"))
    pgvector_dsn: str = Field(default="", validation_alias=_env_aliases("PGVECTOR_DSN"))
    test_pgvector: bool = Field(default=False, validation_alias=_env_aliases("TEST_PGVECTOR"))

    # Bare model IDs use this protocol. Each explicit connection owns its credentials.
    llm_provider: Literal["openai", "anthropic"] = Field(default="openai", validation_alias=_env_aliases("LLM_PROVIDER"))
    openai_api_key: str = Field(default="", repr=False, validation_alias=_env_aliases("OPENAI_API_KEY"))
    openai_base_url: str = Field(default="", validation_alias=_env_aliases("OPENAI_BASE_URL"))
    anthropic_api_key: str = Field(default="", repr=False, validation_alias=_env_aliases("ANTHROPIC_API_KEY"))
    anthropic_base_url: str = Field(default="", validation_alias=_env_aliases("ANTHROPIC_BASE_URL"))
    anthropic_version: str = Field(default="2023-06-01", validation_alias=_env_aliases("ANTHROPIC_VERSION"))
    llm_api_key: str = Field(default="", repr=False, validation_alias=_env_aliases("LLM_API_KEY"))
    llm_base_url: str = Field(default="", validation_alias=_env_aliases("LLM_BASE_URL"))
    llm_default_model: str = Field(default="local-heuristic-v1", validation_alias=_env_aliases("LLM_DEFAULT_MODEL"))
    llm_fallback_model: str = Field(default="local-heuristic-v1", validation_alias=_env_aliases("LLM_FALLBACK_MODEL"))
    llm_timeout_seconds: float = Field(default=30.0, validation_alias=_env_aliases("LLM_TIMEOUT_SECONDS"))

    @field_validator("llm_provider", mode="before")
    @classmethod
    def normalize_provider(cls, value: str) -> str:
        return value.strip().lower()

    # Embeddings & RAG
    embedding_api_key: str = Field(default="", validation_alias=_env_aliases("EMBEDDING_API_KEY"))
    embedding_base_url: str = Field(default="https://api.openai.com/v1", validation_alias=_env_aliases("EMBEDDING_BASE_URL"))
    embedding_model: str = Field(default="local-hash-128", validation_alias=_env_aliases("EMBEDDING_MODEL"))
    embedding_dim: int = Field(default=128, validation_alias=_env_aliases("EMBEDDING_DIM"))
    rag_reranker: str = Field(default="none", validation_alias=_env_aliases("RAG_RERANKER"))  # "none" or "llm"
    rag_chunk_max_tokens: int = Field(default=380, validation_alias=_env_aliases("RAG_CHUNK_MAX_TOKENS"))
    rag_chunk_overlap_tokens: int = Field(default=60, validation_alias=_env_aliases("RAG_CHUNK_OVERLAP_TOKENS"))

    # Skill Sandbox
    skill_sandbox: str = Field(default="local", validation_alias=_env_aliases("SKILL_SANDBOX"))  # "local" or "docker"
    skill_docker_image: str = Field(default="python:3.12-slim", validation_alias=_env_aliases("SKILL_DOCKER_IMAGE"))
    skill_timeout_seconds: int = Field(default=15, validation_alias=_env_aliases("SKILL_TIMEOUT_SECONDS"))
    skill_memory_limit: str = Field(default="256m", validation_alias=_env_aliases("SKILL_MEMORY_LIMIT"))
    skill_cpu_limit: str = Field(default="0.5", validation_alias=_env_aliases("SKILL_CPU_LIMIT"))
    skill_pids_limit: int = Field(default=64, validation_alias=_env_aliases("SKILL_PIDS_LIMIT"))

    # Memory Lifecycle
    memory_review_days: int = Field(default=90, validation_alias=_env_aliases("MEMORY_REVIEW_DAYS"))

    # Server
    host: str = Field(default="0.0.0.0", validation_alias=_env_aliases("HOST"))
    port: int = Field(default=8000, validation_alias=_env_aliases("PORT"))

    @property
    def project_root(self) -> Path:
        # An installed app uses its launch directory as the initial workspace.
        return Path.cwd() if _BUNDLED.is_dir() else _PACKAGE_DIR.parent

    @property
    def resource_root(self) -> Path:
        # Only load executable and static resources shipped with the application.
        return _BUNDLED if _BUNDLED.is_dir() else _PACKAGE_DIR.parent

    @property
    def resolved_db_path(self) -> Path:
        p = Path(self.db_path)
        if not p.is_absolute():
            p = self.project_root / p
        p.parent.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
