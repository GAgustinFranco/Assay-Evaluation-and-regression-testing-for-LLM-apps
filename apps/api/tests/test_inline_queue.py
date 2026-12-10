"""In-process queue (`QUEUE_BACKEND=inline`): runs complete inside the API, with no Redis/worker."""

import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app import inline_queue
from app.core.config import Settings
from app.db.base import Base
from app.inline_queue import InlineJobQueue
from app.main import create_app
from app.providers.base import ProviderError
from app.services.queue import ArqJobQueue
from tests.test_runs import owner  # noqa: F401  (fixture: user + project + dataset + prompt)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        environment="test",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.db'}",
        queue_backend="inline",
    )


@pytest.fixture
async def db_app(settings: Settings) -> AsyncIterator[FastAPI]:
    app = create_app(settings)
    async with app.state.engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield app
    await app.state.job_queue.aclose()
    await app.state.engine.dispose()


def test_backend_is_chosen_by_settings(settings: Settings) -> None:
    assert isinstance(create_app(settings).state.job_queue, InlineJobQueue)
    arq = settings.model_copy(update={"queue_backend": "arq"})
    assert isinstance(create_app(arq).state.job_queue, ArqJobQueue)


async def test_run_completes_in_process(
    api: AsyncClient,
    db_app: FastAPI,
    owner: dict[str, Any],  # noqa: F811
) -> None:
    created = await api.post(
        f"/projects/{owner['project_id']}/runs",
        json={"dataset_id": owner["dataset_id"], "prompt_id": owner["prompt_id"], "repetitions": 2},
        headers=owner["headers"],
    )
    assert created.status_code == 201, created.text
    await db_app.state.job_queue.drain()

    url = f"/projects/{owner['project_id']}/runs/{created.json()['id']}"
    detail = (await api.get(url, headers=owner["headers"])).json()
    assert (detail["status"], detail["done_cases"], detail["failed_cases"]) == ("completed", 6, 0)
    results = (await api.get(f"{url}/results", headers=owner["headers"])).json()
    assert len(results) == 6  # 3 cases x 2 repetitions, all executed in-process


async def test_transient_provider_errors_are_retried_then_stop(
    settings: Settings, db_app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempts: list[tuple[int, bool]] = []

    async def flaky(*_args: Any, attempt: int, final_attempt: bool, **_kwargs: Any) -> None:
        attempts.append((attempt, final_attempt))
        if attempt < 2:
            raise ProviderError("fake", "rate limited", status_code=429, retryable=True)

    monkeypatch.setattr(inline_queue, "execute_case", flaky)
    queue = InlineJobQueue(settings, db_app.state.sessionmaker, retry_delay_s=0)
    await queue.enqueue_case(uuid.uuid4(), uuid.uuid4(), 0)
    await queue.drain()
    await queue.aclose()
    assert attempts == [(1, False), (2, False)]


@pytest.fixture
async def api(db_app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=db_app), base_url="http://test") as client:
        yield client
