"""CI endpoints (API-key auth): start a tagged run, poll it, find the main baseline, compare."""

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import update

from app.models import Run
from app.providers.fake import FakeProvider
from tests.conftest import register
from tests.test_runs import RecordingQueue, _run_all_from, owner, queue  # noqa: F401
from tests.test_tenancy_api import _api_key, _project


async def _key_headers(api: AsyncClient, user: dict[str, Any]) -> dict[str, str]:
    key = await _api_key(api, user, user["project_id"])
    return {"X-API-Key": key["key"]}


async def _ci_run(
    api: AsyncClient,
    db_app: FastAPI,
    queue: RecordingQueue,  # noqa: F811
    user: dict[str, Any],
    headers: dict[str, str],
    *,
    complete: bool = True,
    **body: Any,
) -> dict[str, Any]:
    start = len(queue.jobs)
    created = await api.post(
        "/ci/runs",
        json={"dataset_id": user["dataset_id"], "prompt_id": user["prompt_id"], **body},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    if complete:
        await _run_all_from(db_app, queue, FakeProvider(), start=start)
    run: dict[str, Any] = created.json()
    return run


async def test_ci_run_lifecycle_baseline_and_comparison(
    api: AsyncClient,
    db_app: FastAPI,
    queue: RecordingQueue,  # noqa: F811
    owner: dict[str, Any],  # noqa: F811
) -> None:
    headers = await _key_headers(api, owner)
    old_main = await _ci_run(api, db_app, queue, owner, headers, git_ref="main")
    new_main = await _ci_run(api, db_app, queue, owner, headers, git_ref="main")
    await _ci_run(api, db_app, queue, owner, headers, git_ref="main", complete=False)  # pending
    await _ci_run(api, db_app, queue, owner, headers, git_ref="other")
    # SQLite timestamps have 1 s resolution: make the ordering explicit.
    async with db_app.state.sessionmaker() as session:
        await session.execute(
            update(Run)
            .where(Run.id == uuid.UUID(old_main["id"]))
            .values(created_at=datetime(2000, 1, 1, tzinfo=UTC))
        )
        await session.commit()

    candidate = await _ci_run(api, db_app, queue, owner, headers, git_ref="feat/x")
    assert candidate["git_ref"] == "feat/x"
    detail = (await api.get(f"/ci/runs/{candidate['id']}", headers=headers)).json()
    assert (detail["status"], detail["done_cases"]) == ("completed", 3)

    baseline = await api.get(f"/ci/runs/{candidate['id']}/baseline?ref=main", headers=headers)
    assert baseline.status_code == 200, baseline.text
    assert baseline.json()["id"] == new_main["id"]  # newest completed run of main
    assert (
        await api.get(f"/ci/runs/{candidate['id']}/baseline?ref=release", headers=headers)
    ).status_code == 404

    url = f"/ci/runs/{candidate['id']}/compare/{new_main['id']}"
    comparison = (await api.get(url, headers=headers)).json()
    assert comparison["baseline_run_id"] == new_main["id"]
    assert {m["name"] for m in comparison["metrics"]} >= {"latency_ms", "cost_usd"}


async def test_ci_endpoints_require_a_key_of_the_same_project(
    api: AsyncClient,
    db_app: FastAPI,
    queue: RecordingQueue,  # noqa: F811
    owner: dict[str, Any],  # noqa: F811
) -> None:
    headers = await _key_headers(api, owner)
    run = await _ci_run(api, db_app, queue, owner, headers, complete=False)
    assert run["git_ref"] is None

    missing = await api.post("/ci/runs", json={}, headers={"X-API-Key": "assay_nope"})
    assert missing.status_code == 401
    # A user JWT is not an API key.
    assert (await api.get(f"/ci/runs/{run['id']}", headers=owner["headers"])).status_code == 401

    other = await register(api, "owner@globex.com", org="Globex")
    other["project_id"] = await _project(api, other)
    other_headers = await _key_headers(api, other)
    assert (await api.get(f"/ci/runs/{run['id']}", headers=other_headers)).status_code == 404
    foreign = await api.post(
        "/ci/runs",
        json={"dataset_id": owner["dataset_id"], "prompt_id": owner["prompt_id"]},
        headers=other_headers,
    )
    assert foreign.status_code == 404
