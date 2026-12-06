"""Project-scoped routes: read a project and manage its API keys (owners only)."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import (
    CurrentUser,
    ProjectAccess,
    SessionDep,
    not_found,
    require_project_role,
    utcnow,
)
from app.api.organizations import ProjectOut
from app.core.security import generate_api_key, hash_api_key
from app.models import ApiKey, Project, Role

router = APIRouter(prefix="/projects", tags=["projects"])

ProjectViewer = Annotated[ProjectAccess, Depends(require_project_role(Role.VIEWER))]
ProjectOwner = Annotated[ProjectAccess, Depends(require_project_role(Role.OWNER))]


class ApiKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class ApiKeyOut(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    key_prefix: str
    created_at: datetime
    revoked_at: datetime | None


class ApiKeyCreated(ApiKeyOut):
    key: str = Field(description="The raw key. Shown only once; store it as a CI secret.")


@router.get("/{project_id}", response_model=ProjectOut)
async def get_project(access: ProjectViewer) -> Project:
    return access.project


@router.post(
    "/{project_id}/api-keys", response_model=ApiKeyCreated, status_code=status.HTTP_201_CREATED
)
async def create_api_key(
    body: ApiKeyCreate, access: ProjectOwner, user: CurrentUser, session: SessionDep
) -> ApiKeyCreated:
    raw_key = generate_api_key()
    api_key = ApiKey(
        project_id=access.project.id,
        created_by_id=user.id,
        name=body.name,
        key_prefix=raw_key[:12],
        key_hash=hash_api_key(raw_key),
    )
    session.add(api_key)
    await session.commit()
    await session.refresh(api_key)  # load server-generated created_at
    return ApiKeyCreated(**ApiKeyOut.model_validate(api_key).model_dump(), key=raw_key)


@router.get("/{project_id}/api-keys", response_model=list[ApiKeyOut])
async def list_api_keys(access: ProjectOwner, session: SessionDep) -> list[ApiKey]:
    result = await session.scalars(
        select(ApiKey).where(ApiKey.project_id == access.project.id).order_by(ApiKey.created_at)
    )
    return list(result)


@router.delete("/{project_id}/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_api_key(key_id: uuid.UUID, access: ProjectOwner, session: SessionDep) -> None:
    """Soft-revoke (keeps an audit trail); revoked keys stop authenticating immediately."""
    api_key = await session.get(ApiKey, key_id)
    if api_key is None or api_key.project_id != access.project.id:
        raise not_found("API key")
    if api_key.revoked_at is None:
        api_key.revoked_at = utcnow()
        await session.commit()
