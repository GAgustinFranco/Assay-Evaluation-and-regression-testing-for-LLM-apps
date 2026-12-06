"""Prompt API: CRUD, immutable versions, rendering, diff, roles and tenancy."""

from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

from app.models import PromptVersion
from app.models.dataset import ImmutableRecordError
from tests.conftest import register
from tests.test_tenancy_api import _join, _project

TEMPLATE = "Answer using the context.\nContext: {{ context }}\nQuestion: {{ question }}"


async def _prompt(api: AsyncClient, user: dict[str, Any], **body: Any) -> dict[str, Any]:
    response = await api.post(
        f"/projects/{user['project_id']}/prompts",
        json={"name": "qa", "template": TEMPLATE, **body},
        headers=user["headers"],
    )
    assert response.status_code == 201, response.text
    result: dict[str, Any] = response.json()
    return result


@pytest.fixture
async def owner(api: AsyncClient) -> dict[str, Any]:
    user = await register(api, "owner@acme.com")
    user["project_id"] = await _project(api, user)
    return user


async def test_create_list_update_and_archive(api: AsyncClient, owner: dict[str, Any]) -> None:
    pid, headers = owner["project_id"], owner["headers"]
    prompt = await _prompt(api, owner)
    assert prompt["latest_version"] == 1
    base = f"/projects/{pid}/prompts/{prompt['id']}"

    renamed = await api.patch(base, json={"name": "qa-v2"}, headers=headers)
    assert renamed.json()["name"] == "qa-v2"
    assert renamed.json()["latest_version"] == 1  # metadata edits don't version the template

    duplicate = await api.post(
        f"/projects/{pid}/prompts", json={"name": "qa-v2", "template": "x"}, headers=headers
    )
    assert duplicate.status_code == 409

    listed = await api.get(f"/projects/{pid}/prompts", headers=headers)
    assert [p["name"] for p in listed.json()] == ["qa-v2"]

    assert (await api.delete(base, headers=headers)).status_code == 204
    assert (await api.get(base, headers=headers)).status_code == 404


async def test_versions_are_append_only_with_extracted_variables(
    api: AsyncClient, owner: dict[str, Any]
) -> None:
    prompt = await _prompt(api, owner)
    base = f"/projects/{owner['project_id']}/prompts/{prompt['id']}"
    added = await api.post(
        f"{base}/versions",
        json={"template": "Q: {{ question }}", "note": "drop context"},
        headers=owner["headers"],
    )
    assert added.status_code == 201, added.text
    assert added.json()["version"] == 2
    assert added.json()["variables"] == ["question"]

    v1 = await api.get(f"{base}/versions/1", headers=owner["headers"])
    assert v1.json()["template"] == TEMPLATE  # old version untouched
    assert v1.json()["variables"] == ["context", "question"]
    versions = await api.get(f"{base}/versions", headers=owner["headers"])
    assert [v["version"] for v in versions.json()] == [1, 2]
    assert (await api.get(base, headers=owner["headers"])).json()["latest_version"] == 2
    missing = await api.get(f"{base}/versions/9", headers=owner["headers"])
    assert missing.status_code == 404


async def test_malformed_template_is_rejected(api: AsyncClient, owner: dict[str, Any]) -> None:
    response = await api.post(
        f"/projects/{owner['project_id']}/prompts",
        json={"name": "bad", "template": "Hi {{ first name }}"},
        headers=owner["headers"],
    )
    assert response.status_code == 422
    assert "invalid placeholder" in response.json()["detail"]
    listed = await api.get(f"/projects/{owner['project_id']}/prompts", headers=owner["headers"])
    assert listed.json() == []  # nothing half-created


async def test_render_validates_variables(api: AsyncClient, owner: dict[str, Any]) -> None:
    prompt = await _prompt(api, owner)
    url = f"/projects/{owner['project_id']}/prompts/{prompt['id']}/versions/1/render"
    ok = await api.post(
        url,
        json={"variables": {"context": "Paris is in France.", "question": "Where?"}},
        headers=owner["headers"],
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["text"].endswith("Context: Paris is in France.\nQuestion: Where?")

    bad = await api.post(
        url, json={"variables": {"question": "Where?", "extra": "x"}}, headers=owner["headers"]
    )
    assert bad.status_code == 422
    assert bad.json()["detail"]["missing"] == ["context"]
    assert bad.json()["detail"]["unexpected"] == ["extra"]


async def test_diff_between_versions(api: AsyncClient, owner: dict[str, Any]) -> None:
    prompt = await _prompt(api, owner)
    base = f"/projects/{owner['project_id']}/prompts/{prompt['id']}"
    new_template = TEMPLATE.replace("Question", "Q") + "\nTone: {{ tone }}"
    await api.post(f"{base}/versions", json={"template": new_template}, headers=owner["headers"])

    response = await api.get(f"{base}/diff", params={"from": 1, "to": 2}, headers=owner["headers"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["diff"].startswith("--- v1\n+++ v2\n@@")
    assert "-Question: {{ question }}\n" in body["diff"]
    assert "+Tone: {{ tone }}\n" in body["diff"]
    assert body["added_variables"] == ["tone"]
    assert body["removed_variables"] == []

    unknown = await api.get(f"{base}/diff", params={"from": 1, "to": 5}, headers=owner["headers"])
    assert unknown.status_code == 404


async def test_orm_refuses_to_modify_or_delete_versions(
    api: AsyncClient, db_app: FastAPI, owner: dict[str, Any]
) -> None:
    await _prompt(api, owner)
    async with db_app.state.sessionmaker() as session:
        version = await session.scalar(select(PromptVersion))
        assert version is not None
        version.template = "tampered"
        with pytest.raises(ImmutableRecordError):
            await session.commit()
    async with db_app.state.sessionmaker() as session:
        version = await session.scalar(select(PromptVersion))
        await session.delete(version)
        with pytest.raises(ImmutableRecordError):
            await session.commit()


async def test_roles_and_tenancy(api: AsyncClient, owner: dict[str, Any]) -> None:
    prompt = await _prompt(api, owner)
    base = f"/projects/{owner['project_id']}/prompts/{prompt['id']}"
    viewer = await _join(api, owner, "viewer@acme.com", "viewer")
    member = await _join(api, owner, "member@acme.com", "member")
    outsider = await register(api, "eve@evil.com", org="Evil")

    assert (await api.get(base, headers=viewer["headers"])).status_code == 200
    render = await api.post(
        f"{base}/versions/1/render",
        json={"variables": {"context": "c", "question": "q"}},
        headers=viewer["headers"],
    )
    assert render.status_code == 200
    denied = await api.post(f"{base}/versions", json={"template": "x"}, headers=viewer["headers"])
    assert denied.status_code == 403
    allowed = await api.post(f"{base}/versions", json={"template": "x"}, headers=member["headers"])
    assert allowed.status_code == 201
    assert (await api.delete(base, headers=member["headers"])).status_code == 403
    assert (await api.get(base, headers=outsider["headers"])).status_code == 404
