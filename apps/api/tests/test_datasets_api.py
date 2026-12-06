"""Dataset API: CRUD, immutable versions, CSV import, holdout exclusion, roles and tenancy."""

import uuid
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.models import DatasetCase, DatasetVersion, Split
from app.models.dataset import ImmutableRecordError
from tests.conftest import register
from tests.test_tenancy_api import _join, _project


def _cases(n: int, category: str = "general") -> list[dict[str, str]]:
    return [
        {"question": f"Question {i}?", "expected_answer": f"Answer {i}", "category": category}
        for i in range(n)
    ]


async def _dataset(
    api: AsyncClient, user: dict[str, Any], project_id: str, **body: Any
) -> dict[str, Any]:
    response = await api.post(
        f"/projects/{project_id}/datasets",
        json={"name": "qa", **body},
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
    dataset = await _dataset(api, owner, pid, cases=_cases(3))
    assert dataset["latest_version"] == 1
    base = f"/projects/{pid}/datasets/{dataset['id']}"

    renamed = await api.patch(base, json={"name": "qa-v2"}, headers=headers)
    assert renamed.json()["name"] == "qa-v2"
    assert renamed.json()["latest_version"] == 1  # metadata edits don't version content

    listed = await api.get(f"/projects/{pid}/datasets", headers=headers)
    assert [d["name"] for d in listed.json()] == ["qa-v2"]

    assert (await api.delete(base, headers=headers)).status_code == 204
    assert (await api.get(base, headers=headers)).status_code == 404
    assert (await api.get(f"/projects/{pid}/datasets", headers=headers)).json() == []


async def test_duplicate_name_and_duplicate_keys_rejected(
    api: AsyncClient, owner: dict[str, Any]
) -> None:
    pid = owner["project_id"]
    await _dataset(api, owner, pid)
    duplicate = await api.post(
        f"/projects/{pid}/datasets", json={"name": "qa"}, headers=owner["headers"]
    )
    assert duplicate.status_code == 409
    same_question = await api.post(
        f"/projects/{pid}/datasets",
        json={"name": "other", "cases": _cases(1) + _cases(1)},
        headers=owner["headers"],
    )
    assert same_question.status_code == 422


async def test_every_change_creates_new_immutable_version(
    api: AsyncClient, owner: dict[str, Any]
) -> None:
    pid, headers = owner["project_id"], owner["headers"]
    dataset = await _dataset(api, owner, pid, cases=_cases(2))
    base = f"/projects/{pid}/datasets/{dataset['id']}"

    v2 = await api.post(
        f"{base}/versions", json={"cases": _cases(1), "note": "trim"}, headers=headers
    )
    assert v2.status_code == 201
    assert (v2.json()["version"], v2.json()["case_count"]) == (2, 1)

    # Merge: same-key case is replaced, unknown key is appended, the rest is carried over.
    merge = {
        "mode": "merge",
        "cases": [
            {**_cases(1)[0], "expected_answer": "New"},
            {"question": "Brand new?", "expected_answer": "Yes", "category": "x"},
        ],
    }
    v3 = await api.post(f"{base}/versions", json=merge, headers=headers)
    assert (v3.json()["version"], v3.json()["case_count"]) == (3, 2)

    v1_cases = (await api.get(f"{base}/versions/1/cases", headers=headers)).json()
    v3_cases = (await api.get(f"{base}/versions/3/cases", headers=headers)).json()
    assert [c["expected_answer"] for c in v1_cases] == ["Answer 0", "Answer 1"]
    assert [c["expected_answer"] for c in v3_cases] == ["New", "Yes"]
    assert v1_cases[0]["key"] == v3_cases[0]["key"]  # same case identity across versions

    versions = (await api.get(f"{base}/versions", headers=headers)).json()
    assert [v["version"] for v in versions] == [1, 2, 3]
    detail = (await api.get(f"{base}/versions/3", headers=headers)).json()
    assert detail["categories"] == {"general": 1, "x": 1}
    assert (await api.get(f"{base}/versions/9", headers=headers)).status_code == 404


async def test_orm_refuses_to_modify_or_delete_versions(
    api: AsyncClient, db_app: FastAPI, owner: dict[str, Any]
) -> None:
    await _dataset(api, owner, owner["project_id"], cases=_cases(1))
    async with db_app.state.sessionmaker() as session:
        case = await session.scalar(select(DatasetCase))
        assert case is not None
        case.expected_answer = "tampered"
        with pytest.raises(ImmutableRecordError):
            await session.commit()
    async with db_app.state.sessionmaker() as session:
        version = await session.scalar(select(DatasetVersion))
        await session.delete(version)
        with pytest.raises(ImmutableRecordError):
            await session.commit()


async def test_csv_import_creates_version_or_reports_row_errors(
    api: AsyncClient, owner: dict[str, Any]
) -> None:
    pid, headers = owner["project_id"], owner["headers"]
    dataset = await _dataset(api, owner, pid)
    url = f"/projects/{pid}/datasets/{dataset['id']}/import"
    csv_headers = {**headers, "Content-Type": "text/csv"}

    bad = await api.post(
        url, content="question,expected_answer,category\nq,,c\n", headers=csv_headers
    )
    assert bad.status_code == 422
    assert bad.json()["detail"]["errors"] == [
        {"row": 2, "field": "expected_answer", "message": "String should have at least 1 character"}
    ]
    assert (await api.get(f"/projects/{pid}/datasets/{dataset['id']}", headers=headers)).json()[
        "latest_version"
    ] == 1  # nothing imported

    good = "question,expected_answer,category\nq1,a1,c1\nq2,a2,c2\n"
    created = await api.post(url, content=good, headers=csv_headers, params={"note": "seed"})
    assert created.status_code == 201
    assert (created.json()["version"], created.json()["case_count"]) == (2, 2)
    assert created.json()["note"] == "seed"

    merged = await api.post(
        url,
        content="question,expected_answer,category\nq3,a3,c3\n",
        headers=csv_headers,
        params={"mode": "merge"},
    )
    assert merged.json()["case_count"] == 3


async def test_tuning_never_sees_holdout_cases(api: AsyncClient, owner: dict[str, Any]) -> None:
    pid, headers = owner["project_id"], owner["headers"]
    dataset = await _dataset(api, owner, pid, holdout_fraction=0.5, cases=_cases(40))
    base = f"/projects/{pid}/datasets/{dataset['id']}/versions/1"
    version = (await api.get(base, headers=headers)).json()

    everything = (await api.get(f"{base}/cases", headers=headers)).json()
    tuning = (await api.get(f"{base}/cases", params={"use": "tuning"}, headers=headers)).json()

    holdout = [c for c in everything if c["split"] == "holdout"]
    assert len(holdout) == version["holdout_count"] > 0
    assert all(c["split"] == "dev" for c in tuning)
    assert len(tuning) == len(everything) - len(holdout)

    # The split is stored per version and stays stable when content changes.
    v2 = await api.post(
        f"/projects/{pid}/datasets/{dataset['id']}/versions",
        json={"cases": _cases(41)},
        headers=headers,
    )
    assert v2.status_code == 201
    v2_cases = (
        await api.get(f"/projects/{pid}/datasets/{dataset['id']}/versions/2/cases", headers=headers)
    ).json()
    splits_v1 = {c["key"]: c["split"] for c in everything}
    assert all(splits_v1[c["key"]] == c["split"] for c in v2_cases if c["key"] in splits_v1)


async def test_roles_and_tenant_isolation(api: AsyncClient, owner: dict[str, Any]) -> None:
    pid = owner["project_id"]
    dataset = await _dataset(api, owner, pid)
    base = f"/projects/{pid}/datasets/{dataset['id']}"
    viewer = await _join(api, owner, "viewer@acme.com", "viewer")
    member = await _join(api, owner, "member@acme.com", "member")
    outsider = await register(api, "eve@evil.com", org="Evil")

    assert (await api.get(base, headers=viewer["headers"])).status_code == 200
    denied = await api.post(f"{base}/versions", json={"cases": []}, headers=viewer["headers"])
    assert denied.status_code == 403
    allowed = await api.post(f"{base}/versions", json={"cases": []}, headers=member["headers"])
    assert allowed.status_code == 201
    assert (await api.delete(base, headers=member["headers"])).status_code == 403

    assert (await api.get(base, headers=outsider["headers"])).status_code == 404
    other_project = await _project(api, outsider, "evil-bot")
    cross = await api.get(
        f"/projects/{other_project}/datasets/{dataset['id']}", headers=outsider["headers"]
    )
    assert cross.status_code == 404


async def test_foreign_keys_enforced_and_parents_inserted_first(
    api: AsyncClient, db_app: FastAPI, owner: dict[str, Any]
) -> None:
    """Regression (T03): on Postgres, cases were flushed before their version row (FK violation
    reported as a misleading 409). Tests now run SQLite with foreign keys on, like Postgres."""
    async with db_app.state.sessionmaker() as session:
        assert await session.scalar(text("PRAGMA foreign_keys")) == 1
        session.add(
            DatasetCase(
                version_id=uuid.uuid4(),  # no such version
                key="orphan",
                position=0,
                question="Q?",
                expected_answer="A",
                category="general",
                split=Split.DEV,
            )
        )
        with pytest.raises(IntegrityError):
            await session.flush()

    pid, headers = owner["project_id"], owner["headers"]
    dataset = await _dataset(api, owner, pid, cases=_cases(5))
    added = await api.post(
        f"/projects/{pid}/datasets/{dataset['id']}/versions",
        json={
            "cases": [{"question": "New?", "expected_answer": "Yes", "category": "math"}],
            "mode": "merge",
        },
        headers=headers,
    )
    assert added.status_code == 201, added.text
    assert added.json()["case_count"] == 6
    prompt = await api.post(
        f"/projects/{pid}/prompts", json={"name": "qa", "template": "Q: {{ q }}"}, headers=headers
    )
    assert prompt.status_code == 201, prompt.text
