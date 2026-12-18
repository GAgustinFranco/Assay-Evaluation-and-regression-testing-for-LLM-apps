"""Project-scoped runs: create (one job per case and repetition), list, inspect, cancel, read
results, metrics with bootstrap CIs and paired comparison against a baseline run.

Roles: viewers read, members create and cancel runs.
"""

import uuid
from dataclasses import asdict
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    CurrentUser,
    ProjectAccess,
    SessionDep,
    SettingsDep,
    not_found,
    require_project_role,
)
from app.core.config import Settings
from app.models import (
    CasePreference,
    Dataset,
    DatasetCase,
    HumanLabel,
    HumanLabelValue,
    PreferenceChoice,
    Prompt,
    RagCollection,
    ResultStatus,
    Role,
    Rubric,
    Run,
    RunResult,
    RunStatus,
    RunTarget,
)
from app.providers.factory import default_judge_model, default_model
from app.services import datasets as dataset_service
from app.services import prompts as prompt_service
from app.services import rubrics as rubric_service
from app.services.checks import CheckList, CheckResult, CheckSpec, parse_checks
from app.services.judge import ScoredCriterion
from app.services.metrics import run_metric_values
from app.services.queue import JobQueue
from app.services.rag_eval import RagMetric, RagMetricResult
from app.services.runs import RunConfigError, create_run, result_counts, transition
from app.services.stats import DEFAULT_CONFIDENCE, compare, summarize

router = APIRouter(prefix="/projects/{project_id}/runs", tags=["runs"])

ProjectViewer = Annotated[ProjectAccess, Depends(require_project_role(Role.VIEWER))]
ProjectMember = Annotated[ProjectAccess, Depends(require_project_role(Role.MEMBER))]


def get_job_queue(request: Request) -> JobQueue:
    queue: JobQueue = request.app.state.job_queue
    return queue


QueueDep = Annotated[JobQueue, Depends(get_job_queue)]


class RunCreate(BaseModel):
    dataset_id: uuid.UUID
    dataset_version: int | None = Field(default=None, ge=1, description="Default: latest.")
    prompt_id: uuid.UUID
    prompt_version: int | None = Field(default=None, ge=1, description="Default: latest.")
    model: str | None = Field(
        default=None, max_length=200, description="Default: the configured LLM model."
    )
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    repetitions: int = Field(default=1, ge=1, le=20, description="Times each case is run.")
    max_tokens: int | None = Field(default=None, ge=1, le=32_000)
    checks: CheckList | None = Field(
        default=None, description="Deterministic checks. Default: the dataset's checks."
    )
    rubric_id: uuid.UUID | None = Field(default=None, description="Enables the LLM judge.")
    rubric_version: int | None = Field(default=None, ge=1, description="Default: latest.")
    judge_model: str | None = Field(
        default=None, max_length=200, description="Default: JUDGE_MODEL or the judge's default."
    )
    target: RunTarget = Field(
        default=RunTarget.LLM,
        description="'llm' sends the prompt to the model alone (no RAG); 'rag' answers it with "
        "the RAG pipeline over `rag_collection_id`.",
    )
    rag_collection_id: uuid.UUID | None = None
    rag_k: int = Field(default=5, ge=1, le=20, description="Contexts given to the generator.")
    rag_max_retries: int = Field(default=2, ge=0, le=2, description="Groundedness retries.")
    rag_metrics: list[RagMetric] = Field(
        default_factory=list, description="RAG eval types to score (RAG target only)."
    )
    rag_route_threshold: float | None = Field(
        default=None,
        ge=-1.0,
        le=1.0,
        description="Router: questions whose closest chunk has a lower cosine similarity go to "
        "the bare model, without grounding. Default: no router.",
    )

    @model_validator(mode="after")
    def _judge_needs_rubric(self) -> "RunCreate":
        uses_judge = self.rubric_id is not None or self.target is RunTarget.RAG
        if self.rubric_version and self.rubric_id is None:
            raise ValueError("rubric_version requires rubric_id")
        if self.judge_model and not uses_judge:
            raise ValueError("judge_model requires rubric_id or target 'rag'")
        if self.target is RunTarget.RAG and self.rag_collection_id is None:
            raise ValueError("target 'rag' requires rag_collection_id")
        if self.target is RunTarget.LLM and (
            self.rag_collection_id or self.rag_metrics or self.rag_route_threshold is not None
        ):
            raise ValueError(
                "rag_collection_id, rag_metrics and rag_route_threshold require target 'rag'"
            )
        return self


class RunOut(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    project_id: uuid.UUID
    dataset_version_id: uuid.UUID
    prompt_version_id: uuid.UUID
    status: RunStatus
    provider: str
    model: str
    temperature: float
    max_tokens: int | None
    total_cases: int
    repetitions: int
    planned_repetitions: int | None = None  # set when early stopping cut the run short (T27)
    checks: list[CheckSpec]
    rubric_version_id: uuid.UUID | None
    judge_provider: str | None
    judge_model: str | None
    target: RunTarget = RunTarget.LLM
    rag_collection_id: uuid.UUID | None = None
    rag_k: int | None = None
    rag_max_retries: int | None = None
    rag_route_threshold: float | None = None
    rag_metrics: list[RagMetric] = []
    done_cases: int = 0
    failed_cases: int = 0
    error: str | None
    git_ref: str | None = None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class ResultOut(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    case_id: uuid.UUID
    case_key: str = ""
    category: str = ""
    expected_answer: str = ""
    repetition: int
    status: ResultStatus
    input: str
    output: str | None
    error: str | None
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    cost_usd: float
    attempts: int
    checks: list[CheckResult]
    checks_passed: bool | None
    rubric_version_id: uuid.UUID | None
    judge_provider: str | None
    judge_model: str | None
    judge_score: float | None
    judge_criteria: list[ScoredCriterion] | None
    judge_attempts: int
    judge_error: str | None
    rag_query_id: uuid.UUID | None = None
    rag_metrics: list[RagMetricResult] | None = None
    created_at: datetime


async def _run(session: AsyncSession, access: ProjectAccess, run_id: uuid.UUID) -> Run:
    run = await session.get(Run, run_id)
    if run is None or run.project_id != access.project.id:
        raise not_found("Run")
    return run


async def run_out(session: AsyncSession, run: Run) -> RunOut:
    done, failed = await result_counts(session, run.id)
    return RunOut.model_validate(run).model_copy(
        update={"done_cases": done, "failed_cases": failed}
    )


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail)


async def create_and_enqueue(
    body: RunCreate,
    *,
    project_id: uuid.UUID,
    user_id: uuid.UUID | None,
    session: AsyncSession,
    settings: Settings,
    queue: JobQueue,
    git_ref: str | None = None,
) -> Run:
    """Validate references, create a queued run and enqueue one job per case and repetition.

    Shared by the UI endpoint (user JWT) and the CI endpoint (project API key).
    """
    dataset = await session.get(Dataset, body.dataset_id)
    if dataset is None or dataset.project_id != project_id or dataset.archived_at:
        raise not_found("Dataset")
    prompt = await session.get(Prompt, body.prompt_id)
    if prompt is None or prompt.project_id != project_id or prompt.archived_at:
        raise not_found("Prompt")
    dataset_version = await dataset_service.get_version(
        session, dataset, body.dataset_version or dataset.latest_version
    )
    if dataset_version is None:
        raise not_found("Dataset version")
    prompt_version = await prompt_service.get_version(
        session, prompt, body.prompt_version or prompt.latest_version
    )
    if prompt_version is None:
        raise not_found("Prompt version")
    rubric_version = None
    if body.rubric_id is not None:
        rubric = await session.get(Rubric, body.rubric_id)
        if rubric is None or rubric.project_id != project_id:
            raise not_found("Rubric")
        rubric_version = await rubric_service.get_version(
            session, rubric, body.rubric_version or rubric.latest_version
        )
        if rubric_version is None:
            raise not_found("Rubric version")
    rag_collection = None
    if body.rag_collection_id is not None:
        rag_collection = await session.get(RagCollection, body.rag_collection_id)
        if rag_collection is None or rag_collection.project_id != project_id:
            raise not_found("RAG collection")

    try:
        run, cases = await create_run(
            session,
            project_id=project_id,
            dataset_version=dataset_version,
            prompt_version=prompt_version,
            provider=settings.llm_provider,
            model=body.model or default_model(settings.llm_provider, settings),
            temperature=body.temperature,
            max_tokens=body.max_tokens,
            user_id=user_id,
            checks=body.checks if body.checks is not None else parse_checks(dataset.checks),
            rubric_version=rubric_version,
            judge_provider=settings.judge_provider,
            judge_model=body.judge_model or default_judge_model(settings),
            repetitions=body.repetitions,
            target=body.target,
            rag_collection=rag_collection,
            rag_k=body.rag_k,
            rag_max_retries=body.rag_max_retries,
            rag_route_threshold=body.rag_route_threshold,
            rag_metrics=body.rag_metrics,
        )
    except RunConfigError as exc:
        raise _unprocessable(str(exc)) from exc
    run.git_ref = git_ref
    await session.commit()  # commit before enqueueing: a fast worker must find the run

    try:
        for repetition in range(body.repetitions):
            for case in cases:
                await queue.enqueue_case(run.id, case.id, repetition)
    except Exception as exc:
        # Already-enqueued jobs will see the failed status and skip.
        await transition(
            session,
            run.id,
            allowed_from={RunStatus.QUEUED, RunStatus.RUNNING},
            to=RunStatus.FAILED,
            error=f"could not enqueue jobs: {type(exc).__name__}",
        )
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="Job queue unavailable"
        ) from exc
    await session.refresh(run)
    return run


@router.post(
    "",
    response_model=RunOut,
    status_code=status.HTTP_201_CREATED,
    responses={503: {"description": "Job queue unavailable; the run is marked failed"}},
)
async def start_run(
    body: RunCreate,
    access: ProjectMember,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    queue: QueueDep,
) -> RunOut:
    """Create a queued run and enqueue one job per dataset case."""
    run = await create_and_enqueue(
        body,
        project_id=access.project.id,
        user_id=user.id,
        session=session,
        settings=settings,
        queue=queue,
    )
    return await run_out(session, run)


@router.get("", response_model=list[RunOut])
async def list_runs(access: ProjectViewer, session: SessionDep) -> list[RunOut]:
    runs = await session.scalars(
        select(Run).where(Run.project_id == access.project.id).order_by(Run.created_at.desc())
    )
    return [await run_out(session, run) for run in runs]


@router.get("/{run_id}", response_model=RunOut)
async def get_run(run_id: uuid.UUID, access: ProjectViewer, session: SessionDep) -> RunOut:
    return await run_out(session, await _run(session, access, run_id))


@router.post(
    "/{run_id}/cancel",
    response_model=RunOut,
    responses={409: {"description": "Run already finished"}},
)
async def cancel_run(run_id: uuid.UUID, access: ProjectMember, session: SessionDep) -> RunOut:
    """Stop pending work: jobs that have not started yet see the status and skip."""
    run = await _run(session, access, run_id)
    cancelled = await transition(
        session,
        run.id,
        allowed_from={RunStatus.QUEUED, RunStatus.RUNNING},
        to=RunStatus.CANCELLED,
    )
    if not cancelled:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Run already finished")
    await session.refresh(run)
    return await run_out(session, run)


@router.get("/{run_id}/results", response_model=list[ResultOut])
async def list_results(
    run_id: uuid.UUID, access: ProjectViewer, session: SessionDep
) -> list[ResultOut]:
    """Results with their case key, category and expected answer (for filtering and review)."""
    return await results_out(session, await _run(session, access, run_id))


async def results_out(session: AsyncSession, run: Run) -> list[ResultOut]:
    """A run's results joined with their cases (shared with the API-key endpoint)."""
    rows = await session.execute(
        select(RunResult, DatasetCase.key, DatasetCase.category, DatasetCase.expected_answer)
        .join(DatasetCase, DatasetCase.id == RunResult.case_id)
        .where(RunResult.run_id == run.id)
        .order_by(RunResult.created_at, RunResult.idempotency_key)
    )
    return [
        ResultOut.model_validate(result).model_copy(
            update={"case_key": key, "category": category, "expected_answer": expected}
        )
        for result, key, category, expected in rows
    ]


# Fixed seed: the same stored results always produce the same intervals.
STATS_SEED = 0


class MetricOut(BaseModel):
    name: str
    n_cases: int
    n_values: int
    mean: float
    std: float = Field(description="Sample std of the per-case means (spread across cases).")
    within_case_std: float = Field(description="Mean std across repetitions of each case.")
    ci_low: float
    ci_high: float


class RunMetricsOut(BaseModel):
    run_id: uuid.UUID
    repetitions: int
    confidence: float = DEFAULT_CONFIDENCE
    metrics: list[MetricOut] = Field(description="Only metrics with at least one value.")


class MetricComparisonOut(BaseModel):
    name: str
    n_cases: int = Field(description="Cases present in both runs (paired comparison).")
    baseline_mean: float
    candidate_mean: float
    difference: float = Field(description="candidate - baseline")
    ci_low: float
    ci_high: float
    significant: bool
    warning: str | None


class RunComparisonOut(BaseModel):
    baseline_run_id: uuid.UUID
    candidate_run_id: uuid.UUID
    baseline_target: RunTarget = RunTarget.LLM
    candidate_target: RunTarget = RunTarget.LLM
    confidence: float = DEFAULT_CONFIDENCE
    metrics: list[MetricComparisonOut] = Field(
        description="Metrics both runs have (RAG metrics only when both runs target RAG)."
    )


NOT_SIGNIFICANT = "difference not significant: the 95% confidence interval crosses 0"


@router.get("/{run_id}/metrics", response_model=RunMetricsOut)
async def run_metrics(
    run_id: uuid.UUID, access: ProjectViewer, session: SessionDep
) -> RunMetricsOut:
    """Mean, std and 95% bootstrap CI per metric, resampling cases (repetitions averaged first)."""
    return await metrics_out(session, await _run(session, access, run_id))


async def metrics_out(session: AsyncSession, run: Run) -> RunMetricsOut:
    """Per-metric summaries of one run (shared with the API-key endpoint)."""
    metrics = []
    for name, per_case in (await run_metric_values(session, run.id)).items():
        summary = summarize(per_case, seed=STATS_SEED)
        if summary is not None:
            metrics.append(MetricOut(name=name, **asdict(summary)))
    return RunMetricsOut(run_id=run.id, repetitions=run.repetitions, metrics=metrics)


@router.get(
    "/{run_id}/compare/{baseline_id}",
    response_model=RunComparisonOut,
    responses={422: {"description": "Runs evaluated different dataset versions"}},
)
async def compare_runs(
    run_id: uuid.UUID, baseline_id: uuid.UUID, access: ProjectViewer, session: SessionDep
) -> RunComparisonOut:
    """Difference (this run - baseline) per metric with a paired bootstrap CI over shared cases."""
    candidate = await _run(session, access, run_id)
    baseline = await _run(session, access, baseline_id)
    return await compare_pair(session, candidate, baseline)


async def compare_pair(session: AsyncSession, candidate: Run, baseline: Run) -> RunComparisonOut:
    """Paired comparison of two runs of the same project (shared with the CI endpoint)."""
    if candidate.dataset_version_id != baseline.dataset_version_id:
        raise _unprocessable("runs must evaluate the same dataset version to be compared")
    base_values = await run_metric_values(session, baseline.id)
    cand_values = await run_metric_values(session, candidate.id)
    metrics = []
    for name, per_case in cand_values.items():
        result = compare(base_values[name], per_case, seed=STATS_SEED)
        if result is None:
            continue
        metrics.append(
            MetricComparisonOut(
                name=name,
                n_cases=result.n_cases,
                baseline_mean=result.baseline_mean,
                candidate_mean=result.candidate_mean,
                difference=result.difference,
                ci_low=result.ci_low,
                ci_high=result.ci_high,
                significant=result.significant,
                warning=None if result.significant else NOT_SIGNIFICANT,
            )
        )
    return RunComparisonOut(
        baseline_run_id=baseline.id,
        candidate_run_id=candidate.id,
        baseline_target=baseline.target,
        candidate_target=candidate.target,
        metrics=metrics,
    )


class PreferenceIn(BaseModel):
    choice: PreferenceChoice = Field(description="Which run answered the case better, or a tie.")


class PreferenceOut(BaseModel):
    model_config = {"from_attributes": True}

    case_id: uuid.UUID
    candidate_run_id: uuid.UUID
    baseline_run_id: uuid.UUID
    choice: PreferenceChoice
    updated_at: datetime


async def _comparable_pair(
    session: AsyncSession, access: ProjectAccess, run_id: uuid.UUID, baseline_id: uuid.UUID
) -> tuple[Run, Run]:
    candidate = await _run(session, access, run_id)
    baseline = await _run(session, access, baseline_id)
    if candidate.id == baseline.id:
        raise _unprocessable("a run cannot be compared with itself")
    if candidate.dataset_version_id != baseline.dataset_version_id:
        raise _unprocessable("runs must evaluate the same dataset version to be compared")
    return candidate, baseline


@router.get("/{run_id}/compare/{baseline_id}/preferences", response_model=list[PreferenceOut])
async def list_preferences(
    run_id: uuid.UUID, baseline_id: uuid.UUID, access: ProjectViewer, session: SessionDep
) -> list[CasePreference]:
    """Per-case preferences recorded in the blind comparator for this run pair."""
    candidate, baseline = await _comparable_pair(session, access, run_id, baseline_id)
    rows = await session.scalars(
        select(CasePreference).where(
            CasePreference.candidate_run_id == candidate.id,
            CasePreference.baseline_run_id == baseline.id,
        )
    )
    return list(rows)


@router.put(
    "/{run_id}/compare/{baseline_id}/preferences/{case_id}",
    response_model=PreferenceOut,
    responses={422: {"description": "Runs not comparable or case not in their dataset version"}},
)
async def record_preference(
    run_id: uuid.UUID,
    baseline_id: uuid.UUID,
    case_id: uuid.UUID,
    body: PreferenceIn,
    access: ProjectMember,
    user: CurrentUser,
    session: SessionDep,
) -> CasePreference:
    """Record (or overwrite) which run answered a case better. Idempotent: PUT the same again."""
    candidate, baseline = await _comparable_pair(session, access, run_id, baseline_id)
    case = await session.get(DatasetCase, case_id)
    if case is None or case.version_id != candidate.dataset_version_id:
        raise _unprocessable("case does not belong to the compared dataset version")
    preference = await session.scalar(
        select(CasePreference).where(
            CasePreference.candidate_run_id == candidate.id,
            CasePreference.baseline_run_id == baseline.id,
            CasePreference.case_id == case.id,
        )
    )
    if preference is None:
        preference = CasePreference(
            project_id=access.project.id,
            candidate_run_id=candidate.id,
            baseline_run_id=baseline.id,
            case_id=case.id,
        )
        session.add(preference)
    preference.choice = body.choice
    preference.created_by_id = user.id
    await session.commit()
    await session.refresh(preference)
    return preference


class LabelIn(BaseModel):
    label: HumanLabelValue = Field(description="Human grade of the output.")
    retest: bool = Field(
        default=False,
        description="A second blind label of an already labelled result (test-retest).",
    )


class LabelOut(BaseModel):
    model_config = {"from_attributes": True}

    result_id: uuid.UUID
    run_id: uuid.UUID
    case_id: uuid.UUID
    label: HumanLabelValue
    labeller_id: uuid.UUID
    is_retest: bool
    updated_at: datetime


@router.get("/{run_id}/labels", response_model=list[LabelOut])
async def list_labels(
    run_id: uuid.UUID,
    access: ProjectViewer,
    user: CurrentUser,
    session: SessionDep,
    mine: Annotated[bool, Query(description="Only the current user's labels.")] = False,
) -> list[HumanLabel]:
    """Human labels recorded in the blind review queue for this run's results."""
    run = await _run(session, access, run_id)
    query = select(HumanLabel).where(HumanLabel.run_id == run.id)
    if mine:
        query = query.where(HumanLabel.labeller_id == user.id)
    return list(await session.scalars(query.order_by(HumanLabel.created_at)))


@router.put(
    "/{run_id}/results/{result_id}/label",
    response_model=LabelOut,
    responses={
        404: {"description": "Result not found in this run"},
        409: {"description": "Retest of a result you have not labelled yet"},
    },
)
async def record_label(
    run_id: uuid.UUID,
    result_id: uuid.UUID,
    body: LabelIn,
    access: ProjectMember,
    user: CurrentUser,
    session: SessionDep,
) -> HumanLabel:
    """Record (or overwrite) the current user's label for one result. Idempotent upsert.

    With `retest`, the label is stored apart from the first one, so both can be compared.
    """
    run = await _run(session, access, run_id)
    result = await session.get(RunResult, result_id)
    if result is None or result.run_id != run.id:
        raise not_found("result")
    mine = select(HumanLabel).where(
        HumanLabel.result_id == result.id, HumanLabel.labeller_id == user.id
    )
    label = await session.scalar(mine.where(HumanLabel.is_retest == body.retest))
    if body.retest and label is None:
        first = await session.scalar(mine.where(HumanLabel.is_retest.is_(False)))
        if first is None:
            raise HTTPException(status.HTTP_409_CONFLICT, detail="Label this result first")
    if label is None:
        label = HumanLabel(
            project_id=access.project.id,
            run_id=run.id,
            result_id=result.id,
            case_id=result.case_id,
            labeller_id=user.id,
            is_retest=body.retest,
        )
        session.add(label)
    label.label = body.label
    await session.commit()
    await session.refresh(label)
    return label
