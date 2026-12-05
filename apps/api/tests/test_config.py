import json
import logging
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.logging import JsonFormatter


def test_defaults_without_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("LOG_LEVEL", raising=False)

    settings = Settings(_env_file=None)

    assert settings.database_url.startswith("postgresql+asyncpg://")
    assert settings.log_level == "INFO"


def test_env_vars_override_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://x:y@db:5432/z")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("DB_ECHO", "true")

    settings = Settings(_env_file=None)

    assert settings.database_url == "postgresql+asyncpg://x:y@db:5432/z"
    assert settings.log_level == "DEBUG"
    assert settings.db_echo is True


def test_env_file_is_read_and_unknown_keys_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("ENVIRONMENT=ci\nNEXT_PUBLIC_API_URL=http://x\n", encoding="utf-8")

    settings = Settings(_env_file=env_file)

    assert settings.environment == "ci"


def test_invalid_value_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_LEVEL", "LOUD")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_json_formatter_emits_extra_fields() -> None:
    record = logging.LogRecord("assay", logging.INFO, __file__, 1, "hello %s", ("world",), None)
    record.__dict__["run_id"] = "r1"  # what `logger.info(..., extra={"run_id": "r1"})` does

    payload = json.loads(JsonFormatter().format(record))

    assert payload["message"] == "hello world"
    assert payload["level"] == "INFO"
    assert payload["run_id"] == "r1"
