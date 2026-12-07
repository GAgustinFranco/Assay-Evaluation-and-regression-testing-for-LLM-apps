"""Endpoints for the CLI / GitHub Action, authenticated with a project API key.

The regression gate flow: start a run tagged with the git ref (`POST /ci/runs`), poll it
(`GET /ci/runs/{id}`), find the newest completed run of the baseline ref on the same dataset
version and prompt (`GET /ci/runs/{id}/baseline?ref=main`) and compare against it.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.deps import ApiKeyProject, SessionDep, SettingsDep, not_found
from app.api.runs import (
    QueueDep,
    RunComparisonOut,
    RunCreate,
    RunOut,
    compare_pair,
    create_and_enqueue,
    run_out,
)
from app.models import Project, PromptVersion, Run, RunStatus

router = APIRouter(prefix="/ci", tags=["ci"])


class CiWhoAmI(BaseModel):
    project_id: uuid.UUID
    organization_id: uuid.UUID
    project_name: str


class CiRunCreate(RunCreate):
    git_ref: str | None = Field(
        default=None, max_length=200, description="Branch that triggered the run, e.g. 'main'."
    )


@router.get("/whoami", response_model=CiWhoAmI)
async def whoami(project: ApiKeyProject) -> CiWhoAmI:
    """Lets the CLI verify its key and discover which project it is bound to."""
    return CiWhoAmI(
        project_id=project.id, organization_id=project.organization_id, project_name=project.name
    )


async def _project_run(session: AsyncSession, project: Project, run_id: uuid.UUID) -> Run:
    run = await session.get(Run, run_id)
    if run is None or run.project_id != project.id:
        raise not_found("Run")
    return run


@router.post(
    "/runs",
    response_model=RunOut,
    status_code=status.HTTP_201_CREATED,
    responses={503: {"description": "Job queue unavailable; the run is marked failed"}},
)
async def start_ci_run(
    body: CiRunCreate,
    project: ApiKeyProject,
    session: SessionDep,
    settings: SettingsDep,
    queue: QueueDep,
) -> RunOut:
    """Start a run in the key's project. No user: `created_by` stays empty, `git_ref` is kept."""
    run = await create_and_enqueue(
        body,
        project_id=project.id,
        user_id=None,
        session=session,
        settings=settings,
        queue=queue,
        git_ref=body.git_ref,
    )
    return await run_out(session, run)


@router.get("/runs/{run_id}", response_model=RunOut)
async def get_ci_run(run_id: uuid.UUID, project: ApiKeyProject, session: SessionDep) -> RunOut:
    return await run_out(session, await _project_run(session, project, run_id))


@router.get(
    "/runs/{run_id}/baseline",
    response_model=RunOut,
    responses={404: {"description": "No completed run of that ref for this dataset and prompt"}},
)
async def find_baseline(
    run_id: uuid.UUID,
    project: ApiKeyProject,
    session: SessionDep,
    ref: Annotated[str, Query(min_length=1, max_length=200)] = "main",
) -> RunOut:
    """Newest completed run of `ref` on the same dataset version and prompt (any prompt version).

    Same dataset version keeps the comparison paired; any prompt version lets a PR that edits
    the prompt be compared with the version main currently runs.
    """
    candidate = await _project_run(session, project, run_id)
    candidate_prompt = await session.get(PromptVersion, candidate.prompt_version_id)
    assert candidate_prompt is not None  # FK guarantees it
    baseline_prompt = aliased(PromptVersion)
    baseline = await session.scalar(
        select(Run)
        .join(baseline_prompt, baseline_prompt.id == Run.prompt_version_id)
        .where(
            Run.project_id == project.id,
            Run.id != candidate.id,
            Run.git_ref == ref,
            Run.status == RunStatus.COMPLETED,
            Run.dataset_version_id == candidate.dataset_version_id,
            baseline_prompt.prompt_id == candidate_prompt.prompt_id,
        )
        .order_by(Run.created_at.desc())
        .limit(1)
    )
    if baseline is None:
        raise not_found("Baseline run")
    return await run_out(session, baseline)


@router.get(
    "/runs/{run_id}/compare/{baseline_id}",
    response_model=RunComparisonOut,
    responses={422: {"description": "Runs evaluated different dataset versions"}},
)
async def compare_ci_runs(
    run_id: uuid.UUID, baseline_id: uuid.UUID, project: ApiKeyProject, session: SessionDep
) -> RunComparisonOut:
    """Same paired bootstrap comparison as the UI endpoint, behind API-key auth."""
    candidate = await _project_run(session, project, run_id)
    baseline = await _project_run(session, project, baseline_id)
    return await compare_pair(session, candidate, baseline)
