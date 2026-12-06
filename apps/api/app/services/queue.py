"""Enqueueing run jobs. The API depends on the `JobQueue` protocol; ARQ is one implementation
and tests swap in an in-memory one, so no Redis is needed to test the API."""

import uuid
from typing import Protocol

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings

from app.services.runs import idempotency_key

RUN_CASE_JOB = "run_case"


class JobQueue(Protocol):
    async def enqueue_case(
        self, run_id: uuid.UUID, case_id: uuid.UUID, repetition: int
    ) -> None: ...

    async def aclose(self) -> None: ...


class ArqJobQueue:
    """Connects to Redis lazily, on the first enqueue (the API starts fine without Redis)."""

    def __init__(self, redis_url: str) -> None:
        self._settings = RedisSettings.from_dsn(redis_url)
        self._pool: ArqRedis | None = None

    async def enqueue_case(self, run_id: uuid.UUID, case_id: uuid.UUID, repetition: int) -> None:
        if self._pool is None:
            self._pool = await create_pool(self._settings)
        # ARQ ignores a second job with the same `_job_id` while the first is queued or its
        # result is kept: the first layer of deduplication (the DB unique key is the second).
        await self._pool.enqueue_job(
            RUN_CASE_JOB,
            str(run_id),
            str(case_id),
            repetition,
            _job_id=idempotency_key(run_id, case_id, repetition),
        )

    async def aclose(self) -> None:
        if self._pool is not None:
            await self._pool.aclose()
            self._pool = None
