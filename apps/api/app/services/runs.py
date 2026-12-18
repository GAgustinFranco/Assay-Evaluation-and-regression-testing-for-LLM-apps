"""Run logic: creating a run and executing one case of it (the body of each worker job).

Execution is safe to repeat. Every job derives an idempotency key from (run, case, repetition):
a job that already has a stored result returns early, and the UNIQUE constraint on the key stops
two concurrent copies of the same job from both inserting. State changes use conditional UPDATEs
(`WHERE status IN (...)`) so a late job can never overwrite a cancellation.
"""

import enum
import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import (
    DatasetCase,
    DatasetVersion,
    PromptVersion,
    RagCollection,
    ResultStatus,
    RubricVersion,
    Run,
    RunResult,
    RunStatus,
    RunTarget,
)
from app.models.run import TERMINAL_STATUSES
from app.observability.langfuse import trace_scope
from app.providers.base import Generation, Provider, ProviderError
from app.services.checks import CheckSpec, all_passed, dump_checks, parse_checks, run_checks
from app.services.datasets import cases_for
from app.services.judge import JudgeError, judge_response
from app.services.prompts import render
from app.services.rag_eval import (
    RagAnswer,
    RagMetric,
    RagRequest,
    RagTarget,
    RagTargetError,
    score_rag_metrics,
)
from app.services.rubrics import parse_criteria

# Case fields a prompt template may use. `expected_answer` is deliberately absent: showing the
# reference answer to the model under evaluation would leak it and inflate every score.
CASE_VARIABLES = ("question", "category")

ProviderGetter = Callable[[str, str], Provider]  # (provider name, model) -> provider


class RunConfigError(ValueError):
    """The requested run cannot be executed (e.g. unknown template variables, empty dataset)."""


class JobOutcome(enum.StrEnum):
    STORED = "stored"
    DUPLICATE = "duplicate"  # a result for this idempotency key already exists
    SKIPPED = "skipped"  # run missing, cancelled or already finished


def idempotency_key(run_id: uuid.UUID, case_id: uuid.UUID, repetition: int) -> str:
    """Same key for the ARQ job id and the result row, so both layers deduplicate."""
    return f"{run_id}:{case_id}:{repetition}"


def _utcnow() -> datetime:
    return datetime.now(UTC)


def case_variables(case: DatasetCase, declared: list[str]) -> dict[str, str]:
    available = {"question": case.question, "category": case.category}
    return {name: available[name] for name in declared}


async def create_run(
    session: AsyncSession,
    *,
    project_id: uuid.UUID,
    dataset_version: DatasetVersion,
    prompt_version: PromptVersion,
    provider: str,
    model: str,
    temperature: float,
    max_tokens: int | None,
    user_id: uuid.UUID | None,
    checks: Sequence[CheckSpec] = (),
    rubric_version: RubricVersion | None = None,
    judge_provider: str | None = None,
    judge_model: str | None = None,
    repetitions: int = 1,
    target: RunTarget = RunTarget.LLM,
    rag_collection: RagCollection | None = None,
    rag_k: int = 5,
    rag_max_retries: int = 2,
    rag_metrics: Sequence[RagMetric] = (),
    rag_route_threshold: float | None = None,
) -> tuple[Run, list[DatasetCase]]:
    """Add a queued run (not committed) and return it with the cases to enqueue.

    Each case must be enqueued once per repetition (0..repetitions-1). A RAG run (`target=rag`)
    answers over `rag_collection` and needs a judge: the pipeline verifies groundedness with it
    and it scores the selected `rag_metrics`. With `rag_route_threshold`, questions the
    collection does not cover go to the bare model (T26 router).
    """
    if repetitions < 1:
        raise RunConfigError("repetitions must be at least 1")
    is_rag = target is RunTarget.RAG
    if is_rag and rag_collection is None:
        raise RunConfigError("a RAG run needs a collection")
    rag_only = rag_collection is not None or rag_metrics or rag_route_threshold is not None
    if not is_rag and rag_only:
        raise RunConfigError("a collection, RAG metrics or a route threshold need target 'rag'")
    if is_rag and rag_collection is not None and rag_collection.dimensions is None:
        raise RunConfigError("the RAG collection has no documents yet")
    uses_judge = rubric_version is not None or is_rag
    if uses_judge:
        if judge_provider is None or judge_model is None:
            raise RunConfigError("a rubric or a RAG run needs a judge provider and model")
        # A model grading its own answers is biased towards them (self-preference bias).
        if (judge_provider, judge_model) == (provider, model):
            raise RunConfigError(
                f"the judge model must differ from the evaluated model ({provider}/{model}); "
                "set JUDGE_MODEL or pass judge_model"
            )
    unknown = [name for name in prompt_version.variables if name not in CASE_VARIABLES]
    if unknown:
        raise RunConfigError(
            f"prompt variables not available from dataset cases: {', '.join(unknown)} "
            f"(allowed: {', '.join(CASE_VARIABLES)})"
        )
    cases = await cases_for(session, dataset_version, "evaluation")
    if not cases:
        raise RunConfigError("dataset version has no cases")
    run = Run(
        id=uuid.uuid4(),
        project_id=project_id,
        dataset_version_id=dataset_version.id,
        prompt_version_id=prompt_version.id,
        status=RunStatus.QUEUED,
        provider=provider,
        model=model,
        temperature=temperature,
        max_tokens=max_tokens,
        total_cases=len(cases),
        repetitions=repetitions,
        checks=dump_checks(checks),
        rubric_version_id=rubric_version.id if rubric_version else None,
        judge_provider=judge_provider if uses_judge else None,
        judge_model=judge_model if uses_judge else None,
        target=target,
        rag_collection_id=rag_collection.id if is_rag and rag_collection else None,
        rag_k=rag_k if is_rag else None,
        rag_max_retries=rag_max_retries if is_rag else None,
        rag_route_threshold=rag_route_threshold if is_rag else None,
        # dict.fromkeys drops duplicates and keeps the order (dicts are insertion-ordered).
        rag_metrics=[str(m) for m in dict.fromkeys(rag_metrics)],
        created_by_id=user_id,
    )
    session.add(run)
    return run, cases


async def transition(
    session: AsyncSession,
    run_id: uuid.UUID,
    *,
    allowed_from: set[RunStatus],
    to: RunStatus,
    error: str | None = None,
) -> bool:
    """Atomically move a run between states (and commit). False if it was not in `allowed_from`."""
    values: dict[str, object] = {"status": to}
    if to is RunStatus.RUNNING:
        values["started_at"] = _utcnow()
    elif to in TERMINAL_STATUSES:
        values["finished_at"] = _utcnow()
    if error is not None:
        values["error"] = error
    changed = await session.scalar(
        update(Run)
        .where(Run.id == run_id, Run.status.in_(allowed_from))
        .values(**values)
        .returning(Run.id)
    )
    await session.commit()
    return changed is not None


async def result_counts(session: AsyncSession, run_id: uuid.UUID) -> tuple[int, int]:
    """(stored results, failed results) for a run."""
    row = (
        await session.execute(
            select(
                func.count(RunResult.id),
                func.count(RunResult.id).filter(RunResult.status == ResultStatus.FAILED),
            ).where(RunResult.run_id == run_id)
        )
    ).one()
    return int(row[0]), int(row[1])


def expected_results(run: Run) -> int:
    return run.total_cases * run.repetitions


async def finish_if_done(session: AsyncSession, run: Run) -> None:
    done, failed = await result_counts(session, run.id)
    if done < expected_results(run):
        return
    if failed == done:
        await transition(
            session,
            run.id,
            allowed_from={RunStatus.QUEUED, RunStatus.RUNNING},
            to=RunStatus.FAILED,
            error="every case failed",
        )
    else:
        await transition(
            session,
            run.id,
            allowed_from={RunStatus.QUEUED, RunStatus.RUNNING},
            to=RunStatus.COMPLETED,
        )


async def _judge(
    session: AsyncSession,
    get_provider: ProviderGetter,
    run: Run,
    case: DatasetCase,
    result: RunResult,
    *,
    final_attempt: bool,
) -> None:
    """Fill the judge fields of a completed result. Judge failures never fail the result itself:
    the generation is still valid, so they are stored in `judge_error` instead."""
    if run.rubric_version_id is None or run.judge_provider is None or run.judge_model is None:
        return
    rubric_version = await session.get(RubricVersion, run.rubric_version_id)
    if rubric_version is None:
        return
    result.rubric_version_id = rubric_version.id
    result.judge_provider, result.judge_model = run.judge_provider, run.judge_model
    try:
        outcome = await judge_response(
            get_provider(run.judge_provider, run.judge_model),
            parse_criteria(rubric_version.criteria),
            question=case.question,
            reference=case.expected_answer,
            response=result.output or "",
        )
    except ProviderError as exc:
        # Re-raise so the queue retries the whole job (it regenerates too: nothing was stored).
        if exc.retryable and not final_attempt:
            raise
        result.judge_error = str(exc)
    except JudgeError as exc:
        result.judge_error, result.judge_attempts = str(exc), 2
    except Exception as exc:
        result.judge_error = f"{type(exc).__name__}: {exc}"
    else:
        result.judge_score = outcome.verdict.score
        result.judge_criteria = [item.model_dump() for item in outcome.verdict.criteria]
        result.judge_attempts = outcome.attempts
        result.judge_provider, result.judge_model = outcome.provider, outcome.model


async def _score_rag(
    get_provider: ProviderGetter,
    run: Run,
    case: DatasetCase,
    result: RunResult,
    answer: RagAnswer,
    *,
    final_attempt: bool,
) -> None:
    """Score the run's selected RAG metrics; like the rubric judge, failures are stored per
    metric and never fail the result. Retryable provider errors re-queue the whole job."""
    if not run.rag_metrics or run.judge_provider is None or run.judge_model is None:
        return
    metrics = [RagMetric(name) for name in run.rag_metrics]
    try:
        scored = await score_rag_metrics(
            metrics,
            get_provider(run.judge_provider, run.judge_model),
            question=case.question,  # the user's question, without the template around it
            answer=answer,
        )
    except ProviderError as exc:
        if exc.retryable and not final_attempt:
            raise
        result.rag_metrics = [
            {"metric": m.value, "score": None, "error": str(exc)} for m in metrics
        ]
    else:
        result.rag_metrics = [item.model_dump(mode="json") for item in scored]


async def _answer(
    session: AsyncSession,
    get_provider: ProviderGetter,
    run: Run,
    text: str,
    rag_target: RagTarget | None,
) -> tuple[Generation, RagAnswer | None]:
    """The evaluated system's answer: the model alone ("no RAG"), or the RAG target.

    For RAG, tokens, latency and cost are the pipeline's totals (rewrite, generate and its own
    groundedness check included): that is what the RAG system costs per question.
    """
    llm = get_provider(run.provider, run.model)
    if run.target is not RunTarget.RAG:
        generation = await llm.generate(
            text, temperature=run.temperature, max_tokens=run.max_tokens
        )
        return generation, None
    if rag_target is None:
        raise RagTargetError("this worker has no RAG target configured")
    if run.rag_collection_id is None or run.judge_provider is None or run.judge_model is None:
        raise RagTargetError("the run's RAG collection or judge is missing")
    answer = await rag_target.answer(
        session,
        RagRequest(
            collection_id=run.rag_collection_id,
            question=text,
            k=run.rag_k or 5,
            max_retries=run.rag_max_retries if run.rag_max_retries is not None else 2,
            llm=llm,
            judge=get_provider(run.judge_provider, run.judge_model),
            route_threshold=run.rag_route_threshold,
        ),
    )
    generation = Generation(
        text=answer.answer,
        provider=answer.provider,
        model=answer.model,
        input_tokens=answer.input_tokens,
        output_tokens=answer.output_tokens,
        latency_ms=answer.latency_ms,
        cost_usd=answer.cost_usd,
    )
    return generation, answer


async def _generate(
    session: AsyncSession,
    get_provider: ProviderGetter,
    run: Run,
    case: DatasetCase,
    result: RunResult,
    text: str,
    *,
    final_attempt: bool,
    rag_target: RagTarget | None = None,
) -> None:
    """Fill `result` with the answer, its checks, judge verdict and RAG metrics (or the error)."""
    try:
        generation, rag = await _answer(session, get_provider, run, text, rag_target)
    except ProviderError as exc:
        if exc.retryable and not final_attempt:
            raise
        result.status, result.error = ResultStatus.FAILED, str(exc)
    except Exception as exc:  # a bug or unexpected client error must not leave the run stuck
        result.status, result.error = ResultStatus.FAILED, f"{type(exc).__name__}: {exc}"
    else:
        result.status = ResultStatus.COMPLETED
        result.output = generation.text
        result.provider, result.model = generation.provider, generation.model
        result.input_tokens = generation.input_tokens
        result.output_tokens = generation.output_tokens
        result.latency_ms = generation.latency_ms
        result.cost_usd = generation.cost_usd
        # Deterministic checks run right after generation, in the same job and transaction,
        # so a stored result always carries its check outcomes.
        outcomes = run_checks(generation.text, parse_checks(run.checks))
        result.checks = [outcome.model_dump() for outcome in outcomes]
        result.checks_passed = all_passed(outcomes)
        await _judge(session, get_provider, run, case, result, final_attempt=final_attempt)
        if rag is not None:
            result.rag_query_id = rag.query_id
            await _score_rag(get_provider, run, case, result, rag, final_attempt=final_attempt)


async def execute_case(
    sessionmaker: async_sessionmaker[AsyncSession],
    get_provider: ProviderGetter,
    run_id: uuid.UUID,
    case_id: uuid.UUID,
    repetition: int = 0,
    *,
    attempt: int = 1,
    final_attempt: bool = True,
    rag_target: RagTarget | None = None,
) -> JobOutcome:
    """Generate and store the result of one case. Safe to call any number of times.

    RAG runs answer through `rag_target` (injected by the worker, so this module never imports
    the LangGraph pipeline: see ADR 0002).

    A retryable `ProviderError` (rate limit, 5xx) is re-raised unless this is the final attempt,
    so the queue can retry later; any other error is stored as a failed result.
    """
    key = idempotency_key(run_id, case_id, repetition)
    async with sessionmaker() as session:
        run = await session.get(Run, run_id)
        if run is None or run.status in TERMINAL_STATUSES:
            return JobOutcome.SKIPPED
        existing = await session.scalar(
            select(RunResult.id).where(RunResult.idempotency_key == key)
        )
        if existing is not None:
            return JobOutcome.DUPLICATE
        case = await session.get(DatasetCase, case_id)
        prompt_version = await session.get(PromptVersion, run.prompt_version_id)
        if case is None or prompt_version is None:
            return JobOutcome.SKIPPED
        await transition(
            session, run_id, allowed_from={RunStatus.QUEUED}, to=RunStatus.RUNNING
        )  # no-op for every job but the first

        text = render(prompt_version.template, case_variables(case, prompt_version.variables))
        result = RunResult(
            run_id=run_id,
            case_id=case_id,
            repetition=repetition,
            idempotency_key=key,
            input=text,
            provider=run.provider,
            model=run.model,
            attempts=attempt,
        )
        # The generation and its judge calls form one (optional) Langfuse trace whose id derives
        # from the idempotency key. With export disabled this only sets a ContextVar.
        metadata = {"run_id": str(run_id), "case_id": str(case_id), "repetition": str(repetition)}
        with trace_scope("run-case", key=key, metadata=metadata):
            await _generate(
                session,
                get_provider,
                run,
                case,
                result,
                text,
                final_attempt=final_attempt,
                rag_target=rag_target,
            )

        session.add(result)
        try:
            await session.commit()
        except IntegrityError:  # a concurrent copy of this job stored it first
            await session.rollback()
            return JobOutcome.DUPLICATE
        await finish_if_done(session, run)
        return JobOutcome.STORED
