"""Typed application settings loaded from environment variables and `.env` files."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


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


@lru_cache
def get_settings() -> Settings:
    """Process-wide settings, parsed once and cached."""
    return Settings()
