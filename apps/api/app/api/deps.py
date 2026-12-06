"""Shared FastAPI dependencies: settings, DB session, authentication and tenant/role checks.

Tenancy rule: a caller who is not a member of an organization gets 404 (not 403) for its
resources, so IDs of other tenants cannot even be probed for existence.
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import InvalidTokenError, decode_token, hash_api_key
from app.db.session import get_session
from app.models import ApiKey, Membership, Project, Role, User

# `Annotated[T, Depends(f)]` aliases keep endpoint signatures short and fully typed.
SessionDep = Annotated[AsyncSession, Depends(get_session)]

# auto_error=False: we raise our own 401 (with WWW-Authenticate) instead of FastAPI's default.
_bearer = HTTPBearer(auto_error=False)


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


SettingsDep = Annotated[Settings, Depends(get_app_settings)]


def unauthorized(detail: str = "Not authenticated") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def not_found(what: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{what} not found")


async def get_current_user(
    session: SessionDep,
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if credentials is None:
        raise unauthorized()
    try:
        user_id = decode_token(credentials.credentials, "access", settings)
    except InvalidTokenError as exc:
        raise unauthorized("Invalid or expired token") from exc
    user = await session.get(User, user_id)
    if user is None:
        raise unauthorized("User no longer exists")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def _membership(session: AsyncSession, user: User, org_id: uuid.UUID) -> Membership | None:
    return await session.scalar(
        select(Membership).where(
            Membership.user_id == user.id, Membership.organization_id == org_id
        )
    )


def _check_role(membership: Membership, required: Role) -> None:
    if not membership.role.allows(required):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Requires role '{required}' or higher",
        )


def require_org_role(required: Role) -> Callable[..., Awaitable[Membership]]:
    """Dependency factory: `Depends(require_org_role(Role.OWNER))` on routes with `{org_id}`."""

    async def dependency(org_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Membership:
        membership = await _membership(session, user, org_id)
        if membership is None:
            raise not_found("Organization")
        _check_role(membership, required)
        return membership

    return dependency


@dataclass(frozen=True)
class ProjectAccess:
    project: Project
    membership: Membership


def require_project_role(required: Role) -> Callable[..., Awaitable[ProjectAccess]]:
    """Like `require_org_role` for routes with `{project_id}`: role comes from the project's org."""

    async def dependency(
        project_id: uuid.UUID, user: CurrentUser, session: SessionDep
    ) -> ProjectAccess:
        project = await session.get(Project, project_id)
        membership = await _membership(session, user, project.organization_id) if project else None
        if project is None or membership is None:
            raise not_found("Project")
        _check_role(membership, required)
        return ProjectAccess(project=project, membership=membership)

    return dependency


async def get_api_key_project(
    session: SessionDep,
    x_api_key: Annotated[str | None, Header()] = None,
) -> Project:
    """CI/CLI auth: `X-API-Key: assay_...` resolves to exactly one project."""
    if not x_api_key:
        raise unauthorized("Missing X-API-Key header")
    api_key = await session.scalar(select(ApiKey).where(ApiKey.key_hash == hash_api_key(x_api_key)))
    if api_key is None or api_key.revoked_at is not None:
        raise unauthorized("Invalid or revoked API key")
    project = await session.get(Project, api_key.project_id)
    if project is None:
        raise unauthorized("Invalid or revoked API key")
    return project


ApiKeyProject = Annotated[Project, Depends(get_api_key_project)]


def utcnow() -> datetime:
    return datetime.now(UTC)
