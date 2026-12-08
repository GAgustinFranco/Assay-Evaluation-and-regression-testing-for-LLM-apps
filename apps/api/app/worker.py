"""ARQ worker: executes run case jobs. Start it with `uv run arq app.worker.WorkerSettings`.

The worker is the *composition root*: it builds the concrete pieces (DB sessions, providers,
the RAG pipeline target) and injects them into the eval engine, which only knows protocols.

ARQ passes every job a `ctx` dict: what `startup` puts there (DB sessions, providers) is shared
by all jobs of this worker process, plus per-job keys such as `job_try` (1 on the first try).
"""

import uuid
from typing import Any, ClassVar, cast

from arq import Retry
from arq.connections import RedisSettings

from app.core.config import ProviderName, Settings, get_settings
from app.core.logging import configure_logging
from app.db.session import create_engine, create_sessionmaker
from app.observability.langfuse import LangfuseExporter
from app.providers.base import Provider, ProviderError
from app.providers.factory import build_provider, provider_for
from app.providers.traced import TracedProvider
from app.rag.rerank import build_reranker
from app.rag.target import PipelineRagTarget
from app.services.runs import execute_case


class ProviderCache:
    """One provider (and HTTP client) per (name, model), reused across jobs.

    With a Langfuse exporter every provider is wrapped so its calls are also exported.
    """

    def __init__(self, settings: Settings, exporter: LangfuseExporter | None = None) -> None:
        self._settings = settings
        self._exporter = exporter
        self._providers: dict[tuple[str, str], Provider] = {}

    def get(self, name: str, model: str) -> Provider:
        key = (name, model)
        if key not in self._providers:
            provider = build_provider(cast(ProviderName, name), self._settings, model=model)
            if self._exporter is not None:
                provider = TracedProvider(provider, self._exporter)
            self._providers[key] = provider
        return self._providers[key]

    async def aclose(self) -> None:
        for provider in self._providers.values():
            await provider.aclose()
        self._providers.clear()
        if self._exporter is not None:
            await self._exporter.aclose()


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    engine = create_engine(settings)
    ctx["settings"] = settings
    ctx["engine"] = engine
    ctx["sessionmaker"] = create_sessionmaker(engine)
    exporter = LangfuseExporter.from_settings(settings)
    ctx["providers"] = ProviderCache(settings, exporter)
    # HTTP clients open no connection until their first request: an unused target costs nothing.
    ctx["rag_target"] = PipelineRagTarget(
        embedder=provider_for("embedding", settings),
        reranker=build_reranker(settings),
        exporter=exporter,
    )


async def shutdown(ctx: dict[str, Any]) -> None:
    await ctx["rag_target"].aclose()
    await ctx["providers"].aclose()
    await ctx["engine"].dispose()


async def run_case(ctx: dict[str, Any], run_id: str, case_id: str, repetition: int) -> str:
    settings: Settings = ctx["settings"]
    attempt: int = ctx["job_try"]
    try:
        outcome = await execute_case(
            ctx["sessionmaker"],
            ctx["providers"].get,
            uuid.UUID(run_id),
            uuid.UUID(case_id),
            repetition,
            attempt=attempt,
            final_attempt=attempt >= settings.run_job_max_tries,
            rag_target=ctx.get("rag_target"),
        )
    except ProviderError as exc:
        # Transient failure that outlived the provider's own backoff: re-queue the job later.
        # `Retry` makes ARQ run it again after `defer` seconds, up to `max_tries`.
        raise Retry(defer=10 * attempt) from exc
    return outcome.value


class WorkerSettings:
    """Read by the `arq` CLI. Class attributes are ARQ's configuration."""

    functions: ClassVar = [run_case]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_tries = get_settings().run_job_max_tries
    max_jobs = 10  # concurrent jobs per worker; provider rate limiters still apply
