"""FastAPI app factory. `uvicorn app.main:app` serves the module-level instance."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.agent import router as agent_router
from app.api.auth import router as auth_router
from app.api.ci import router as ci_router
from app.api.datasets import router as datasets_router
from app.api.health import router as health_router
from app.api.organizations import router as organizations_router
from app.api.playground import router as playground_router
from app.api.projects import router as projects_router
from app.api.prompts import router as prompts_router
from app.api.rag import router as rag_router
from app.api.rubrics import router as rubrics_router
from app.api.runs import router as runs_router
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.session import create_engine, create_sessionmaker
from app.inline_queue import InlineJobQueue
from app.services.queue import ArqJobQueue, JobQueue


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build a fully wired app from typed settings (tests pass their own)."""
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    engine = create_engine(settings)
    sessionmaker = create_sessionmaker(engine)
    job_queue: JobQueue = (
        InlineJobQueue(settings, sessionmaker)
        if settings.queue_backend == "inline"
        else ArqJobQueue(settings.redis_url)
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await app.state.job_queue.aclose()
        await engine.dispose()  # close pooled connections on shutdown

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=lifespan,
    )
    # app.state is a per-app bag for shared resources; dependencies read it via request.app.state.
    app.state.settings = settings
    app.state.engine = engine
    app.state.sessionmaker = sessionmaker
    app.state.job_queue = job_queue  # tests replace it with an in-memory queue

    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(organizations_router)
    app.include_router(projects_router)
    app.include_router(datasets_router)
    app.include_router(prompts_router)
    app.include_router(rubrics_router)
    app.include_router(runs_router)
    app.include_router(ci_router)
    app.include_router(rag_router)
    app.include_router(playground_router)
    app.include_router(agent_router)
    return app


app = create_app()
