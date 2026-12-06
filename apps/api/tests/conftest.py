"""Shared fixtures: an app backed by a throwaway SQLite file, so tests run offline and fast."""

import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event

from app import models  # noqa: F401  (registers tables)
from app.core.config import Settings
from app.db.base import Base
from app.main import create_app


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        environment="test",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.db'}",
    )


def _enable_sqlite_foreign_keys(dbapi_connection: Any, _record: Any) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


@pytest.fixture
async def db_app(settings: Settings) -> AsyncIterator[FastAPI]:
    app = create_app(settings)
    # SQLite ignores foreign keys unless asked, per connection; Postgres always enforces them.
    # Turning them on here makes tests catch insert-order bugs that would only fail on Postgres.
    event.listen(app.state.engine.sync_engine, "connect", _enable_sqlite_foreign_keys)
    async with app.state.engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield app
    await app.state.engine.dispose()


@pytest.fixture
async def api(db_app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=db_app)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def register(api: AsyncClient, email: str, org: str = "Acme") -> dict[str, Any]:
    """Register a user and return their tokens plus the id of the organization they own."""
    response = await api.post(
        "/auth/register",
        json={"email": email, "password": "correct-horse", "organization_name": org},
    )
    assert response.status_code == 201, response.text
    tokens: dict[str, Any] = response.json()
    me = await api.get("/auth/me", headers=bearer(tokens["access_token"]))
    tokens["org_id"] = uuid.UUID(me.json()["memberships"][0]["organization_id"])
    tokens["headers"] = bearer(tokens["access_token"])
    return tokens
