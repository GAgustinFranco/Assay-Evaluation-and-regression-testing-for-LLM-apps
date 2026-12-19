"""Online eval: deterministic sampling of stored RAG traces into dataset versions."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.models import RagQuery
from app.services.online_eval import rank_traces
from tests.conftest import register
from tests.test_tenancy_api import _project

T0 = datetime(2026, 12, 1, tzinfo=UTC)


@pytest.fixture
async def owner(api: AsyncClient) -> dict[str, Any]:
    user = await register(api, "owner@acme.com")
    user["project_id"] = await _project(api, user)
    return user


@pytest.fixture
async def setup(api: AsyncClient, owner: dict[str, Any]) -> dict[str, Any]:
    """A collection (traces are inserted directly) and an existing dataset with one case."""
    pid, headers = owner["project_id"], owner["headers"]
    collection = await api.post(
        f"/projects/{pid}/rag/collections", json={"name": "kb"}, headers=headers
    )
    assert collection.status_code == 201, collection.text
    dataset = await api.post(
        f"/projects/{pid}/datasets",
        json={
            "name": "prod",
            "cases": [{"question": "Curated?", "expected_answer": "Gold", "category": "kb"}],
        },
        headers=headers,
    )
    assert dataset.status_code == 201, dataset.text
    return {
        "collection_id": uuid.UUID(collection.json()["id"]),
        "url": f"/projects/{pid}/datasets/{dataset.json()['id']}/sample-traces",
        "dataset_url": f"/projects/{pid}/datasets/{dataset.json()['id']}",
        "headers": headers,
    }


async def _add_traces(db_app: FastAPI, collection_id: uuid.UUID, *traces: dict[str, Any]) -> None:
    async with db_app.state.sessionmaker() as session:
        for index, fields in enumerate(traces):
            defaults: dict[str, Any] = {
                "question": f"Question {index}?",
                "search_query": "q",
                "answer": f"Answer {index} [S1]",
                "citations": [],
                "grounded": True,
                "attempts": 1,
                "llm_provider": "fake",
                "llm_model": "fake",
                "judge_provider": "fake",
                "judge_model": "fake",
                "latency_ms": 1.0,
                "input_tokens": 1,
                "output_tokens": 1,
                "cost_usd": 0.0,
                "created_at": T0 + timedelta(hours=index),
            }
            session.add(RagQuery(collection_id=collection_id, **(defaults | fields)))
        await session.commit()


def test_ranking_is_reproducible_and_stable_when_traces_arrive() -> None:
    ids = [uuid.uuid4() for _ in range(50)]
    assert rank_traces(ids, seed=7) == rank_traces(list(reversed(ids)), seed=7)
    assert rank_traces(ids, seed=7) != rank_traces(ids, seed=8)
    # A new trace never reorders the old ones: it only slots in among them.
    newcomer = uuid.uuid4()
    with_new = rank_traces([*ids, newcomer], seed=7)
    assert [i for i in with_new if i != newcomer] == rank_traces(ids, seed=7)


async def test_sampling_adds_a_merged_version_with_production_answers(
    api: AsyncClient, db_app: FastAPI, setup: dict[str, Any]
) -> None:
    await _add_traces(db_app, setup["collection_id"], *({} for _ in range(10)))
    body = {"collection_id": str(setup["collection_id"]), "size": 4, "seed": 3}
    response = await api.post(setup["url"], json=body, headers=setup["headers"])
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["eligible"] == 10
    assert len(result["sampled_trace_ids"]) == len(result["cases"]) == 4
    assert result["version"]["version"] == 2
    assert result["version"]["case_count"] == 5  # the curated case is kept
    assert "seed 3" in result["version"]["note"]

    cases = await api.get(f"{setup['dataset_url']}/versions/2/cases", headers=setup["headers"])
    by_question = {case["question"]: case for case in cases.json()}
    assert by_question["Curated?"]["expected_answer"] == "Gold"
    sampled = [case for case in cases.json() if case["category"] == "production"]
    assert len(sampled) == 4
    assert all(case["expected_answer"].startswith("Answer") for case in sampled)


async def test_same_seed_same_sample_and_dry_run_writes_nothing(
    api: AsyncClient, db_app: FastAPI, setup: dict[str, Any]
) -> None:
    await _add_traces(db_app, setup["collection_id"], *({} for _ in range(10)))
    body = {"collection_id": str(setup["collection_id"]), "size": 3, "seed": 1, "dry_run": True}
    first = (await api.post(setup["url"], json=body, headers=setup["headers"])).json()
    again = (await api.post(setup["url"], json=body, headers=setup["headers"])).json()
    other = (await api.post(setup["url"], json=body | {"seed": 2}, headers=setup["headers"])).json()
    assert first["version"] is None
    assert first["sampled_trace_ids"] == again["sampled_trace_ids"]
    assert first["sampled_trace_ids"] != other["sampled_trace_ids"]
    dataset = (await api.get(setup["dataset_url"], headers=setup["headers"])).json()
    assert dataset["latest_version"] == 1


async def test_existing_duplicate_and_blank_questions_are_skipped(
    api: AsyncClient, db_app: FastAPI, setup: dict[str, Any]
) -> None:
    await _add_traces(
        db_app,
        setup["collection_id"],
        {"question": "curated?", "answer": "Production answer"},  # same key as "Curated?"
        {"question": "Repeated  question?"},
        {"question": "repeated question?"},
        {"question": "Blank answer?", "answer": "   "},
        {"question": "Fresh?"},
    )
    body = {"collection_id": str(setup["collection_id"]), "size": 10}
    result = (await api.post(setup["url"], json=body, headers=setup["headers"])).json()
    assert result["skipped_existing"] == 1
    assert result["skipped_duplicates"] == 1
    assert result["skipped_blank"] == 1
    assert len(result["cases"]) == 2
    cases = await api.get(f"{setup['dataset_url']}/versions/2/cases", headers=setup["headers"])
    curated = [case for case in cases.json() if case["question"] == "Curated?"]
    assert curated[0]["expected_answer"] == "Gold"  # never overwritten

    # Sampling again finds nothing new: no empty version is created.
    repeat = (await api.post(setup["url"], json=body, headers=setup["headers"])).json()
    assert repeat["cases"] == [] and repeat["version"] is None


async def test_a_curated_case_with_an_explicit_key_still_blocks_its_question(
    api: AsyncClient, db_app: FastAPI, owner: dict[str, Any], setup: dict[str, Any]
) -> None:
    pid, headers = owner["project_id"], owner["headers"]
    keyed = await api.post(
        f"/projects/{pid}/datasets",
        json={
            "name": "keyed",
            "cases": [
                {
                    "key": "kb-001",
                    "question": "Return window?",
                    "expected_answer": "30 days",
                    "category": "kb",
                }
            ],
        },
        headers=headers,
    )
    assert keyed.status_code == 201, keyed.text
    await _add_traces(db_app, setup["collection_id"], {"question": "return  WINDOW?"})
    url = f"/projects/{pid}/datasets/{keyed.json()['id']}/sample-traces"
    body = {"collection_id": str(setup["collection_id"]), "dry_run": True}
    result = (await api.post(url, json=body, headers=headers)).json()
    assert result["skipped_existing"] == 1 and result["cases"] == []


async def test_filters_by_window_groundedness_and_route(
    api: AsyncClient, db_app: FastAPI, setup: dict[str, Any]
) -> None:
    await _add_traces(
        db_app,
        setup["collection_id"],
        {"grounded": True, "route": "kb"},  # T0
        {"grounded": False, "route": "kb"},  # T0 + 1h
        {"grounded": False, "route": "direct"},  # T0 + 2h
        {"grounded": False, "route": "kb"},  # T0 + 3h
    )
    base = {"collection_id": str(setup["collection_id"]), "dry_run": True}

    async def eligible(**filters: Any) -> int:
        response = await api.post(setup["url"], json=base | filters, headers=setup["headers"])
        assert response.status_code == 200, response.text
        count: int = response.json()["eligible"]
        return count

    assert await eligible() == 4
    assert await eligible(grounded=False) == 3
    assert await eligible(grounded=False, route="kb") == 2
    window = {
        "since": (T0 + timedelta(hours=1)).isoformat(),
        "until": (T0 + timedelta(hours=3)).isoformat(),
    }
    assert await eligible(**window) == 2


async def test_validation_and_tenancy(api: AsyncClient, setup: dict[str, Any]) -> None:
    bad_window = {
        "collection_id": str(setup["collection_id"]),
        "since": T0.isoformat(),
        "until": T0.isoformat(),
    }
    response = await api.post(setup["url"], json=bad_window, headers=setup["headers"])
    assert response.status_code == 422
    unknown = {"collection_id": str(uuid.uuid4())}
    response = await api.post(setup["url"], json=unknown, headers=setup["headers"])
    assert response.status_code == 404

    stranger = await register(api, "stranger@evil.com", org="Evil")
    body = {"collection_id": str(setup["collection_id"])}
    response = await api.post(setup["url"], json=body, headers=stranger["headers"])
    assert response.status_code in (403, 404)
