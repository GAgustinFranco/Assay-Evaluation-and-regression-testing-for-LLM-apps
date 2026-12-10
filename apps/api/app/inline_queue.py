"""In-process job queue: run case jobs as asyncio tasks inside the API (`QUEUE_BACKEND=inline`).

For single-service hosting (e.g. a free web service with no background worker and no Redis).
Like the ARQ worker, this module is a composition root: it builds providers and the RAG target
and injects them into the eval engine. Trade-off: jobs live in memory, so a restart or a host
spin-down drops the pending ones (the run stays unfinished); use ARQ + Redis for real workloads.
"""

import asyncio
import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.observability.langfuse import LangfuseExporter
from app.providers.base import ProviderError
from app.providers.factory import provider_for
from app.rag.rerank import build_reranker
from app.rag.target import PipelineRagTarget
from app.services.runs import execute_case
from app.worker import ProviderCache

logger = logging.getLogger("app.inline_queue")


class InlineJobQueue:
    """`JobQueue` that executes jobs in background tasks, at most `concurrency` at a time.

    Providers and the RAG target are built on the first enqueue, so an idle API pays nothing.
    """

    def __init__(
        self,
        settings: Settings,
        sessionmaker: async_sessionmaker[AsyncSession],
        *,
        concurrency: int = 2,
        retry_delay_s: float = 10.0,
    ) -> None:
        self._settings = settings
        self._sessionmaker = sessionmaker
        self._semaphore = asyncio.Semaphore(concurrency)
        self._retry_delay_s = retry_delay_s
        # Keep references: asyncio only holds weak ones, so an unreferenced task may vanish.
        self._tasks: set[asyncio.Task[None]] = set()
        self._providers: ProviderCache | None = None
        self._rag_target: PipelineRagTarget | None = None

    async def enqueue_case(self, run_id: uuid.UUID, case_id: uuid.UUID, repetition: int) -> None:
        task = asyncio.create_task(self._run(run_id, case_id, repetition))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def drain(self) -> None:
        """Wait until every job enqueued so far has finished (used by tests)."""
        while self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)

    async def aclose(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        if self._rag_target is not None:
            await self._rag_target.aclose()
        if self._providers is not None:
            await self._providers.aclose()

    def _wire(self) -> tuple[ProviderCache, PipelineRagTarget]:
        if self._providers is None or self._rag_target is None:
            exporter = LangfuseExporter.from_settings(self._settings)
            self._providers = ProviderCache(self._settings, exporter)
            self._rag_target = PipelineRagTarget(
                embedder=provider_for("embedding", self._settings),
                reranker=build_reranker(self._settings),
                exporter=exporter,
            )
        return self._providers, self._rag_target

    async def _run(self, run_id: uuid.UUID, case_id: uuid.UUID, repetition: int) -> None:
        providers, rag_target = self._wire()
        max_tries = self._settings.run_job_max_tries
        async with self._semaphore:
            for attempt in range(1, max_tries + 1):
                try:
                    await execute_case(
                        self._sessionmaker,
                        providers.get,
                        run_id,
                        case_id,
                        repetition,
                        attempt=attempt,
                        final_attempt=attempt >= max_tries,
                        rag_target=rag_target,
                    )
                    return
                except ProviderError:
                    # Same policy as the ARQ worker's `Retry(defer=10 * attempt)`.
                    await asyncio.sleep(self._retry_delay_s * attempt)
                except Exception:
                    logger.exception("inline job failed: run %s case %s", run_id, case_id)
                    return
