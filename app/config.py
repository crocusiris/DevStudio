from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="DEV_AGENT_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Paths & Database
    db_path: str = "./data/devstudio.db"
    pgvector_dsn: str = ""
    test_pgvector: bool = False

    # LLM Provider
    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_default_model: str = "local-heuristic-v1"
    llm_fallback_model: str = "local-heuristic-v1"
    llm_timeout_seconds: float = 30.0

    # Embeddings & RAG
    embedding_api_key: str = ""
    embedding_base_url: str = "https://api.openai.com/v1"
    embedding_model: str = "local-hash-128"
    embedding_dim: int = 128
    rag_reranker: str = "none"  # "none" or "llm"
    rag_chunk_max_tokens: int = 380
    rag_chunk_overlap_tokens: int = 60

    # Skill Sandbox
    skill_sandbox: str = "local"  # "local" or "docker"
    skill_docker_image: str = "python:3.12-slim"
    skill_timeout_seconds: int = 15
    skill_memory_limit: str = "256m"
    skill_cpu_limit: str = "0.5"
    skill_pids_limit: int = 64

    # Memory Lifecycle
    memory_review_days: int = 90

    # Server
    host: str = "0.0.0.0"
    port: int = 8000

    @property
    def project_root(self) -> Path:
        return Path(__file__).resolve().parent.parent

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
