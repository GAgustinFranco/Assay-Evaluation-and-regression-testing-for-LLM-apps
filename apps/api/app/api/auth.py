"""Register, login, refresh and current-user endpoints (JWT access + refresh tokens)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, status
from pydantic import AfterValidator, BaseModel, Field
from sqlalchemy import select

from app.api.deps import CurrentUser, SessionDep, SettingsDep, unauthorized
from app.core.security import (
    InvalidTokenError,
    create_token_pair,
    decode_token,
    hash_password,
    verify_password,
)
from app.models import Membership, Organization, Role, User

router = APIRouter(prefix="/auth", tags=["auth"])


def _normalize_email(value: str) -> str:
    value = value.strip().lower()
    local, _, domain = value.partition("@")
    if not local or "." not in domain:
        raise ValueError("invalid email address")
    return value


# AfterValidator runs our function after Pydantic's own `str` validation.
Email = Annotated[str, Field(max_length=320), AfterValidator(_normalize_email)]


class RegisterRequest(BaseModel):
    email: Email
    password: str = Field(min_length=8, max_length=128)
    organization_name: str = Field(min_length=1, max_length=200)


class LoginRequest(BaseModel):
    email: Email
    password: str = Field(max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class MembershipOut(BaseModel):
    organization_id: uuid.UUID
    organization_name: str
    role: Role


class MeResponse(BaseModel):
    id: uuid.UUID
    email: str
    memberships: list[MembershipOut]


def _tokens(user_id: uuid.UUID, settings: SettingsDep) -> TokenResponse:
    pair = create_token_pair(user_id, settings)
    return TokenResponse(
        access_token=pair.access_token,
        refresh_token=pair.refresh_token,
        expires_in=pair.expires_in,
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    body: RegisterRequest, session: SessionDep, settings: SettingsDep
) -> TokenResponse:
    """Create a user plus their first organization, where they are the owner."""
    if await session.scalar(select(User.id).where(User.email == body.email)):
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Email already registered")
    user = User(email=body.email, password_hash=hash_password(body.password))
    organization = Organization(name=body.organization_name)
    session.add_all([user, organization])
    await session.flush()  # runs the INSERTs, which applies the Python-side uuid4 defaults
    session.add(Membership(user_id=user.id, organization_id=organization.id, role=Role.OWNER))
    await session.commit()
    return _tokens(user.id, settings)


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest, session: SessionDep, settings: SettingsDep) -> TokenResponse:
    user = await session.scalar(select(User).where(User.email == body.email))
    # Same message for unknown email and wrong password: don't reveal which emails exist.
    if user is None or not verify_password(body.password, user.password_hash):
        raise unauthorized("Incorrect email or password")
    return _tokens(user.id, settings)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    body: RefreshRequest, session: SessionDep, settings: SettingsDep
) -> TokenResponse:
    """Exchange a valid refresh token for a new access + refresh pair."""
    try:
        user_id = decode_token(body.refresh_token, "refresh", settings)
    except InvalidTokenError as exc:
        raise unauthorized("Invalid or expired refresh token") from exc
    if await session.get(User, user_id) is None:
        raise unauthorized("User no longer exists")
    return _tokens(user_id, settings)


@router.get("/me", response_model=MeResponse)
async def me(user: CurrentUser, session: SessionDep) -> MeResponse:
    rows = await session.execute(
        select(Membership.organization_id, Organization.name, Membership.role)
        .join(Organization, Organization.id == Membership.organization_id)
        .where(Membership.user_id == user.id)
        .order_by(Organization.name)
    )
    return MeResponse(
        id=user.id,
        email=user.email,
        memberships=[
            MembershipOut(organization_id=org_id, organization_name=name, role=role)
            for org_id, name, role in rows
        ],
    )
