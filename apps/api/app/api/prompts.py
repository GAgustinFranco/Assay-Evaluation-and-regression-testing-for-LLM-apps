"""Project-scoped prompts: metadata CRUD, immutable versions, rendering and version diffs.

Roles: viewers read and render, members create prompts/versions, owners archive prompts.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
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
from app.models import Prompt, PromptVersion, Role
from app.services.prompts import (
    RenderError,
    TemplateSyntaxError,
    create_version,
    get_version,
    render,
    unified_diff,
)

router = APIRouter(prefix="/projects/{project_id}/prompts", tags=["prompts"])

ProjectViewer = Annotated[ProjectAccess, Depends(require_project_role(Role.VIEWER))]
ProjectMember = Annotated[ProjectAccess, Depends(require_project_role(Role.MEMBER))]
ProjectOwner = Annotated[ProjectAccess, Depends(require_project_role(Role.OWNER))]

Template = Annotated[str, Field(min_length=1, max_length=100_000)]
Note = Annotated[str, Field(max_length=500)]


class PromptCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    template: Template


class PromptUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)


class PromptOut(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    description: str
    latest_version: int
    created_at: datetime


class VersionCreate(BaseModel):
    template: Template
    note: Note = ""


class VersionOut(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    prompt_id: uuid.UUID
    version: int
    template: str
    variables: list[str]
    note: str
    created_by_id: uuid.UUID | None
    created_at: datetime


class RenderIn(BaseModel):
    variables: dict[str, str] = {}


class RenderOut(BaseModel):
    text: str


class DiffOut(BaseModel):
    from_version: int
    to_version: int
    diff: str  # unified diff of the templates; empty when they are identical
    added_variables: list[str]
    removed_variables: list[str]


async def _prompt(session: AsyncSession, access: ProjectAccess, prompt_id: uuid.UUID) -> Prompt:
    prompt = await session.get(Prompt, prompt_id)
    if prompt is None or prompt.project_id != access.project.id or prompt.archived_at:
        raise not_found("Prompt")
    return prompt


async def _version(session: AsyncSession, prompt: Prompt, number: int) -> PromptVersion:
    version = await get_version(session, prompt, number)
    if version is None:
        raise not_found("Prompt version")
    return version


def _new_version(
    session: AsyncSession, prompt: Prompt, template: str, note: str, user_id: uuid.UUID
) -> PromptVersion:
    try:
        return create_version(session, prompt, template, note=note, user_id=user_id)
    except TemplateSyntaxError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc


async def _commit(session: AsyncSession, conflict: str, *, flush_only: bool = False) -> None:
    """Commit (or just flush), turning unique-constraint races/duplicates into 409."""
    try:
        await (session.flush() if flush_only else session.commit())
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, detail=conflict) from exc


async def _name_taken(session: AsyncSession, project_id: uuid.UUID, name: str) -> bool:
    existing = await session.scalar(
        select(Prompt.id).where(Prompt.project_id == project_id, Prompt.name == name)
    )
    return existing is not None


@router.post("", response_model=PromptOut, status_code=status.HTTP_201_CREATED)
async def create_prompt(
    body: PromptCreate, access: ProjectMember, user: CurrentUser, session: SessionDep
) -> Prompt:
    """Create a prompt and its version 1."""
    if await _name_taken(session, access.project.id, body.name):
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Prompt name already exists")
    prompt = Prompt(
        id=uuid.uuid4(),
        project_id=access.project.id,
        name=body.name,
        description=body.description,
        latest_version=0,
    )
    session.add(prompt)
    # No relationship() links the models, so SQLAlchemy may not order the INSERTs by foreign key:
    # flush the prompt before adding the version that references it.
    await _commit(session, "Prompt name already exists", flush_only=True)
    _new_version(session, prompt, body.template, "Initial version", user.id)
    await _commit(session, "Prompt name already exists")
    await session.refresh(prompt)
    return prompt


@router.get("", response_model=list[PromptOut])
async def list_prompts(access: ProjectViewer, session: SessionDep) -> list[Prompt]:
    return await active_prompts(session, access.project.id)


async def active_prompts(session: AsyncSession, project_id: uuid.UUID) -> list[Prompt]:
    """Prompts of a project that are not archived (shared with the API-key endpoint)."""
    result = await session.scalars(
        select(Prompt)
        .where(Prompt.project_id == project_id, Prompt.archived_at.is_(None))
        .order_by(Prompt.created_at, Prompt.name)
    )
    return list(result)


@router.get("/{prompt_id}", response_model=PromptOut)
async def get_prompt(prompt_id: uuid.UUID, access: ProjectViewer, session: SessionDep) -> Prompt:
    return await _prompt(session, access, prompt_id)


@router.patch("/{prompt_id}", response_model=PromptOut)
async def update_prompt(
    prompt_id: uuid.UUID, body: PromptUpdate, access: ProjectMember, session: SessionDep
) -> Prompt:
    """Edit metadata only: template changes go through new versions."""
    prompt = await _prompt(session, access, prompt_id)
    if body.name is not None and body.name != prompt.name:
        if await _name_taken(session, access.project.id, body.name):
            raise HTTPException(status.HTTP_409_CONFLICT, detail="Prompt name already exists")
        prompt.name = body.name
    if body.description is not None:
        prompt.description = body.description
    await _commit(session, "Prompt name already exists")
    return prompt


@router.delete("/{prompt_id}", status_code=status.HTTP_204_NO_CONTENT)
async def archive_prompt(prompt_id: uuid.UUID, access: ProjectOwner, session: SessionDep) -> None:
    """Soft delete: hidden from the API, but versions remain for runs that used them."""
    prompt = await _prompt(session, access, prompt_id)
    prompt.archived_at = utcnow()
    await session.commit()


@router.post(
    "/{prompt_id}/versions", response_model=VersionOut, status_code=status.HTTP_201_CREATED
)
async def add_version(
    prompt_id: uuid.UUID,
    body: VersionCreate,
    access: ProjectMember,
    user: CurrentUser,
    session: SessionDep,
) -> PromptVersion:
    prompt = await _prompt(session, access, prompt_id)
    version = _new_version(session, prompt, body.template, body.note, user.id)
    await _commit(session, "Concurrent prompt update; retry")
    await session.refresh(version)  # load server-generated created_at
    return version


@router.get("/{prompt_id}/versions", response_model=list[VersionOut])
async def list_versions(
    prompt_id: uuid.UUID, access: ProjectViewer, session: SessionDep
) -> list[PromptVersion]:
    prompt = await _prompt(session, access, prompt_id)
    result = await session.scalars(
        select(PromptVersion)
        .where(PromptVersion.prompt_id == prompt.id)
        .order_by(PromptVersion.version)
    )
    return list(result)


@router.get("/{prompt_id}/versions/{version}", response_model=VersionOut)
async def get_version_detail(
    prompt_id: uuid.UUID, version: int, access: ProjectViewer, session: SessionDep
) -> PromptVersion:
    prompt = await _prompt(session, access, prompt_id)
    return await _version(session, prompt, version)


@router.post(
    "/{prompt_id}/versions/{version}/render",
    response_model=RenderOut,
    responses={422: {"description": "Missing or unexpected variables"}},
)
async def render_version(
    prompt_id: uuid.UUID,
    version: int,
    body: RenderIn,
    access: ProjectViewer,
    session: SessionDep,
) -> RenderOut:
    """Fill the template with `variables`; every declared variable is required, extras rejected."""
    prompt = await _prompt(session, access, prompt_id)
    row = await _version(session, prompt, version)
    try:
        return RenderOut(text=render(row.template, body.variables))
    except RenderError as exc:
        detail: dict[str, Any] = {
            "message": str(exc),
            "missing": exc.missing,
            "unexpected": exc.unexpected,
        }
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail) from exc


@router.get("/{prompt_id}/diff", response_model=DiffOut)
async def diff_versions(
    prompt_id: uuid.UUID,
    access: ProjectViewer,
    session: SessionDep,
    # `alias` lets the query string use `from`, a reserved word in Python.
    from_version: Annotated[int, Query(alias="from", ge=1)],
    to_version: Annotated[int, Query(alias="to", ge=1)],
) -> DiffOut:
    """Unified diff of the templates of two versions (`?from=1&to=2`), plus variable changes."""
    prompt = await _prompt(session, access, prompt_id)
    old = await _version(session, prompt, from_version)
    new = await _version(session, prompt, to_version)
    return DiffOut(
        from_version=old.version,
        to_version=new.version,
        diff=unified_diff(old, new),
        added_variables=[name for name in new.variables if name not in old.variables],
        removed_variables=[name for name in old.variables if name not in new.variables],
    )
