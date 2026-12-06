"""Role checks, cross-tenant isolation and API-key auth for CI endpoints."""

from typing import Any

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

from app.models import ApiKey
from tests.conftest import register


async def _project(api: AsyncClient, owner: dict[str, Any], name: str = "rag-bot") -> str:
    response = await api.post(
        f"/organizations/{owner['org_id']}/projects", json={"name": name}, headers=owner["headers"]
    )
    assert response.status_code == 201, response.text
    project_id: str = response.json()["id"]
    return project_id


async def _join(api: AsyncClient, owner: dict[str, Any], email: str, role: str) -> dict[str, Any]:
    """Register `email` (in its own org) and add it to `owner`'s org with `role`."""
    user = await register(api, email, org=f"{email} personal")
    response = await api.post(
        f"/organizations/{owner['org_id']}/members",
        json={"email": email, "role": role},
        headers=owner["headers"],
    )
    assert response.status_code == 201, response.text
    return user


async def _api_key(api: AsyncClient, owner: dict[str, Any], project_id: str) -> dict[str, Any]:
    response = await api.post(
        f"/projects/{project_id}/api-keys", json={"name": "ci"}, headers=owner["headers"]
    )
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


async def test_owner_manages_projects_and_members(api: AsyncClient) -> None:
    owner = await register(api, "owner@acme.com")
    project_id = await _project(api, owner)
    await _join(api, owner, "dev@acme.com", "member")

    projects = await api.get(f"/organizations/{owner['org_id']}/projects", headers=owner["headers"])
    members = await api.get(f"/organizations/{owner['org_id']}/members", headers=owner["headers"])

    assert [p["id"] for p in projects.json()] == [project_id]
    assert {(m["email"], m["role"]) for m in members.json()} == {
        ("owner@acme.com", "owner"),
        ("dev@acme.com", "member"),
    }


async def test_duplicate_project_and_member_conflict(api: AsyncClient) -> None:
    owner = await register(api, "owner@acme.com")
    await _project(api, owner)
    await _join(api, owner, "dev@acme.com", "member")

    project = await api.post(
        f"/organizations/{owner['org_id']}/projects",
        json={"name": "rag-bot"},
        headers=owner["headers"],
    )
    member = await api.post(
        f"/organizations/{owner['org_id']}/members",
        json={"email": "dev@acme.com"},
        headers=owner["headers"],
    )

    assert project.status_code == member.status_code == 409


async def test_viewer_can_read_but_not_write(api: AsyncClient) -> None:
    owner = await register(api, "owner@acme.com")
    project_id = await _project(api, owner)
    viewer = await _join(api, owner, "viewer@acme.com", "viewer")

    read = await api.get(f"/projects/{project_id}", headers=viewer["headers"])
    write = await api.post(
        f"/organizations/{owner['org_id']}/projects",
        json={"name": "new"},
        headers=viewer["headers"],
    )

    assert read.status_code == 200
    assert write.status_code == 403


async def test_member_cannot_do_owner_actions(api: AsyncClient) -> None:
    owner = await register(api, "owner@acme.com")
    project_id = await _project(api, owner)
    member = await _join(api, owner, "dev@acme.com", "member")

    create_project = await api.post(
        f"/organizations/{owner['org_id']}/projects",
        json={"name": "member-made"},
        headers=member["headers"],
    )
    add_member = await api.post(
        f"/organizations/{owner['org_id']}/members",
        json={"email": "owner@acme.com", "role": "viewer"},
        headers=member["headers"],
    )
    create_key = await api.post(
        f"/projects/{project_id}/api-keys", json={"name": "ci"}, headers=member["headers"]
    )

    assert create_project.status_code == 201
    assert add_member.status_code == 403
    assert create_key.status_code == 403


async def test_cross_tenant_access_is_invisible(api: AsyncClient) -> None:
    acme = await register(api, "owner@acme.com", org="Acme")
    globex = await register(api, "owner@globex.com", org="Globex")
    acme_project = await _project(api, acme)
    acme_org = acme["org_id"]
    intruder = globex["headers"]

    responses = [
        await api.get(f"/organizations/{acme_org}/projects", headers=intruder),
        await api.get(f"/organizations/{acme_org}/members", headers=intruder),
        await api.post(f"/organizations/{acme_org}/projects", json={"name": "x"}, headers=intruder),
        await api.get(f"/projects/{acme_project}", headers=intruder),
        await api.get(f"/projects/{acme_project}/api-keys", headers=intruder),
        await api.post(f"/projects/{acme_project}/api-keys", json={"name": "x"}, headers=intruder),
    ]

    # 404, not 403: other tenants' ids must not be confirmable.
    assert [r.status_code for r in responses] == [404] * len(responses)
    own = await api.get(f"/organizations/{globex['org_id']}/projects", headers=intruder)
    assert own.json() == []


async def test_api_key_authenticates_ci_endpoint_for_its_project_only(
    api: AsyncClient, db_app: FastAPI
) -> None:
    acme = await register(api, "owner@acme.com", org="Acme")
    globex = await register(api, "owner@globex.com", org="Globex")
    acme_project = await _project(api, acme, "acme-bot")
    globex_project = await _project(api, globex, "globex-bot")
    acme_key = await _api_key(api, acme, acme_project)

    whoami = await api.get("/ci/whoami", headers={"X-API-Key": acme_key["key"]})

    assert whoami.status_code == 200
    assert whoami.json()["project_id"] == acme_project != globex_project
    assert whoami.json()["organization_id"] == str(acme["org_id"])
    async with db_app.state.sessionmaker() as session:
        stored = await session.scalar(select(ApiKey))
    assert stored is not None
    assert stored.key_hash != acme_key["key"]
    assert acme_key["key"].startswith(stored.key_prefix)


async def test_api_key_listing_hides_secret_and_revocation_works(api: AsyncClient) -> None:
    owner = await register(api, "owner@acme.com")
    project_id = await _project(api, owner)
    key = await _api_key(api, owner, project_id)

    listing = await api.get(f"/projects/{project_id}/api-keys", headers=owner["headers"])
    revoke = await api.delete(
        f"/projects/{project_id}/api-keys/{key['id']}", headers=owner["headers"]
    )
    after = await api.get("/ci/whoami", headers={"X-API-Key": key["key"]})

    assert "key" not in listing.json()[0]
    assert revoke.status_code == 204
    assert after.status_code == 401


async def test_ci_endpoint_rejects_missing_or_bad_keys(api: AsyncClient) -> None:
    owner = await register(api, "owner@acme.com")

    missing = await api.get("/ci/whoami")
    bad = await api.get("/ci/whoami", headers={"X-API-Key": "assay_not-a-real-key"})
    jwt_instead = await api.get("/ci/whoami", headers={"X-API-Key": owner["access_token"]})

    assert missing.status_code == bad.status_code == jwt_instead.status_code == 401
