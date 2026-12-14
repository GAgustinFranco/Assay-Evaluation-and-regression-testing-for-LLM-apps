"""Typed application settings loaded from environment variables and `.env` files."""

from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
ProviderName = Literal["ollama", "gemini", "groq", "fake"]

# Only for local/test runs; production refuses to start with it (see Settings validator).
DEV_JWT_SECRET = "dev-only-insecure-jwt-secret-change-me-0123456789"


class Settings(BaseSettings):
    """All runtime configuration. Field names map to env vars case-insensitively."""

    model_config = SettingsConfigDict(
        # Later files win: apps/api/.env overrides the repo-root .env. Missing files are ignored.
        env_file=("../../.env", ".env"),
        env_file_encoding="utf-8",
        # The shared .env also holds web/provider keys this model does not declare.
        extra="ignore",
    )

    app_name: str = "Assay API"
    app_version: str = "0.1.0"
    environment: Literal["local", "test", "ci", "production"] = "local"
    log_level: LogLevel = "INFO"
    database_url: str = Field(
        default="postgresql+asyncpg://assay:assay@localhost:5432/assay",
        description="SQLAlchemy async URL (asyncpg driver).",
    )
    db_echo: bool = False

    # Job queue. `arq`: Redis + a separate worker process. `inline`: asyncio tasks inside the API
    # (single free web service, no Redis; pending jobs are lost on restart). Tried at most N times.
    queue_backend: Literal["arq", "inline"] = "arq"
    redis_url: str = "redis://localhost:6379/0"
    run_job_max_tries: int = Field(default=3, ge=1)

    # Auth. SecretStr hides the value in reprs/logs; read it with .get_secret_value().
    jwt_secret: SecretStr = SecretStr(DEV_JWT_SECRET)
    jwt_algorithm: Literal["HS256"] = "HS256"
    access_token_ttl_minutes: int = Field(default=15, gt=0)
    refresh_token_ttl_days: int = Field(default=7, gt=0)

    # LLM providers. `fake` is deterministic and offline (tests/CI); others are free tiers/local.
    llm_provider: ProviderName = "fake"
    judge_provider: ProviderName = "fake"
    embedding_provider: ProviderName = "fake"
    # Judge model; must differ from the evaluated model. Default: see factory.default_judge_model.
    judge_model: str | None = None
    provider_timeout_s: float = Field(default=60.0, gt=0)
    provider_max_attempts: int = Field(default=5, ge=1)

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2:3b"
    ollama_embed_model: str = "nomic-embed-text"
    ollama_rpm: float = Field(default=0, ge=0, description="Requests/minute; 0 = unlimited.")

    gemini_api_key: SecretStr | None = None
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    gemini_model: str = "gemini-2.5-flash"
    gemini_embed_model: str = "gemini-embedding-001"
    gemini_rpm: float = Field(default=10, ge=0)
    # Thinking models (Gemma 4, Gemini 3) count their reasoning inside maxOutputTokens, so a small
    # budget can leave no answer. "minimal" makes them answer directly; None = model default.
    gemini_thinking_level: Literal["minimal", "low", "medium", "high"] | None = None

    groq_api_key: SecretStr | None = None
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_model: str = "llama-3.1-8b-instant"
    groq_rpm: float = Field(default=30, ge=0)

    # RAG reranking (T18): `fake` (offline, deterministic) or `tei` (local cross-encoder server).
    reranker_provider: Literal["fake", "tei"] = "fake"
    reranker_base_url: str = "http://localhost:8081"

    # Optional Langfuse export (T10). Enabled only when both keys are set; empty values = off.
    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_host: str = "https://cloud.langfuse.com"
    langfuse_timeout_s: float = Field(default=5.0, gt=0)

    @property
    def langfuse_enabled(self) -> bool:
        keys = (self.langfuse_public_key, self.langfuse_secret_key)
        return all(key is not None and key.get_secret_value() for key in keys)

    @model_validator(mode="after")
    def _require_both_langfuse_keys(self) -> Self:
        keys = (self.langfuse_public_key, self.langfuse_secret_key)
        if not self.langfuse_enabled and any(k is not None and k.get_secret_value() for k in keys):
            raise ValueError("set both LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY, or neither")
        return self

    @model_validator(mode="after")
    def _require_real_secret_in_production(self) -> Self:
        if self.environment == "production" and (
            self.jwt_secret.get_secret_value() == DEV_JWT_SECRET
            or len(self.jwt_secret.get_secret_value()) < 32
        ):
            raise ValueError("JWT_SECRET must be set to a random value of 32+ chars in production")
        return self


@lru_cache
def get_settings() -> Settings:
    """Process-wide settings, parsed once and cached."""
    return Settings()
