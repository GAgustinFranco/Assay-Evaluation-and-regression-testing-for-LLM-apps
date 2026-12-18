"""Project-scoped datasets: metadata CRUD, immutable versions, CSV import and case listing.

Roles: viewers read, members create versions/import, owners archive datasets.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated, Any, Literal, Self

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    CurrentUser,
    ProjectAccess,
    SessionDep,
    not_found,
    require_project_role,
    utcnow,
)
from app.models import Dataset, DatasetCase, DatasetVersion, RagCollection, Role, Split
from app.services.checks import CheckList, CheckSpec, dump_checks
from app.services.datasets import (
    MAX_CSV_BYTES,
    CaseIn,
    CaseUse,
    CsvImportError,
    UniqueCases,
    VersionMode,
    cases_for,
    create_version,
    get_version,
    parse_csv,
)
from app.services.online_eval import TraceFilter, sample_traces

router = APIRouter(prefix="/projects/{project_id}/datasets", tags=["datasets"])

ProjectViewer = Annotated[ProjectAccess, Depends(require_project_role(Role.VIEWER))]
ProjectMember = Annotated[ProjectAccess, Depends(require_project_role(Role.MEMBER))]
ProjectOwner = Annotated[ProjectAccess, Depends(require_project_role(Role.OWNER))]

Note = Annotated[str, Field(max_length=500)]


class DatasetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    holdout_fraction: float = Field(default=0.2, ge=0.0, le=0.5)
    cases: UniqueCases = []
    checks: CheckList = Field(default=[], description="Default deterministic checks for runs.")


class DatasetUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    checks: CheckList | None = None


class DatasetOut(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    description: str
    holdout_fraction: float
    latest_version: int
    checks: list[CheckSpec]
    created_at: datetime


class VersionCreate(BaseModel):
    cases: UniqueCases
    mode: VersionMode = VersionMode.REPLACE
    note: Note = ""


class VersionOut(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    dataset_id: uuid.UUID
    version: int
    note: str
    case_count: int
    holdout_count: int
    created_by_id: uuid.UUID | None
    created_at: datetime


class VersionDetail(VersionOut):
    categories: dict[str, int]


class CaseOut(BaseModel):
    model_config = {"from_attributes": True}

    key: str
    position: int
    question: str
    expected_answer: str
    category: str
    split: Split


async def _dataset(session: AsyncSession, access: ProjectAccess, dataset_id: uuid.UUID) -> Dataset:
    dataset = await session.get(Dataset, dataset_id)
    if dataset is None or dataset.project_id != access.project.id or dataset.archived_at:
        raise not_found("Dataset")
    return dataset


async def _version(session: AsyncSession, dataset: Dataset, number: int) -> DatasetVersion:
    version = await get_version(session, dataset, number)
    if version is None:
        raise not_found("Dataset version")
    return version


@asynccontextmanager
async def _saving(session: AsyncSession, conflict: str) -> AsyncIterator[None]:
    """Run the writes in the block, then commit; unique-constraint races/duplicates become 409.

    `create_version` flushes inside the block, so the IntegrityError can surface there too.
    """
    try:
        yield
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, detail=conflict) from exc


async def _name_taken(session: AsyncSession, project_id: uuid.UUID, name: str) -> bool:
    existing = await session.scalar(
        select(Dataset.id).where(Dataset.project_id == project_id, Dataset.name == name)
    )
    return existing is not None


@router.post("", response_model=DatasetOut, status_code=status.HTTP_201_CREATED)
async def create_dataset(
    body: DatasetCreate, access: ProjectMember, user: CurrentUser, session: SessionDep
) -> Dataset:
    """Create a dataset and its version 1 (possibly empty)."""
    if await _name_taken(session, access.project.id, body.name):
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Dataset name already exists")
    dataset = Dataset(
        id=uuid.uuid4(),
        project_id=access.project.id,
        name=body.name,
        description=body.description,
        holdout_fraction=body.holdout_fraction,
        latest_version=0,
        checks=dump_checks(body.checks),
    )
    async with _saving(session, "Dataset name already exists"):
        session.add(dataset)
        await create_version(session, dataset, body.cases, note="Initial version", user_id=user.id)
    await session.refresh(dataset)
    return dataset


@router.get("", response_model=list[DatasetOut])
async def list_datasets(access: ProjectViewer, session: SessionDep) -> list[Dataset]:
    return await active_datasets(session, access.project.id)


async def active_datasets(session: AsyncSession, project_id: uuid.UUID) -> list[Dataset]:
    """Datasets of a project that are not archived (shared with the API-key endpoint)."""
    result = await session.scalars(
        select(Dataset)
        .where(Dataset.project_id == project_id, Dataset.archived_at.is_(None))
        .order_by(Dataset.created_at, Dataset.name)
    )
    return list(result)


@router.get("/{dataset_id}", response_model=DatasetOut)
async def get_dataset(dataset_id: uuid.UUID, access: ProjectViewer, session: SessionDep) -> Dataset:
    return await _dataset(session, access, dataset_id)


@router.patch("/{dataset_id}", response_model=DatasetOut)
async def update_dataset(
    dataset_id: uuid.UUID, body: DatasetUpdate, access: ProjectMember, session: SessionDep
) -> Dataset:
    """Edit metadata only: content changes go through new versions."""
    dataset = await _dataset(session, access, dataset_id)
    if body.name is not None and body.name != dataset.name:
        if await _name_taken(session, access.project.id, body.name):
            raise HTTPException(status.HTTP_409_CONFLICT, detail="Dataset name already exists")
        dataset.name = body.name
    if body.description is not None:
        dataset.description = body.description
    if body.checks is not None:  # metadata, not content: runs keep their own snapshot
        dataset.checks = dump_checks(body.checks)
    async with _saving(session, "Dataset name already exists"):
        pass  # the changes above are flushed by the commit
    return dataset


@router.delete("/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def archive_dataset(dataset_id: uuid.UUID, access: ProjectOwner, session: SessionDep) -> None:
    """Soft delete: hidden from the API, but versions remain for runs that used them."""
    dataset = await _dataset(session, access, dataset_id)
    dataset.archived_at = utcnow()
    await session.commit()


@router.post(
    "/{dataset_id}/versions", response_model=VersionOut, status_code=status.HTTP_201_CREATED
)
async def add_version(
    dataset_id: uuid.UUID,
    body: VersionCreate,
    access: ProjectMember,
    user: CurrentUser,
    session: SessionDep,
) -> DatasetVersion:
    dataset = await _dataset(session, access, dataset_id)
    async with _saving(session, "Concurrent dataset update; retry"):
        version = await create_version(
            session, dataset, body.cases, mode=body.mode, note=body.note, user_id=user.id
        )
    await session.refresh(version)  # load server-generated created_at
    return version


@router.post(
    "/{dataset_id}/import",
    response_model=VersionOut,
    status_code=status.HTTP_201_CREATED,
    # The body is raw CSV (not JSON), so we document it by hand for OpenAPI.
    openapi_extra={
        "requestBody": {"required": True, "content": {"text/csv": {"schema": {"type": "string"}}}}
    },
    responses={422: {"description": "Row-level CSV validation errors; nothing is imported"}},
)
async def import_csv(
    dataset_id: uuid.UUID,
    request: Request,
    access: ProjectMember,
    user: CurrentUser,
    session: SessionDep,
    mode: VersionMode = VersionMode.REPLACE,
    note: Annotated[str, Query(max_length=500)] = "CSV import",
) -> DatasetVersion:
    """Import `question,expected_answer,category[,key]` rows as a new version (all or nothing)."""
    dataset = await _dataset(session, access, dataset_id)
    data = await request.body()
    if len(data) > MAX_CSV_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="CSV too large")
    try:
        cases = parse_csv(data)
    except CsvImportError as exc:
        detail: dict[str, Any] = {
            "message": "CSV validation failed; nothing was imported",
            "errors": [error.model_dump() for error in exc.errors],
        }
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail) from exc
    async with _saving(session, "Concurrent dataset update; retry"):
        version = await create_version(
            session, dataset, cases, mode=mode, note=note, user_id=user.id
        )
    await session.refresh(version)  # load server-generated created_at
    return version


class TraceSampleRequest(BaseModel):
    collection_id: uuid.UUID = Field(description="RAG collection whose stored traces are sampled.")
    size: int = Field(default=20, ge=1, le=500, description="Most new cases to add.")
    seed: int = Field(default=0, description="Same seed + same traces = same sample.")
    since: datetime | None = Field(default=None, description="Traces created at or after this.")
    until: datetime | None = Field(default=None, description="Traces created before this.")
    grounded: bool | None = Field(
        default=None, description="Only traces the verifier accepted (true) or rejected (false)."
    )
    route: Literal["kb", "direct"] | None = Field(default=None, description="Router path filter.")
    category: str = Field(default="production", min_length=1, max_length=100)
    dry_run: bool = Field(default=False, description="Preview the sample without a new version.")

    @model_validator(mode="after")
    def _window(self) -> Self:
        if self.since and self.until and self.since >= self.until:
            raise ValueError("since must be before until")
        return self


class TraceSampleOut(BaseModel):
    eligible: int
    sampled_trace_ids: list[uuid.UUID]
    skipped_existing: int
    skipped_duplicates: int
    skipped_blank: int
    cases: list[CaseIn]
    version: VersionOut | None


@router.post("/{dataset_id}/sample-traces", response_model=TraceSampleOut)
async def sample_production_traces(
    dataset_id: uuid.UUID,
    body: TraceSampleRequest,
    access: ProjectMember,
    user: CurrentUser,
    session: SessionDep,
) -> TraceSampleOut:
    """Online eval: turn a reproducible random sample of stored RAG traces into new cases.

    Each case keeps the production question and uses the production answer as a candidate
    `expected_answer` (review it before trusting it). Questions already in the dataset are
    skipped, so curated cases are never overwritten; existing cases carry over (merge).
    """
    dataset = await _dataset(session, access, dataset_id)
    collection = await session.get(RagCollection, body.collection_id)
    if collection is None or collection.project_id != access.project.id:
        raise not_found("Collection")
    where = TraceFilter(
        collection_id=collection.id,
        since=body.since,
        until=body.until,
        grounded=body.grounded,
        route=body.route,
    )
    async with _saving(session, "Concurrent dataset update; retry"):
        result = await sample_traces(
            session,
            dataset,
            where,
            size=body.size,
            seed=body.seed,
            category=body.category,
            dry_run=body.dry_run,
            user_id=user.id,
        )
    if result.version is not None:
        await session.refresh(result.version)  # load server-generated created_at
    return TraceSampleOut(
        eligible=result.eligible,
        sampled_trace_ids=result.sampled_trace_ids,
        skipped_existing=result.skipped_existing,
        skipped_duplicates=result.skipped_duplicates,
        skipped_blank=result.skipped_blank,
        cases=result.cases,
        version=VersionOut.model_validate(result.version) if result.version else None,
    )


@router.get("/{dataset_id}/versions", response_model=list[VersionOut])
async def list_versions(
    dataset_id: uuid.UUID, access: ProjectViewer, session: SessionDep
) -> list[DatasetVersion]:
    dataset = await _dataset(session, access, dataset_id)
    result = await session.scalars(
        select(DatasetVersion)
        .where(DatasetVersion.dataset_id == dataset.id)
        .order_by(DatasetVersion.version)
    )
    return list(result)


@router.get("/{dataset_id}/versions/{version}", response_model=VersionDetail)
async def get_version_detail(
    dataset_id: uuid.UUID, version: int, access: ProjectViewer, session: SessionDep
) -> VersionDetail:
    dataset = await _dataset(session, access, dataset_id)
    row = await _version(session, dataset, version)
    counts = await session.execute(
        select(DatasetCase.category, func.count())
        .where(DatasetCase.version_id == row.id)
        .group_by(DatasetCase.category)
        .order_by(DatasetCase.category)
    )
    categories = {category: count for category, count in counts}
    return VersionDetail(**VersionOut.model_validate(row).model_dump(), categories=categories)


@router.get("/{dataset_id}/versions/{version}/cases", response_model=list[CaseOut])
async def list_cases(
    dataset_id: uuid.UUID,
    version: int,
    access: ProjectViewer,
    session: SessionDep,
    use: CaseUse = "evaluation",
    category: str | None = None,
) -> list[DatasetCase]:
    """`use=tuning` returns only dev cases: holdout never feeds prompt tuning."""
    dataset = await _dataset(session, access, dataset_id)
    row = await _version(session, dataset, version)
    return await cases_for(session, row, use, category)
