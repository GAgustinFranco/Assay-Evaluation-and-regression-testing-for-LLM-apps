"""Runs: creation enqueues one job per case, state machine, cancellation, idempotency, retries."""

import uuid
from collections.abc import AsyncIterator, Sequence
from typing import Any

import httpx
import pytest
from arq import Retry
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

from app.core.config import Settings
from app.models import RunResult
from app.observability.langfuse import LangfuseExporter
from app.providers.base import Embeddings, Generation, Provider, ProviderError, StreamEvent
from app.providers.fake import FakeProvider
from app.services import stats
from app.services.runs import JobOutcome, execute_case, idempotency_key
from app.worker import ProviderCache, WorkerSettings, run_case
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

    async def stream(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> AsyncIterator[StreamEvent]:
        raise self.error
        yield ""  # unreachable; the `yield` makes this an async generator like real providers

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
    assert first["category"] == "general" and first["case_key"]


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


async def test_worker_without_langfuse_makes_no_http_calls_and_stores_results(
    api: AsyncClient,
    db_app: FastAPI,
    queue: RecordingQueue,
    owner: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Langfuse disabled (the default): the run completes in Postgres and nothing is sent."""

    async def no_network(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("unexpected HTTP call")

    await _start(api, owner)  # before patching: the API test client is httpx too
    monkeypatch.setattr(httpx.AsyncClient, "send", no_network)
    settings = Settings(_env_file=None, langfuse_public_key=None, langfuse_secret_key=None)
    providers = ProviderCache(settings, LangfuseExporter.from_settings(settings))
    ctx: dict[str, Any] = {
        "settings": settings,
        "sessionmaker": db_app.state.sessionmaker,
        "providers": providers,
        "job_try": 1,
    }
    for run_id, case_id, repetition in queue.jobs:
        assert await run_case(ctx, str(run_id), str(case_id), repetition) == "stored"
    await providers.aclose()

    async with db_app.state.sessionmaker() as session:
        stored = (await session.scalars(select(RunResult))).all()
    assert len(stored) == 3 and all(r.status == "completed" for r in stored)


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


async def test_repetitions_enqueue_each_case_n_times_and_complete_after_all(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, owner: dict[str, Any]
) -> None:
    assert (await _start(api, owner, repetitions=0)).status_code == 422
    assert (await _start(api, owner, repetitions=21)).status_code == 422
    run = (await _start(api, owner, repetitions=3)).json()
    assert (run["total_cases"], run["repetitions"]) == (3, 3)
    assert len(queue.jobs) == 9 and len(set(queue.jobs)) == 9
    assert sorted(job[2] for job in queue.jobs) == [0, 0, 0, 1, 1, 1, 2, 2, 2]

    url = f"/projects/{owner['project_id']}/runs/{run['id']}"
    sessionmaker, fake = db_app.state.sessionmaker, FakeProvider()
    for job in queue.jobs[:-1]:
        await execute_case(sessionmaker, lambda _n, _m: fake, *job)
    detail = (await api.get(url, headers=owner["headers"])).json()
    assert (detail["status"], detail["done_cases"]) == ("running", 8)  # 8 of 3 x 3 results
    await execute_case(sessionmaker, lambda _n, _m: fake, *queue.jobs[-1])
    detail = (await api.get(url, headers=owner["headers"])).json()
    assert (detail["status"], detail["done_cases"]) == ("completed", 9)
    results = (await api.get(f"{url}/results", headers=owner["headers"])).json()
    assert sorted(r["repetition"] for r in results) == [0, 0, 0, 1, 1, 1, 2, 2, 2]


def _bootstrap_implemented() -> bool:
    try:
        stats.bootstrap_ci([1.0], n_resamples=1, seed=0)
    except NotImplementedError:
        return False
    return True


requires_bootstrap = pytest.mark.skipif(
    not _bootstrap_implemented(), reason="bootstrap_ci not implemented yet (owner's T09 part)"
)


@pytest.fixture
def min_max_bootstrap(monkeypatch: pytest.MonkeyPatch) -> None:
    """Deterministic stand-in for bootstrap_ci: (min, max) of the values."""

    def fake(values: Sequence[float], **_: Any) -> tuple[float, float]:
        return float(min(values)), float(max(values))

    monkeypatch.setattr(stats, "bootstrap_ci", fake)


async def _set_judge_scores(db_app: FastAPI, run_id: str, scores: dict[str, float]) -> None:
    """Give every result of a case (by its question) a judge score, as if a judge had run."""
    async with db_app.state.sessionmaker() as session:
        for result in await session.scalars(
            select(RunResult).where(RunResult.run_id == uuid.UUID(run_id))
        ):
            result.judge_score = scores[result.input.split("Q: ")[1]]
        await session.commit()


async def _completed_run(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, owner: dict[str, Any], **body: Any
) -> str:
    start = len(queue.jobs)
    run = (await _start(api, owner, **body)).json()
    await _run_all_from(db_app, queue, FakeProvider(), start=start)
    return str(run["id"])


@pytest.mark.usefixtures("min_max_bootstrap")
async def test_metrics_average_repetitions_per_case(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, owner: dict[str, Any]
) -> None:
    checks = [{"type": "regex", "pattern": r"Question 1\?"}]
    run_id = await _completed_run(api, db_app, queue, owner, repetitions=2, checks=checks)
    url = f"/projects/{owner['project_id']}/runs/{run_id}/metrics"
    body = (await api.get(url, headers=owner["headers"])).json()
    assert (body["repetitions"], body["confidence"]) == (2, 0.95)
    metrics = {m["name"]: m for m in body["metrics"]}
    assert set(metrics) == {"checks_pass_rate", "latency_ms", "cost_usd"}  # no judge configured
    passed = metrics["checks_pass_rate"]
    assert (passed["n_cases"], passed["n_values"]) == (3, 6)
    assert passed["mean"] == pytest.approx(1 / 3)
    assert passed["within_case_std"] == 0.0  # the fake provider is deterministic
    assert (passed["ci_low"], passed["ci_high"]) == (0.0, 1.0)
    assert metrics["latency_ms"]["mean"] > 0
    assert metrics["cost_usd"]["mean"] == 0.0  # the fake provider is free


@pytest.mark.usefixtures("min_max_bootstrap")
async def test_comparison_flags_differences_whose_interval_crosses_zero(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, owner: dict[str, Any]
) -> None:
    pid, headers = owner["project_id"], owner["headers"]
    baseline = await _completed_run(api, db_app, queue, owner)
    better = await _completed_run(api, db_app, queue, owner, repetitions=2)
    mixed = await _completed_run(api, db_app, queue, owner)
    await _set_judge_scores(
        db_app, baseline, {"Question 0?": 0.5, "Question 1?": 0.5, "Question 2?": 0.5}
    )
    await _set_judge_scores(
        db_app, better, {"Question 0?": 0.8, "Question 1?": 0.8, "Question 2?": 0.8}
    )
    await _set_judge_scores(
        db_app, mixed, {"Question 0?": 0.7, "Question 1?": 0.4, "Question 2?": 0.5}
    )

    url = f"/projects/{pid}/runs/{better}/compare/{baseline}"
    body = (await api.get(url, headers=headers)).json()
    assert (body["candidate_run_id"], body["baseline_run_id"]) == (better, baseline)
    judge = {m["name"]: m for m in body["metrics"]}["judge_score"]
    assert judge["n_cases"] == 3
    assert judge["difference"] == pytest.approx(0.3)
    assert (judge["significant"], judge["warning"]) == (True, None)

    body = (
        await api.get(f"/projects/{pid}/runs/{mixed}/compare/{baseline}", headers=headers)
    ).json()
    metrics = {m["name"]: m for m in body["metrics"]}
    judge = metrics["judge_score"]
    assert (judge["ci_low"], judge["ci_high"]) == pytest.approx((-0.1, 0.2))
    assert judge["significant"] is False
    assert "not significant" in judge["warning"]
    assert metrics["latency_ms"]["difference"] == 0.0  # same prompts, same fake latency
    assert metrics["latency_ms"]["significant"] is False


async def test_comparison_requires_same_dataset_version_and_project(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, owner: dict[str, Any]
) -> None:
    pid, headers = owner["project_id"], owner["headers"]
    baseline = (await _start(api, owner)).json()["id"]
    other = await api.post(
        f"/projects/{pid}/datasets",
        json={
            "name": "other",
            "cases": [{"question": "Q?", "expected_answer": "A", "category": "x"}],
        },
        headers=headers,
    )
    candidate = (await _start(api, {**owner, "dataset_id": other.json()["id"]})).json()["id"]
    url = f"/projects/{pid}/runs/{candidate}/compare/{baseline}"
    assert (await api.get(url, headers=headers)).status_code == 422
    missing = f"/projects/{pid}/runs/{candidate}/compare/{uuid.uuid4()}"
    assert (await api.get(missing, headers=headers)).status_code == 404
    stranger = await register(api, "stranger@acme.com")
    assert (await api.get(url, headers=stranger["headers"])).status_code in (403, 404)


@requires_bootstrap
async def test_real_bootstrap_end_to_end(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, owner: dict[str, Any]
) -> None:
    pid, headers = owner["project_id"], owner["headers"]
    baseline = await _completed_run(api, db_app, queue, owner)
    better = await _completed_run(api, db_app, queue, owner)
    await _set_judge_scores(
        db_app, baseline, {"Question 0?": 0.5, "Question 1?": 0.5, "Question 2?": 0.5}
    )
    await _set_judge_scores(
        db_app, better, {"Question 0?": 0.9, "Question 1?": 0.5, "Question 2?": 0.6}
    )

    metrics = (await api.get(f"/projects/{pid}/runs/{better}/metrics", headers=headers)).json()
    judge = {m["name"]: m for m in metrics["metrics"]}["judge_score"]
    assert judge["ci_low"] <= judge["mean"] <= judge["ci_high"]
    body = (
        await api.get(f"/projects/{pid}/runs/{better}/compare/{baseline}", headers=headers)
    ).json()
    judge = {m["name"]: m for m in body["metrics"]}["judge_score"]
    # Per-case differences [0.4, 0, 0.1]: resamples can be all zeros, so the CI touches 0.
    assert judge["ci_low"] == pytest.approx(0.0) and judge["ci_high"] == pytest.approx(0.4)
    assert judge["significant"] is False


async def test_preferences_are_recorded_per_case_and_overwritten(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, owner: dict[str, Any]
) -> None:
    pid, headers = owner["project_id"], owner["headers"]
    baseline = await _completed_run(api, db_app, queue, owner)
    candidate = await _completed_run(api, db_app, queue, owner)
    results = (await api.get(f"/projects/{pid}/runs/{candidate}/results", headers=headers)).json()
    first, second = results[0]["case_id"], results[1]["case_id"]
    url = f"/projects/{pid}/runs/{candidate}/compare/{baseline}/preferences"
    assert (await api.get(url, headers=headers)).json() == []

    saved = await api.put(f"{url}/{first}", json={"choice": "candidate"}, headers=headers)
    assert saved.status_code == 200, saved.text
    assert (saved.json()["case_id"], saved.json()["choice"]) == (first, "candidate")
    await api.put(f"{url}/{second}", json={"choice": "tie"}, headers=headers)
    again = await api.put(f"{url}/{first}", json={"choice": "baseline"}, headers=headers)
    assert again.json()["choice"] == "baseline"

    listed = {p["case_id"]: p["choice"] for p in (await api.get(url, headers=headers)).json()}
    assert listed == {first: "baseline", second: "tie"}  # overwritten, not duplicated
    # Preferences belong to an ordered pair: the reversed comparison starts empty.
    reversed_url = f"/projects/{pid}/runs/{baseline}/compare/{candidate}/preferences"
    assert (await api.get(reversed_url, headers=headers)).json() == []


async def test_preference_validation_and_roles(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, owner: dict[str, Any]
) -> None:
    pid, headers = owner["project_id"], owner["headers"]
    baseline = await _completed_run(api, db_app, queue, owner)
    candidate = await _completed_run(api, db_app, queue, owner)
    case_id = (await api.get(f"/projects/{pid}/runs/{candidate}/results", headers=headers)).json()[
        0
    ]["case_id"]
    url = f"/projects/{pid}/runs/{candidate}/compare/{baseline}/preferences"

    bad_choice = await api.put(f"{url}/{case_id}", json={"choice": "A"}, headers=headers)
    assert bad_choice.status_code == 422
    unknown_case = await api.put(f"{url}/{uuid.uuid4()}", json={"choice": "tie"}, headers=headers)
    assert unknown_case.status_code == 422
    itself = f"/projects/{pid}/runs/{candidate}/compare/{candidate}/preferences/{case_id}"
    assert (await api.put(itself, json={"choice": "tie"}, headers=headers)).status_code == 422

    viewer = await _join(api, owner, "viewer@acme.com", "viewer")
    as_viewer = await api.put(f"{url}/{case_id}", json={"choice": "tie"}, headers=viewer["headers"])
    assert as_viewer.status_code == 403
    assert (await api.get(url, headers=viewer["headers"])).status_code == 200
    stranger = await register(api, "eve@evil.com", org="Evil")
    assert (await api.get(url, headers=stranger["headers"])).status_code in (403, 404)


async def test_human_labels_are_stored_per_result_and_labeller(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, owner: dict[str, Any]
) -> None:
    pid, headers = owner["project_id"], owner["headers"]
    run_id = await _completed_run(api, db_app, queue, owner)
    results = (await api.get(f"/projects/{pid}/runs/{run_id}/results", headers=headers)).json()
    first, second = results[0], results[1]
    base = f"/projects/{pid}/runs/{run_id}"
    assert (await api.get(f"{base}/labels", headers=headers)).json() == []

    saved = await api.put(
        f"{base}/results/{first['id']}/label", json={"label": "partial"}, headers=headers
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["case_id"] == first["case_id"]
    assert first["expected_answer"]  # reviewers grade against the reference answer
    await api.put(
        f"{base}/results/{second['id']}/label", json={"label": "correct"}, headers=headers
    )
    await api.put(
        f"{base}/results/{first['id']}/label", json={"label": "incorrect"}, headers=headers
    )

    # A second annotator keeps their own label for the same result.
    member = await _join(api, owner, "member@acme.com", "member")
    await api.put(
        f"{base}/results/{first['id']}/label", json={"label": "correct"}, headers=member["headers"]
    )
    everyone = (await api.get(f"{base}/labels", headers=headers)).json()
    assert len(everyone) == 3
    mine = (await api.get(f"{base}/labels?mine=true", headers=headers)).json()
    assert {lab["result_id"]: lab["label"] for lab in mine} == {
        first["id"]: "incorrect",  # overwritten, not duplicated
        second["id"]: "correct",
    }


async def test_human_label_validation_and_roles(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, owner: dict[str, Any]
) -> None:
    pid, headers = owner["project_id"], owner["headers"]
    run_id = await _completed_run(api, db_app, queue, owner)
    other_run = await _completed_run(api, db_app, queue, owner)
    result_id = (await api.get(f"/projects/{pid}/runs/{run_id}/results", headers=headers)).json()[
        0
    ]["id"]
    url = f"/projects/{pid}/runs/{run_id}/results/{result_id}/label"

    assert (await api.put(url, json={"label": "great"}, headers=headers)).status_code == 422
    wrong_run = f"/projects/{pid}/runs/{other_run}/results/{result_id}/label"
    assert (await api.put(wrong_run, json={"label": "correct"}, headers=headers)).status_code == 404
    unknown = f"/projects/{pid}/runs/{run_id}/results/{uuid.uuid4()}/label"
    assert (await api.put(unknown, json={"label": "correct"}, headers=headers)).status_code == 404

    viewer = await _join(api, owner, "viewer@acme.com", "viewer")
    as_viewer = await api.put(url, json={"label": "correct"}, headers=viewer["headers"])
    assert as_viewer.status_code == 403
    labels = f"/projects/{pid}/runs/{run_id}/labels"
    assert (await api.get(labels, headers=viewer["headers"])).status_code == 200
    stranger = await register(api, "eve@evil.com", org="Evil")
    assert (await api.get(labels, headers=stranger["headers"])).status_code in (403, 404)


async def test_retest_labels_are_kept_apart_from_first_labels(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, owner: dict[str, Any]
) -> None:
    pid, headers = owner["project_id"], owner["headers"]
    run_id = await _completed_run(api, db_app, queue, owner)
    result = (await api.get(f"/projects/{pid}/runs/{run_id}/results", headers=headers)).json()[0]
    url = f"/projects/{pid}/runs/{run_id}/results/{result['id']}/label"

    early = await api.put(url, json={"label": "correct", "retest": True}, headers=headers)
    assert early.status_code == 409  # a retest needs a first label
    await api.put(url, json={"label": "correct"}, headers=headers)
    retest = await api.put(url, json={"label": "partial", "retest": True}, headers=headers)
    assert retest.status_code == 200 and retest.json()["is_retest"] is True
    await api.put(url, json={"label": "incorrect", "retest": True}, headers=headers)  # overwrite
    labels = (await api.get(f"/projects/{pid}/runs/{run_id}/labels", headers=headers)).json()
    assert {(lab["is_retest"], lab["label"]) for lab in labels} == {
        (False, "correct"),
        (True, "incorrect"),
    }


async def test_calibration_history_per_rubric_version(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, owner: dict[str, Any]
) -> None:
    pid, headers = owner["project_id"], owner["headers"]
    rubric = (
        await api.post(f"/projects/{pid}/rubrics", json={"name": "qa"}, headers=headers)
    ).json()
    base = f"/projects/{pid}/rubrics/{rubric['id']}"
    v1 = (await api.get(f"{base}/versions", headers=headers)).json()[0]["id"]
    run_id = await _completed_run(api, db_app, queue, owner)
    # Judge classes: Question 0 → correct, 1 → partial, 2 → incorrect.
    scores = {"Question 0?": 0.9, "Question 1?": 0.5, "Question 2?": 0.1}
    async with db_app.state.sessionmaker() as session:
        for row in await session.scalars(
            select(RunResult).where(RunResult.run_id == uuid.UUID(run_id))
        ):
            row.judge_score = scores[row.input.split("Q: ")[1]]
            row.rubric_version_id = uuid.UUID(v1)
        await session.commit()
    results = (await api.get(f"/projects/{pid}/runs/{run_id}/results", headers=headers)).json()
    by_question = {r["input"].split("Q: ")[1]: r["id"] for r in results}
    runs = f"/projects/{pid}/runs/{run_id}/results"
    human = {"Question 0?": "correct", "Question 1?": "correct", "Question 2?": "incorrect"}
    for question, label in human.items():
        await api.put(
            f"{runs}/{by_question[question]}/label", json={"label": label}, headers=headers
        )
    retest_url = f"{runs}/{by_question['Question 0?']}/label"
    await api.put(retest_url, json={"label": "correct", "retest": True}, headers=headers)
    await api.post(
        f"{base}/versions",
        json={"criteria": [{"name": "ok", "description": "Is it right?"}], "note": "v2"},
        headers=headers,
    )

    response = await api.get(f"{base}/calibration", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["classes"] == ["correct", "partial", "incorrect"]
    latest, first = body["versions"]
    assert (latest["version"], latest["judge_vs_human"]["n"], latest["retest"]["n"]) == (2, 0, 0)
    judged = first["judge_vs_human"]
    assert judged["n"] == 3 and judged["percent"] == pytest.approx(2 / 3)
    # Rows human, columns judge: one "correct" the judge called "partial".
    assert judged["matrix"] == [[1, 1, 0], [0, 0, 0], [0, 0, 1]]
    assert judged["kappa"] == pytest.approx(0.5)
    assert first["retest"]["n"] == 1 and first["retest"]["percent"] == 1.0

    stranger = await register(api, "eve@evil.com", org="Evil")
    assert (await api.get(f"{base}/calibration", headers=stranger["headers"])).status_code in (
        403,
        404,
    )
