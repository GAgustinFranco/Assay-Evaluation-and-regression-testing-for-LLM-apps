"""Executes the case-study runs in this process, without Redis or the ARQ worker.

Each run is created once and found again through its tag (`Run.git_ref`) and configuration, so an
interrupted command resumes where it stopped: `execute_case` is idempotent, and only (case,
repetition) pairs without a stored result are executed. Free tiers have daily quotas, so a run
can take several invocations, possibly on different days.
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.case_study.data import CHECKS
from app.case_study.plan import Config, ModelRef, RunSlot
from app.case_study.seed import Seeded
from app.models import DatasetCase, Run, RunResult, RunStatus, RunTarget
from app.models.run import TERMINAL_STATUSES
from app.providers.base import ProviderError
from app.services.datasets import cases_for
from app.services.rag_eval import RagMetric, RagTarget
from app.services.runs import (
    ProviderGetter,
    create_run,
    execute_case,
    finish_if_done,
    idempotency_key,
)

logger = logging.getLogger(__name__)

Sleep = Callable[[float], Awaitable[None]]


def backoff_delay(attempt: int, *, base_s: float = 15.0, cap_s: float = 300.0) -> float:
    """Seconds to wait after failed attempt `attempt` (1-based): 15, 30, 60, ... capped.

    The provider layer already retries 429/5xx within seconds; this outer wait is for longer
    outages, such as a per-minute quota that is used up."""
    return float(min(cap_s, base_s * 2 ** (attempt - 1)))


async def find_run(
    session: AsyncSession, seeded: Seeded, slot: RunSlot, judge: ModelRef
) -> Run | None:
    """The newest run of this slot with exactly this configuration (dataset, prompt, models,
    route threshold)."""
    threshold = Run.rag_route_threshold
    return await session.scalar(
        select(Run)
        .where(
            Run.project_id == seeded.project.id,
            Run.git_ref == slot.tag,
            Run.dataset_version_id == seeded.dataset_version.id,
            Run.prompt_version_id == seeded.prompt_versions[slot.prompt].id,
            Run.rubric_version_id == seeded.rubric_versions[slot.rubric].id,
            Run.provider == slot.model.provider,
            Run.model == slot.model.model,
            Run.judge_provider == judge.provider,
            Run.judge_model == judge.model,
            Run.target == slot.target,
            # `== None` would compile to "= NULL", which is never true in SQL: use IS NULL.
            threshold.is_(None)
            if slot.route_threshold is None
            else threshold == slot.route_threshold,
        )
        .order_by(Run.created_at.desc(), Run.id)
        .limit(1)
    )


async def ensure_run(
    session: AsyncSession, seeded: Seeded, slot: RunSlot, config: Config, *, fresh: bool = False
) -> tuple[Run, list[DatasetCase]]:
    """The slot's run and the cases still to execute ([] when it already finished)."""
    if slot.router and slot.route_threshold is None:
        raise SystemExit(
            f"{slot.key}: the '{config.preset}' preset has no route threshold yet. Measure one "
            "with the `route-scores` command and pass it with --route-threshold."
        )
    run = await find_run(session, seeded, slot, config.judge)
    if run is not None and run.status not in TERMINAL_STATUSES:
        return run, await cases_for(session, seeded.dataset_version, "evaluation")
    if run is not None and run.status is not RunStatus.CANCELLED and not fresh:
        return run, []
    is_rag = slot.target is RunTarget.RAG
    run, cases = await create_run(
        session,
        project_id=seeded.project.id,
        dataset_version=seeded.dataset_version,
        prompt_version=seeded.prompt_versions[slot.prompt],
        provider=slot.model.provider,
        model=slot.model.model,
        temperature=config.temperature,
        max_tokens=config.max_tokens,
        user_id=seeded.user.id,
        checks=CHECKS,
        rubric_version=seeded.rubric_versions[slot.rubric],
        judge_provider=config.judge.provider,
        judge_model=config.judge.model,
        repetitions=slot.repetitions,
        target=slot.target,
        rag_collection=seeded.collection if is_rag else None,
        rag_metrics=list(RagMetric) if is_rag else (),
        rag_route_threshold=slot.route_threshold,
    )
    run.git_ref = slot.tag
    await session.commit()
    return run, cases


async def execute_pending(
    sessionmaker: async_sessionmaker[AsyncSession],
    get_provider: ProviderGetter,
    run_id: uuid.UUID,
    repetitions: int,
    cases: list[DatasetCase],
    *,
    rag_target: RagTarget | None = None,
    concurrency: int = 2,
    max_attempts: int = 4,
    max_jobs: int | None = None,
    sleep: Sleep = asyncio.sleep,
) -> int:
    """Execute every (case, repetition) without a result; returns how many were executed.

    `max_jobs` caps this call, so a run can be split across days to fit a free daily quota
    (a call that hit the quota would store failed results instead).
    """
    async with sessionmaker() as session:
        stored = set(
            await session.scalars(
                select(RunResult.idempotency_key).where(RunResult.run_id == run_id)
            )
        )
    jobs = [
        (case.id, repetition)
        for case in cases
        for repetition in range(repetitions)
        if idempotency_key(run_id, case.id, repetition) not in stored
    ][:max_jobs]  # a slice with None keeps every job
    # A semaphore caps how many jobs await a provider at once (the rate limiters still apply).
    semaphore = asyncio.Semaphore(concurrency)

    async def one(case_id: uuid.UUID, repetition: int) -> None:
        async with semaphore:
            for attempt in range(1, max_attempts + 1):
                try:
                    await execute_case(
                        sessionmaker,
                        get_provider,
                        run_id,
                        case_id,
                        repetition,
                        attempt=attempt,
                        final_attempt=attempt == max_attempts,
                        rag_target=rag_target,
                    )
                    return
                except ProviderError as exc:  # retryable and not final: wait, then try again
                    delay = backoff_delay(attempt)
                    logger.warning("case %s: %s; retrying in %.0f s", case_id, exc, delay)
                    await sleep(delay)

    for done, job in enumerate(asyncio.as_completed([one(*job) for job in jobs]), start=1):
        await job
        if done % 25 == 0 or done == len(jobs):
            logger.info("run %s: %d/%d jobs done", run_id, done, len(jobs))

    async with sessionmaker() as session:
        run = await session.get(Run, run_id)
        if run is not None and run.status not in TERMINAL_STATUSES:
            await finish_if_done(session, run)  # e.g. a crash after the last result was stored
    return len(jobs)
