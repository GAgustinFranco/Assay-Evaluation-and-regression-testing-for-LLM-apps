"""Rubric API (immutable versions) and runs judged with a rubric, using the fake provider."""

import json
import uuid
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.models import RubricVersion
from app.models.dataset import ImmutableRecordError
from app.providers.base import Provider, ProviderError
from app.providers.fake import FakeProvider
from app.services.judge import judge_prompt
from app.services.rubrics import DEFAULT_CRITERIA
from app.services.runs import execute_case
from tests.test_runs import FailingProvider, RecordingQueue, _start, owner, queue

__all__ = ["owner", "queue"]  # pytest fixtures imported from test_runs


async def _rubric(api: AsyncClient, user: dict[str, Any], **body: Any) -> Any:
    return await api.post(
        f"/projects/{user['project_id']}/rubrics",
        json={"name": "default", **body},
        headers=user["headers"],
    )


async def test_rubric_versions_are_numbered_and_immutable(
    api: AsyncClient, db_app: FastAPI, owner: dict[str, Any]
) -> None:
    created = await _rubric(api, owner)
    assert created.status_code == 201, created.text
    rubric = created.json()
    url = f"/projects/{owner['project_id']}/rubrics/{rubric['id']}"
    v1 = (await api.get(f"{url}/versions/1", headers=owner["headers"])).json()
    assert [c["name"] for c in v1["criteria"]] == [
        "correctness",
        "completeness",
        "no_hallucination",
    ]
    assert [lvl["label"] for lvl in v1["criteria"][0]["levels"]] == [
        "correct",
        "partial",
        "incorrect",
    ]

    criteria = [{"name": "correctness", "description": "Matches the reference.", "weight": 2}]
    v2 = await api.post(
        f"{url}/versions", json={"criteria": criteria, "note": "focus"}, headers=owner["headers"]
    )
    assert v2.status_code == 201 and v2.json()["version"] == 2
    listed = (await api.get(f"{url}/versions", headers=owner["headers"])).json()
    assert [v["version"] for v in listed] == [1, 2]
    assert (await api.get(url, headers=owner["headers"])).json()["latest_version"] == 2

    async with db_app.state.sessionmaker() as session:
        row = await session.get(RubricVersion, uuid.UUID(v1["id"]))
        assert row is not None
        row.note = "edited"
        with pytest.raises(ImmutableRecordError):
            await session.flush()


async def test_rubric_validation_and_conflicts(api: AsyncClient, owner: dict[str, Any]) -> None:
    assert (await _rubric(api, owner)).status_code == 201
    assert (await _rubric(api, owner)).status_code == 409
    duplicate = [{"name": "tone", "description": "x"}, {"name": "tone", "description": "y"}]
    assert (await _rubric(api, owner, name="dup", criteria=duplicate)).status_code == 422
    bad_level = [
        {
            "name": "tone",
            "description": "x",
            "levels": [{"label": "ok", "score": 1.5, "description": "too high"}],
        }
    ]
    assert (await _rubric(api, owner, name="bad", criteria=bad_level)).status_code == 422
    assert (await _rubric(api, owner, name="empty", criteria=[])).status_code == 422


def _verdict(level: str) -> str:
    return json.dumps(
        {
            "criteria": [
                {"justification": f"Judged {level}.", "criterion": c.name, "level": level}
                for c in DEFAULT_CRITERIA
            ]
        }
    )


async def test_judged_run_stores_score_justification_rubric_and_judge_model(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, owner: dict[str, Any]
) -> None:
    rubric = (await _rubric(api, owner)).json()
    same = await _start(api, owner, rubric_id=rubric["id"], judge_model="fake-model")
    assert same.status_code == 422 and "must differ" in same.json()["detail"]
    assert (await _start(api, owner, judge_model="x")).status_code == 422  # needs a rubric

    created = await _start(api, owner, rubric_id=rubric["id"])
    assert created.status_code == 201, created.text
    run = created.json()
    assert (run["judge_provider"], run["judge_model"]) == ("fake", "fake-judge")
    assert run["rubric_version_id"] is not None

    # The evaluated model is deterministic, so we can precompute the judge prompt per case:
    # case 0 is judged correct, case 1 partial, case 2 gets garbage twice (repair fails).
    llm = FakeProvider()
    responses: dict[str, str] = {}
    for i, level in enumerate(["correct", "partial"]):
        output = (await llm.generate(f"[general] Q: Question {i}?")).text
        prompt = judge_prompt(
            DEFAULT_CRITERIA, question=f"Question {i}?", reference=f"Answer {i}", response=output
        )
        responses[prompt] = _verdict(level)
    judge = FakeProvider(model="fake-judge", responses=responses)

    def get_provider(_name: str, model: str) -> Provider:
        return judge if model == "fake-judge" else llm

    for job in queue.jobs:
        await execute_case(db_app.state.sessionmaker, get_provider, *job)

    url = f"/projects/{owner['project_id']}/runs/{run['id']}"
    assert (await api.get(url, headers=owner["headers"])).json()["status"] == "completed"
    results = (await api.get(f"{url}/results", headers=owner["headers"])).json()
    by_input = {r["input"]: r for r in results}
    correct, partial, broken = (by_input[f"[general] Q: Question {i}?"] for i in range(3))

    assert (correct["judge_score"], correct["judge_attempts"]) == (1.0, 1)
    assert correct["judge_criteria"][0] == {
        "criterion": "correctness",
        "level": "correct",
        "score": 1.0,
        "justification": "Judged correct.",
    }
    assert (correct["judge_model"], correct["rubric_version_id"]) == (
        "fake-judge",
        run["rubric_version_id"],
    )
    assert partial["judge_score"] == 0.5
    assert broken["status"] == "completed"  # the generation is still a valid result
    assert broken["judge_score"] is None
    assert "after repair retry" in broken["judge_error"]


async def test_retryable_judge_error_is_reraised_until_final_attempt(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, owner: dict[str, Any]
) -> None:
    rubric = (await _rubric(api, owner)).json()
    run = (await _start(api, owner, rubric_id=rubric["id"])).json()
    llm = FakeProvider()
    limited = FailingProvider(ProviderError("fake", "429", status_code=429, retryable=True))

    def get_provider(_name: str, model: str) -> Provider:
        return limited if model == "fake-judge" else llm

    sessionmaker = db_app.state.sessionmaker
    with pytest.raises(ProviderError):
        await execute_case(sessionmaker, get_provider, *queue.jobs[0], final_attempt=False)
    await execute_case(sessionmaker, get_provider, *queue.jobs[0], final_attempt=True)
    results = await api.get(
        f"/projects/{owner['project_id']}/runs/{run['id']}/results", headers=owner["headers"]
    )
    (result,) = results.json()
    assert result["status"] == "completed" and "429" in result["judge_error"]
