from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.health import database_is_up
from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def app() -> FastAPI:
    return create_app(Settings(_env_file=None, environment="test"))


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client


async def test_health_ok_when_database_up(app: FastAPI, client: AsyncClient) -> None:
    app.dependency_overrides[database_is_up] = lambda: True

    response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok", "version": "0.1.0"}


async def test_health_degraded_when_database_down(app: FastAPI, client: AsyncClient) -> None:
    app.dependency_overrides[database_is_up] = lambda: False

    response = await client.get("/health")

    assert response.status_code == 503
    assert response.json()["status"] == "degraded"
    assert response.json()["database"] == "unavailable"


async def test_health_reports_unreachable_real_database() -> None:
    # Port 1 refuses connections immediately: exercises the real ping path without a DB.
    settings = Settings(_env_file=None, database_url="postgresql+asyncpg://u:p@127.0.0.1:1/none")
    transport = ASGITransport(app=create_app(settings))
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        response = await http_client.get("/health")

    assert response.status_code == 503


async def test_openapi_schema_is_served(client: AsyncClient) -> None:
    response = await client.get("/openapi.json")

    assert response.status_code == 200
    assert "/health" in response.json()["paths"]
