"""Project-scoped judge rubrics: create, list and inspect rubrics and their immutable versions.

Roles: viewers read, members create rubrics and versions. Changing criteria = a new version.
"""

import uuid
from dataclasses import asdict
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.deps import (
    CurrentUser,
    ProjectAccess,
    SessionDep,
    not_found,
    require_project_role,
)
from app.models import HumanLabel, HumanLabelValue, Role, Rubric, RubricVersion, RunResult
from app.services.calibration import (
    CLASSES,
    PARTIAL_HIGH,
    PARTIAL_LOW,
    Pair,
    agreement,
    judge_class,
)
from app.services.rubrics import (
    DEFAULT_CRITERIA,
    CriteriaList,
    Criterion,
    create_version,
    get_version,
)

router = APIRouter(prefix="/projects/{project_id}/rubrics", tags=["rubrics"])

ProjectViewer = Annotated[ProjectAccess, Depends(require_project_role(Role.VIEWER))]
ProjectMember = Annotated[ProjectAccess, Depends(require_project_role(Role.MEMBER))]

Note = Annotated[str, Field(max_length=500)]


class RubricCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    criteria: CriteriaList = Field(
        default_factory=lambda: list(DEFAULT_CRITERIA),
        description="Default: correctness, completeness, no_hallucination "
        "(each correct / partial / incorrect).",
    )


class RubricOut(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    description: str
    latest_version: int
    created_at: datetime


class VersionCreate(BaseModel):
    criteria: CriteriaList
    note: Note = ""


class VersionOut(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    rubric_id: uuid.UUID
    version: int
    criteria: list[Criterion]
    note: str
    created_by_id: uuid.UUID | None
    created_at: datetime


async def _rubric(session: AsyncSession, access: ProjectAccess, rubric_id: uuid.UUID) -> Rubric:
    rubric = await session.get(Rubric, rubric_id)
    if rubric is None or rubric.project_id != access.project.id:
        raise not_found("Rubric")
    return rubric


async def _commit(session: AsyncSession, conflict: str, *, flush_only: bool = False) -> None:
    try:
        await (session.flush() if flush_only else session.commit())
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, detail=conflict) from exc


@router.post("", response_model=RubricOut, status_code=status.HTTP_201_CREATED)
async def create_rubric(
    body: RubricCreate, access: ProjectMember, user: CurrentUser, session: SessionDep
) -> Rubric:
    """Create a rubric and its version 1."""
    taken = await session.scalar(
        select(Rubric.id).where(Rubric.project_id == access.project.id, Rubric.name == body.name)
    )
    if taken is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Rubric name already exists")
    rubric = Rubric(
        id=uuid.uuid4(),
        project_id=access.project.id,
        name=body.name,
        description=body.description,
        latest_version=0,
    )
    session.add(rubric)
    # No relationship() between the models: flush the parent before adding its version.
    await _commit(session, "Rubric name already exists", flush_only=True)
    create_version(session, rubric, body.criteria, note="Initial version", user_id=user.id)
    await _commit(session, "Rubric name already exists")
    await session.refresh(rubric)
    return rubric


@router.get("", response_model=list[RubricOut])
async def list_rubrics(access: ProjectViewer, session: SessionDep) -> list[Rubric]:
    result = await session.scalars(
        select(Rubric)
        .where(Rubric.project_id == access.project.id)
        .order_by(Rubric.created_at, Rubric.name)
    )
    return list(result)


@router.get("/{rubric_id}", response_model=RubricOut)
async def get_rubric(rubric_id: uuid.UUID, access: ProjectViewer, session: SessionDep) -> Rubric:
    return await _rubric(session, access, rubric_id)


@router.post(
    "/{rubric_id}/versions", response_model=VersionOut, status_code=status.HTTP_201_CREATED
)
async def add_version(
    rubric_id: uuid.UUID,
    body: VersionCreate,
    access: ProjectMember,
    user: CurrentUser,
    session: SessionDep,
) -> RubricVersion:
    rubric = await _rubric(session, access, rubric_id)
    version = create_version(session, rubric, body.criteria, note=body.note, user_id=user.id)
    await _commit(session, "Concurrent rubric update; retry")
    await session.refresh(version)
    return version


@router.get("/{rubric_id}/versions", response_model=list[VersionOut])
async def list_versions(
    rubric_id: uuid.UUID, access: ProjectViewer, session: SessionDep
) -> list[RubricVersion]:
    rubric = await _rubric(session, access, rubric_id)
    result = await session.scalars(
        select(RubricVersion)
        .where(RubricVersion.rubric_id == rubric.id)
        .order_by(RubricVersion.version)
    )
    return list(result)


@router.get("/{rubric_id}/versions/{version}", response_model=VersionOut)
async def get_version_detail(
    rubric_id: uuid.UUID, version: int, access: ProjectViewer, session: SessionDep
) -> RubricVersion:
    rubric = await _rubric(session, access, rubric_id)
    row = await get_version(session, rubric, version)
    if row is None:
        raise not_found("Rubric version")
    return row


class AgreementOut(BaseModel):
    n: int = Field(description="Number of paired labels.")
    percent: float | None = Field(description="Observed agreement, 0..1. None without pairs.")
    kappa: float | None = Field(description="Cohen's kappa. None when undefined.")
    matrix: list[list[int]] = Field(description="Confusion matrix; rows and columns in `classes`.")


class VersionCalibration(BaseModel):
    rubric_version_id: uuid.UUID
    version: int
    created_at: datetime
    judge_vs_human: AgreementOut = Field(description="Rows: human label, columns: judge class.")
    retest: AgreementOut = Field(description="Rows: first label, columns: retest label.")


class CalibrationOut(BaseModel):
    rubric_id: uuid.UUID
    classes: list[HumanLabelValue]
    judge_bands: list[float] = Field(description="Judge scores in [low, high] read as partial.")
    versions: list[VersionCalibration] = Field(description="Newest version first.")


@router.get("/{rubric_id}/calibration", response_model=CalibrationOut)
async def calibration(
    rubric_id: uuid.UUID, access: ProjectViewer, session: SessionDep
) -> CalibrationOut:
    """Judge-vs-human agreement and human test-retest, per rubric version (the history).

    Pairs come from blind review labels on results the judge scored with that version.
    """
    rubric = await _rubric(session, access, rubric_id)
    versions = list(
        await session.scalars(
            select(RubricVersion)
            .where(RubricVersion.rubric_id == rubric.id)
            .order_by(RubricVersion.version.desc())
        )
    )
    version_ids = [version.id for version in versions]
    judge_pairs: dict[uuid.UUID, list[Pair]] = {vid: [] for vid in version_ids}
    retest_pairs: dict[uuid.UUID, list[Pair]] = {vid: [] for vid in version_ids}

    judged = await session.execute(
        select(RunResult.rubric_version_id, HumanLabel.label, RunResult.judge_score)
        .join(RunResult, RunResult.id == HumanLabel.result_id)
        .where(
            HumanLabel.project_id == access.project.id,
            HumanLabel.is_retest.is_(False),
            RunResult.rubric_version_id.in_(version_ids),
            RunResult.judge_score.is_not(None),
        )
    )
    for version_id, human, score in judged:
        if version_id is not None and score is not None:  # filtered above; narrows the types
            judge_pairs[version_id].append((human, judge_class(score)))

    # A self-join: each retest label next to the same person's first label for that result.
    first, second = aliased(HumanLabel), aliased(HumanLabel)
    retested = await session.execute(
        select(RunResult.rubric_version_id, first.label, second.label)
        .join(
            second,
            (second.result_id == first.result_id)
            & (second.labeller_id == first.labeller_id)
            & second.is_retest.is_(True),
        )
        .join(RunResult, RunResult.id == first.result_id)
        .where(
            first.project_id == access.project.id,
            first.is_retest.is_(False),
            RunResult.rubric_version_id.in_(version_ids),
        )
    )
    for version_id, before, after in retested:
        if version_id is not None:
            retest_pairs[version_id].append((before, after))

    return CalibrationOut(
        rubric_id=rubric.id,
        classes=list(CLASSES),
        judge_bands=[PARTIAL_LOW, PARTIAL_HIGH],
        versions=[
            VersionCalibration(
                rubric_version_id=version.id,
                version=version.version,
                created_at=version.created_at,
                judge_vs_human=AgreementOut(**asdict(agreement(judge_pairs[version.id]))),
                retest=AgreementOut(**asdict(agreement(retest_pairs[version.id]))),
            )
            for version in versions
        ],
    )
