import uuid
from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

from app.core.config import Settings
from app.core.security import create_token
from app.models import User
from tests.conftest import bearer, register


async def test_register_returns_tokens_and_stores_hashed_password(
    api: AsyncClient, db_app: FastAPI
) -> None:
    tokens = await register(api, "Ada@Example.com")

    assert tokens["token_type"] == "bearer"
    assert tokens["expires_in"] == 15 * 60
    async with db_app.state.sessionmaker() as session:
        user = await session.scalar(select(User))
    assert user is not None
    assert user.email == "ada@example.com"  # normalized
    assert "correct-horse" not in user.password_hash


async def test_register_duplicate_email_conflicts(api: AsyncClient) -> None:
    await register(api, "ada@example.com")

    response = await api.post(
        "/auth/register",
        json={"email": "ADA@example.com", "password": "another-pass", "organization_name": "X"},
    )

    assert response.status_code == 409


async def test_register_validates_input(api: AsyncClient) -> None:
    response = await api.post(
        "/auth/register",
        json={"email": "not-an-email", "password": "short", "organization_name": ""},
    )

    assert response.status_code == 422


async def test_login_success_and_failures(api: AsyncClient) -> None:
    await register(api, "ada@example.com")

    ok = await api.post(
        "/auth/login", json={"email": "ada@example.com", "password": "correct-horse"}
    )
    wrong = await api.post(
        "/auth/login", json={"email": "ada@example.com", "password": "nope-nope"}
    )
    unknown = await api.post("/auth/login", json={"email": "bob@example.com", "password": "x"})

    assert ok.status_code == 200
    assert (await api.get("/auth/me", headers=bearer(ok.json()["access_token"]))).status_code == 200
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()  # no hint about which emails exist


async def test_me_lists_owner_membership(api: AsyncClient) -> None:
    tokens = await register(api, "ada@example.com", org="Ada Labs")

    me = (await api.get("/auth/me", headers=tokens["headers"])).json()

    assert me["email"] == "ada@example.com"
    assert me["memberships"] == [
        {"organization_id": str(tokens["org_id"]), "organization_name": "Ada Labs", "role": "owner"}
    ]


async def test_refresh_issues_new_pair(api: AsyncClient) -> None:
    tokens = await register(api, "ada@example.com")

    response = await api.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})

    assert response.status_code == 200
    new_access = response.json()["access_token"]
    assert new_access != tokens["access_token"]
    assert (await api.get("/auth/me", headers=bearer(new_access))).status_code == 200


async def test_refresh_rejects_access_token(api: AsyncClient) -> None:
    tokens = await register(api, "ada@example.com")

    response = await api.post("/auth/refresh", json={"refresh_token": tokens["access_token"]})

    assert response.status_code == 401


async def test_refresh_token_cannot_be_used_as_access_token(api: AsyncClient) -> None:
    tokens = await register(api, "ada@example.com")

    response = await api.get("/auth/me", headers=bearer(tokens["refresh_token"]))

    assert response.status_code == 401


async def test_expired_tokens_are_rejected(api: AsyncClient, settings: Settings) -> None:
    await register(api, "ada@example.com")
    me = await api.post(
        "/auth/login", json={"email": "ada@example.com", "password": "correct-horse"}
    )
    user_id = uuid.UUID(
        (await api.get("/auth/me", headers=bearer(me.json()["access_token"]))).json()["id"]
    )
    long_ago = datetime.now(UTC) - timedelta(days=settings.refresh_token_ttl_days + 1)

    expired_access = create_token(user_id, "access", settings, now=long_ago)
    expired_refresh = create_token(user_id, "refresh", settings, now=long_ago)

    response = await api.get("/auth/me", headers=bearer(expired_access))
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    refresh = await api.post("/auth/refresh", json={"refresh_token": expired_refresh})
    assert refresh.status_code == 401


async def test_missing_or_garbage_token_is_401(api: AsyncClient) -> None:
    assert (await api.get("/auth/me")).status_code == 401
    assert (await api.get("/auth/me", headers=bearer("not.a.jwt"))).status_code == 401
