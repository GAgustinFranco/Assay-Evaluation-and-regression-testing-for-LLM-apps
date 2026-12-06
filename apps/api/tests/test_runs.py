"""Runs: creation enqueues one job per case, state machine, cancellation, idempotency, retries."""

import uuid
from collections.abc import Sequence
from typing import Any

import pytest
from arq import Retry
from fastapi import FastAPI
from httpx import AsyncClient

from app.core.config import Settings
from app.providers.base import Embeddings, Generation, Provider, ProviderError
from app.providers.fake import FakeProvider
from app.services.runs import JobOutcome, execute_case, idempotency_key
from app.worker import WorkerSettings, run_case
from tests.conftest import register
from tests.test_tenancy_api import _join, _project


class RecordingQueue:
    """In-memory `JobQueue`: remembers jobs instead of sending them to Redis."""

    def __init__(self, fail: bool = False) -> None:
        self.jobs: list[tuple[uuid.UUID, uuid.UUID, int]] = []
        self.fail = fail

    async def enqueue_case(self, run_id: uuid.UUID, case_id: uuid.UUID, repetition: int) -> None:
        if self.fail:
            raise ConnectionError("redis down")
        self.jobs.append((run_id, case_id, repetition))

    async def aclose(self) -> None:
        return None


class FailingProvider:
    """Always raises the given error, counting calls."""

    name = "fake"
    model = "fake-model"

    def __init__(self, error: ProviderError) -> None:
        self.error = error
        self.calls = 0

    async def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> Generation:
        self.calls += 1
        raise self.error

    async def embed(self, texts: Sequence[str]) -> Embeddings:
        raise self.error

    async def aclose(self) -> None:
        return None


@pytest.fixture
def queue(db_app: FastAPI) -> RecordingQueue:
    recording = RecordingQueue()
    db_app.state.job_queue = recording
    return recording


@pytest.fixture
async def owner(api: AsyncClient) -> dict[str, Any]:
    user = await register(api, "owner@acme.com")
    pid = await _project(api, user)
    user["project_id"] = pid
    cases = [
        {"question": f"Question {i}?", "expected_answer": f"Answer {i}", "category": "general"}
        for i in range(3)
    ]
    dataset = await api.post(
        f"/projects/{pid}/datasets", json={"name": "qa", "cases": cases}, headers=user["headers"]
    )
    assert dataset.status_code == 201, dataset.text
    prompt = await api.post(
        f"/projects/{pid}/prompts",
        json={"name": "qa", "template": "[{{ category }}] Q: {{ question }}"},
        headers=user["headers"],
    )
    assert prompt.status_code == 201, prompt.text
    user["dataset_id"] = dataset.json()["id"]
    user["prompt_id"] = prompt.json()["id"]
    return user


async def _start(api: AsyncClient, user: dict[str, Any], **body: Any) -> Any:
    return await api.post(
        f"/projects/{user['project_id']}/runs",
        json={"dataset_id": user["dataset_id"], "prompt_id": user["prompt_id"], **body},
        headers=user["headers"],
    )


async def _run_all(db_app: FastAPI, queue: RecordingQueue, provider: Provider) -> list[JobOutcome]:
    return [
        await execute_case(db_app.state.sessionmaker, lambda _n, _m: provider, *job)
        for job in queue.jobs
    ]


async def test_run_enqueues_cases_and_completes_with_metrics(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, owner: dict[str, Any]
) -> None:
    created = await _start(api, owner, temperature=0.2)
    assert created.status_code == 201, created.text
    run = created.json()
    assert (run["status"], run["total_cases"], run["done_cases"]) == ("queued", 3, 0)
    assert (run["provider"], run["model"]) == ("fake", "fake-model")
    assert len(queue.jobs) == 3 and {job[0] for job in queue.jobs} == {uuid.UUID(run["id"])}

    outcomes = await _run_all(db_app, queue, FakeProvider())
    assert outcomes == [JobOutcome.STORED] * 3

    url = f"/projects/{owner['project_id']}/runs/{run['id']}"
    detail = (await api.get(url, headers=owner["headers"])).json()
    assert (detail["status"], detail["done_cases"], detail["failed_cases"]) == ("completed", 3, 0)
    assert detail["started_at"] and detail["finished_at"]

    results = (await api.get(f"{url}/results", headers=owner["headers"])).json()
    assert len(results) == 3
    first = results[0]
    assert first["status"] == "completed"
    assert first["input"].startswith("[general] Q: Question")
    assert first["output"].startswith("Fake answer")
    assert first["input_tokens"] > 0 and first["output_tokens"] > 0
    assert first["latency_ms"] > 0 and first["cost_usd"] == 0.0


async def test_reenqueued_jobs_do_not_duplicate_results(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, owner: dict[str, Any]
) -> None:
    run = (await _start(api, owner)).json()
    await _run_all(db_app, queue, FakeProvider())

    # The run is finished, so a replay is skipped; a replay while running is a duplicate.
    assert await _run_all(db_app, queue, FakeProvider()) == [JobOutcome.SKIPPED] * 3
    results = await api.get(
        f"/projects/{owner['project_id']}/runs/{run['id']}/results", headers=owner["headers"]
    )
    assert len(results.json()) == 3

    second = (await _start(api, owner)).json()
    first_job = queue.jobs[3]
    provider = FakeProvider()
    sessionmaker = db_app.state.sessionmaker
    assert await execute_case(sessionmaker, lambda _n, _m: provider, *first_job) == "stored"
    assert await execute_case(sessionmaker, lambda _n, _m: provider, *first_job) == "duplicate"
    detail = await api.get(
        f"/projects/{owner['project_id']}/runs/{second['id']}", headers=owner["headers"]
    )
    assert (detail.json()["status"], detail.json()["done_cases"]) == ("running", 1)


async def test_cancellation_stops_pending_work(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, owner: dict[str, Any]
) -> None:
    run = (await _start(api, owner)).json()
    url = f"/projects/{owner['project_id']}/runs/{run['id']}"
    provider = FakeProvider()
    await execute_case(db_app.state.sessionmaker, lambda _n, _m: provider, *queue.jobs[0])

    cancelled = await api.post(f"{url}/cancel", headers=owner["headers"])
    assert cancelled.status_code == 200
    assert (cancelled.json()["status"], cancelled.json()["done_cases"]) == ("cancelled", 1)

    rest = [
        await execute_case(db_app.state.sessionmaker, lambda _n, _m: provider, *job)
        for job in queue.jobs[1:]
    ]
    assert rest == [JobOutcome.SKIPPED] * 2
    assert len((await api.get(f"{url}/results", headers=owner["headers"])).json()) == 1
    assert (await api.post(f"{url}/cancel", headers=owner["headers"])).status_code == 409


async def test_provider_errors_fail_cases_and_retryable_ones_are_reraised(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, owner: dict[str, Any]
) -> None:
    run = (await _start(api, owner)).json()
    sessionmaker = db_app.state.sessionmaker
    limited = FailingProvider(ProviderError("fake", "429", status_code=429, retryable=True))

    with pytest.raises(ProviderError):  # not the final attempt: let the queue retry later
        await execute_case(
            sessionmaker, lambda _n, _m: limited, *queue.jobs[0], final_attempt=False
        )
    final = await execute_case(
        sessionmaker, lambda _n, _m: limited, *queue.jobs[0], attempt=3, final_attempt=True
    )
    assert final == JobOutcome.STORED

    broken = FailingProvider(ProviderError("fake", "bad request", status_code=400))
    for job in queue.jobs[1:]:
        await execute_case(sessionmaker, lambda _n, _m: broken, *job, final_attempt=False)

    url = f"/projects/{owner['project_id']}/runs/{run['id']}"
    detail = (await api.get(url, headers=owner["headers"])).json()
    assert (detail["status"], detail["failed_cases"], detail["error"]) == (
        "failed",
        3,
        "every case failed",
    )
    results = (await api.get(f"{url}/results", headers=owner["headers"])).json()
    assert {r["status"] for r in results} == {"failed"}
    assert max(r["attempts"] for r in results) == 3


async def test_worker_job_turns_transient_errors_into_arq_retry(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, owner: dict[str, Any]
) -> None:
    await _start(api, owner)
    run_id, case_id, repetition = queue.jobs[0]
    limited = FailingProvider(ProviderError("fake", "503", status_code=503, retryable=True))

    class Providers:
        def get(self, _name: str, _model: str) -> Provider:
            return limited

    ctx: dict[str, Any] = {
        "settings": Settings(_env_file=None, run_job_max_tries=2),
        "sessionmaker": db_app.state.sessionmaker,
        "providers": Providers(),
        "job_try": 1,
    }
    with pytest.raises(Retry):
        await run_case(ctx, str(run_id), str(case_id), repetition)
    ctx["job_try"] = 2  # last try: stored as a failed result instead of retrying forever
    assert await run_case(ctx, str(run_id), str(case_id), repetition) == "stored"
    assert limited.calls == 2


async def test_invalid_configs_and_queue_outage(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, owner: dict[str, Any]
) -> None:
    pid, headers = owner["project_id"], owner["headers"]
    leaky = await api.post(
        f"/projects/{pid}/prompts/{owner['prompt_id']}/versions",
        json={"template": "Q: {{ question }} A: {{ expected_answer }}"},
        headers=headers,
    )
    assert leaky.status_code == 201
    rejected = await _start(api, owner)  # latest prompt version leaks the expected answer
    assert rejected.status_code == 422
    assert "expected_answer" in rejected.json()["detail"]
    assert (await _start(api, owner, prompt_version=9)).status_code == 404

    db_app.state.job_queue = RecordingQueue(fail=True)
    outage = await _start(api, owner, prompt_version=1)
    assert outage.status_code == 503
    runs = (await api.get(f"/projects/{pid}/runs", headers=headers)).json()
    assert [(r["status"], r["error"]) for r in runs] == [
        ("failed", "could not enqueue jobs: ConnectionError")
    ]


async def test_roles_and_tenant_isolation(
    api: AsyncClient, queue: RecordingQueue, owner: dict[str, Any]
) -> None:
    viewer = await _join(api, owner, "viewer@acme.com", "viewer")
    as_viewer = {**owner, "headers": viewer["headers"]}
    assert (await _start(api, as_viewer)).status_code == 403
    run = (await _start(api, owner)).json()
    url = f"/projects/{owner['project_id']}/runs/{run['id']}"
    assert (await api.get(url, headers=viewer["headers"])).status_code == 200
    assert (await api.post(f"{url}/cancel", headers=viewer["headers"])).status_code == 403

    stranger = await register(api, "eve@evil.com", org="Evil")
    assert (await api.get(url, headers=stranger["headers"])).status_code == 404


def test_idempotency_key_and_worker_wiring() -> None:
    run_id, case_id = uuid.uuid4(), uuid.uuid4()
    assert idempotency_key(run_id, case_id, 0) == f"{run_id}:{case_id}:0"
    assert idempotency_key(run_id, case_id, 0) != idempotency_key(run_id, case_id, 1)
    # The API enqueues jobs by name; the worker must register a function with that name.
    from app.services.queue import RUN_CASE_JOB

    assert [f.__name__ for f in WorkerSettings.functions] == [RUN_CASE_JOB]


async def test_deterministic_checks_run_after_generation_and_are_stored(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, owner: dict[str, Any]
) -> None:
    pid, headers = owner["project_id"], owner["headers"]
    dataset_url = f"/projects/{pid}/datasets/{owner['dataset_id']}"
    defaults = [
        {"type": "contains", "value": "fake answer", "name": "is fake"},
        {"type": "regex", "pattern": r"Question 1\?"},
    ]
    patched = await api.patch(dataset_url, json={"checks": defaults}, headers=headers)
    assert patched.status_code == 200, patched.text
    assert [c["type"] for c in patched.json()["checks"]] == ["contains", "regex"]

    # No checks in the request: the run snapshots the dataset's defaults.
    run = (await _start(api, owner)).json()
    assert [c["type"] for c in run["checks"]] == ["contains", "regex"]
    await api.patch(dataset_url, json={"checks": []}, headers=headers)  # does not affect the run
    await _run_all(db_app, queue, FakeProvider())

    results = (await api.get(f"/projects/{pid}/runs/{run['id']}/results", headers=headers)).json()
    by_question = {r["input"].split("Q: ")[1]: r for r in results}
    passing = by_question["Question 1?"]
    assert passing["checks_passed"] is True
    assert [(c["name"], c["passed"]) for c in passing["checks"]] == [
        ("is fake", True),
        ("regex", True),
    ]
    failing = by_question["Question 0?"]
    assert failing["checks_passed"] is False
    assert failing["checks"][1]["details"] == r"no search match for /Question 1\?/"

    # Checks given in the request override the defaults; a failed generation runs no checks.
    override = await _start(api, owner, checks=[{"type": "json"}])
    assert [c["type"] for c in override.json()["checks"]] == ["json"]
    broken = FailingProvider(ProviderError("fake", "bad request", status_code=400))
    await execute_case(db_app.state.sessionmaker, lambda _n, _m: broken, *queue.jobs[3])
    await _run_all_from(db_app, queue, FakeProvider(), start=4)
    results = (
        await api.get(f"/projects/{pid}/runs/{override.json()['id']}/results", headers=headers)
    ).json()
    states = sorted((r["status"], r["checks_passed"], len(r["checks"])) for r in results)
    assert states == [("completed", False, 1), ("completed", False, 1), ("failed", None, 0)]

    # No checks at all: nothing to report.
    plain = (await _start(api, owner)).json()
    assert plain["checks"] == []
    await _run_all_from(db_app, queue, FakeProvider(), start=6)
    results = (await api.get(f"/projects/{pid}/runs/{plain['id']}/results", headers=headers)).json()
    assert {(r["checks_passed"], len(r["checks"])) for r in results} == {(None, 0)}


async def _run_all_from(
    db_app: FastAPI, queue: RecordingQueue, provider: Provider, *, start: int
) -> None:
    for job in queue.jobs[start:]:
        await execute_case(db_app.state.sessionmaker, lambda _n, _m: provider, *job)


async def test_invalid_check_configs_are_rejected(
    api: AsyncClient, queue: RecordingQueue, owner: dict[str, Any]
) -> None:
    bad = [{"type": "regex", "pattern": "("}]
    assert (await _start(api, owner, checks=bad)).status_code == 422
    created = await api.post(
        f"/projects/{owner['project_id']}/datasets",
        json={"name": "other", "checks": [{"type": "length", "min": 3, "max": 1}]},
        headers=owner["headers"],
    )
    assert created.status_code == 422
    assert queue.jobs == []
