"""Typed application settings loaded from environment variables and `.env` files."""

from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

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

    # Auth. SecretStr hides the value in reprs/logs; read it with .get_secret_value().
    jwt_secret: SecretStr = SecretStr(DEV_JWT_SECRET)
    jwt_algorithm: Literal["HS256"] = "HS256"
    access_token_ttl_minutes: int = Field(default=15, gt=0)
    refresh_token_ttl_days: int = Field(default=7, gt=0)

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
