"""RAG evaluation (T20): RAG metrics as eval types, RAG vs no-RAG runs on the same dataset.

`RagScript` is one fake provider for every role: it answers by system prompt (pipeline nodes) or
by the shape of the metric prompt (judge), so everything stays offline and deterministic.
"""

import json
import re
import uuid
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

from app.models import RagQuery, RunResult
from app.providers.base import Generation, Provider
from app.providers.fake import FakeProvider
from app.rag.pipeline import GENERATE_SYSTEM, REWRITE_SYSTEM, VERIFY_SYSTEM
from app.rag.rerank import FakeReranker
from app.rag.target import PipelineRagTarget
from app.services.rag_eval import (
    RagAnswer,
    RagMetric,
    RetrievedContext,
    cited_sentences,
    parse_citations,
    parse_faithfulness,
    parse_relevance,
    score_rag_metrics,
)
from app.services.runs import execute_case
from tests.conftest import register
from tests.test_runs import RecordingQueue
from tests.test_tenancy_api import _project

CORPUS = {
    "refunds": "Refunds are issued within 14 days of purchase. Contact support to request one.",
    "shipping": "Standard shipping takes 3 to 5 business days. Express delivery costs extra.",
    "warranty": "Every device has a two year warranty covering manufacturing defects.",
}
RAG_ANSWER = "Refunds are issued within 14 days [S1]. Shipping is free [S2]."
METRICS = [m.value for m in RagMetric]


class RagScript(FakeProvider):
    """Pipeline nodes and metric judges get canned replies; anything else falls back to fake."""

    def __init__(self, *, judge_replies: dict[str, str] | None = None) -> None:
        super().__init__()
        self.judge_replies = judge_replies or {}
        self.prompts: list[str] = []

    def _reply(self, system: str | None, prompt: str) -> str | None:
        if system == REWRITE_SYSTEM:
            return "refunds"
        if system == GENERATE_SYSTEM:
            return RAG_ANSWER
        if system == VERIFY_SYSTEM:
            return json.dumps({"grounded": True, "reason": "ok"})
        if prompt.startswith("Split the ANSWER"):
            return self.judge_replies.get(
                "faithfulness",
                json.dumps(
                    {
                        "claims": [
                            {"claim": "refunds in 14 days", "supported": True},
                            {"claim": "shipping is free", "supported": False},
                        ]
                    }
                ),
            )
        if prompt.startswith("For each retrieved SOURCE"):
            markers = dict.fromkeys(re.findall(r"^\[(S\d+)\]", prompt, flags=re.MULTILINE))
            return json.dumps({"contexts": [{"marker": m, "relevant": m == "S1"} for m in markers]})
        if prompt.startswith("Each numbered item"):
            ids = re.findall(r"^(\d+)\. SENTENCE: (.*)$", prompt, flags=re.MULTILINE)
            return json.dumps(
                {"citations": [{"id": int(i), "supported": "Refunds" in s} for i, s in ids]}
            )
        return None

    async def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> Generation:
        self.prompts.append(prompt)
        reply = self._reply(system, prompt)
        if reply is not None:
            self._responses[prompt] = reply
        return await super().generate(prompt, system=system, max_tokens=max_tokens)


# ------------------------------------------------------------------------------ unit tests


def _answer(text: str, markers: tuple[str, ...] = ("S1", "S2")) -> RagAnswer:
    contexts = [RetrievedContext(m, str(uuid.uuid4()), f"content of {m}") for m in markers]
    return RagAnswer(
        answer=text, contexts=contexts, query_id=None, provider="fake", model="fake-model"
    )


def test_cited_sentences_pair_each_sentence_with_each_marker() -> None:
    items = cited_sentences("A is true [S1, S2]. B too [S2][S2]! No citation here.")
    assert [(i.id, i.marker) for i in items] == [(1, "S1"), (2, "S2"), (3, "S2")]
    assert items[0].sentence == "A is true [S1, S2]."


def test_parsers_score_and_validate() -> None:
    claims = {"claims": [{"claim": "a", "supported": True}, {"claim": "b", "supported": False}]}
    assert parse_faithfulness(json.dumps(claims))[0] == 0.5
    assert parse_faithfulness('{"claims": []}') == (1.0, "The answer makes no factual claims.")
    relevance = {"contexts": [{"marker": "S1", "relevant": True}]}
    with pytest.raises(Exception, match="missing"):
        parse_relevance(json.dumps(relevance), ["S1", "S2"])
    items = cited_sentences("A [S1]. B [S2].")
    score, reason = parse_citations(
        '{"citations": [{"id": 1, "supported": true}, {"id": 2, "supported": true}]}', items, 2
    )
    assert score == 0.5 and "2 name unknown sources" in reason  # unknown markers count as wrong


async def test_edge_cases_are_scored_without_the_judge() -> None:
    judge = RagScript()
    no_context = _answer("I don't know.", markers=())
    uncited = _answer("Refunds take 14 days.")
    scored = await score_rag_metrics(list(RagMetric), judge, question="q", answer=no_context)
    assert [(r.metric, r.score, r.attempts) for r in scored] == [
        (RagMetric.FAITHFULNESS, 0.0, 0),
        (RagMetric.CONTEXT_RELEVANCE, 0.0, 0),
        (RagMetric.CITATION_CORRECTNESS, 0.0, 0),
    ]
    [citation] = await score_rag_metrics(
        [RagMetric.CITATION_CORRECTNESS], judge, question="q", answer=uncited
    )
    assert citation.score == 0.0 and "cites none" in citation.reason
    assert judge.prompts == []


async def test_invalid_judge_replies_are_stored_as_metric_errors() -> None:
    judge = RagScript(judge_replies={"faithfulness": "not json"})
    [faithfulness, relevance] = await score_rag_metrics(
        [RagMetric.FAITHFULNESS, RagMetric.CONTEXT_RELEVANCE],
        judge,
        question="q",
        answer=_answer("Refunds take 14 days [S1]."),
    )
    assert faithfulness.score is None and faithfulness.error and faithfulness.attempts == 2
    assert relevance.score == 0.5  # one failing metric does not affect the others


# ----------------------------------------------------------------------- run integration


@pytest.fixture
def queue(db_app: FastAPI) -> RecordingQueue:
    recording = RecordingQueue()
    db_app.state.job_queue = recording
    return recording


@pytest.fixture
async def project(api: AsyncClient) -> dict[str, Any]:
    """A project with a knowledge base, a 3-case dataset and a plain prompt."""
    user = await register(api, "owner@acme.com")
    pid = await _project(api, user)
    user["project_id"] = pid
    headers = user["headers"]
    collection = await api.post(
        f"/projects/{pid}/rag/collections", json={"name": "kb"}, headers=headers
    )
    assert collection.status_code == 201, collection.text
    user["collection_id"] = collection.json()["id"]
    for title, content in CORPUS.items():
        created = await api.post(
            f"/projects/{pid}/rag/collections/{user['collection_id']}/documents",
            json={"title": title, "content": content},
            headers=headers,
        )
        assert created.status_code == 201, created.text
    cases = [
        {"question": q, "expected_answer": a, "category": "support"}
        for q, a in [
            ("How long do refunds take?", "14 days"),
            ("How long is shipping?", "3 to 5 business days"),
            ("How long is the warranty?", "Two years"),
        ]
    ]
    dataset = await api.post(
        f"/projects/{pid}/datasets", json={"name": "support", "cases": cases}, headers=headers
    )
    prompt = await api.post(
        f"/projects/{pid}/prompts",
        json={"name": "qa", "template": "{{ question }}"},
        headers=headers,
    )
    assert dataset.status_code == 201 and prompt.status_code == 201
    user["dataset_id"], user["prompt_id"] = dataset.json()["id"], prompt.json()["id"]
    return user


async def _start(api: AsyncClient, user: dict[str, Any], **body: Any) -> Any:
    return await api.post(
        f"/projects/{user['project_id']}/runs",
        json={"dataset_id": user["dataset_id"], "prompt_id": user["prompt_id"], **body},
        headers=user["headers"],
    )


async def _execute(
    db_app: FastAPI, queue: RecordingQueue, provider: Provider, *, with_target: bool = True
) -> None:
    target = PipelineRagTarget(embedder=FakeProvider(), reranker=FakeReranker())
    for job in queue.jobs:
        await execute_case(
            db_app.state.sessionmaker,
            lambda _n, _m: provider,
            *job,
            rag_target=target if with_target else None,
        )
    queue.jobs.clear()


async def test_rag_and_no_rag_runs_on_the_same_dataset_are_comparable(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, project: dict[str, Any]
) -> None:
    provider = RagScript()
    rag = await _start(
        api,
        project,
        target="rag",
        rag_collection_id=project["collection_id"],
        rag_k=2,
        rag_max_retries=0,
        rag_metrics=[*METRICS, "faithfulness"],  # duplicates are dropped
    )
    assert rag.status_code == 201, rag.text
    run = rag.json()
    assert run["target"] == "rag" and run["rag_metrics"] == METRICS and run["rag_k"] == 2
    assert run["judge_provider"] == "fake" and run["judge_model"] != run["model"]
    await _execute(db_app, queue, provider)

    base = f"/projects/{project['project_id']}/runs"
    results = (await api.get(f"{base}/{run['id']}/results", headers=project["headers"])).json()
    assert len(results) == 3
    for result in results:
        assert result["status"] == "completed"
        assert result["output"] == RAG_ANSWER
        assert result["rag_query_id"] is not None
        scores = {m["metric"]: m["score"] for m in result["rag_metrics"]}
        # 1 of 2 claims supported, S1 of S1..S2 relevant, 1 of 2 citations supports its sentence.
        assert scores == {
            "faithfulness": 0.5,
            "context_relevance": 0.5,
            "citation_correctness": 0.5,
        }
    async with db_app.state.sessionmaker() as session:
        query_ids = await session.scalars(
            select(RunResult.rag_query_id).where(RunResult.run_id == uuid.UUID(run["id"]))
        )
        queries = await session.scalars(select(RagQuery).where(RagQuery.id.in_(list(query_ids))))
        assert len(list(queries)) == 3  # each answer kept its pipeline trace

    metrics = (await api.get(f"{base}/{run['id']}/metrics", headers=project["headers"])).json()
    names = {m["name"]: m for m in metrics["metrics"]}
    assert set(METRICS) <= set(names)
    assert names["faithfulness"]["mean"] == 0.5

    plain = await _start(api, project)  # same dataset, "no RAG"
    assert plain.status_code == 201, plain.text
    assert plain.json()["target"] == "llm" and plain.json()["rag_metrics"] == []
    await _execute(db_app, queue, provider)

    comparison = await api.get(
        f"{base}/{run['id']}/compare/{plain.json()['id']}", headers=project["headers"]
    )
    assert comparison.status_code == 200, comparison.text
    body = comparison.json()
    assert (body["baseline_target"], body["candidate_target"]) == ("llm", "rag")
    compared = {m["name"] for m in body["metrics"]}
    assert {"latency_ms", "cost_usd"} <= compared
    assert compared.isdisjoint(METRICS)  # the no-RAG baseline has no RAG metrics


async def test_rag_run_route_threshold_reaches_the_pipeline(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, project: dict[str, Any]
) -> None:
    """A threshold above any cosine similarity routes every case to the bare model (T26)."""
    rag = await _start(
        api,
        project,
        target="rag",
        rag_collection_id=project["collection_id"],
        rag_route_threshold=1.0,
    )
    assert rag.status_code == 201, rag.text
    run = rag.json()
    assert run["rag_route_threshold"] == 1.0
    await _execute(db_app, queue, RagScript())
    async with db_app.state.sessionmaker() as session:
        query_ids = list(
            await session.scalars(
                select(RunResult.rag_query_id).where(RunResult.run_id == uuid.UUID(run["id"]))
            )
        )
        routes = list(
            await session.scalars(select(RagQuery.route).where(RagQuery.id.in_(query_ids)))
        )
    assert len(routes) == 3 and set(routes) == {"direct"}

    llm_with_threshold = await _start(api, project, rag_route_threshold=0.5)
    assert llm_with_threshold.status_code == 422


async def test_rag_run_configuration_is_validated(
    api: AsyncClient, queue: RecordingQueue, project: dict[str, Any]
) -> None:
    collection = project["collection_id"]
    assert (await _start(api, project, target="rag")).status_code == 422
    llm_with_metrics = await _start(api, project, rag_metrics=["faithfulness"])
    assert llm_with_metrics.status_code == 422
    unknown_metric = await _start(
        api, project, target="rag", rag_collection_id=collection, rag_metrics=["vibes"]
    )
    assert unknown_metric.status_code == 422
    assert (await _start(api, project, judge_model="other")).status_code == 422
    missing = await _start(api, project, target="rag", rag_collection_id=str(uuid.uuid4()))
    assert missing.status_code == 404

    empty = await api.post(
        f"/projects/{project['project_id']}/rag/collections",
        json={"name": "empty"},
        headers=project["headers"],
    )
    no_documents = await _start(api, project, target="rag", rag_collection_id=empty.json()["id"])
    assert no_documents.status_code == 422
    assert "no documents" in no_documents.json()["detail"]
    assert queue.jobs == []


async def test_rag_run_without_a_configured_target_fails_its_cases(
    api: AsyncClient, db_app: FastAPI, queue: RecordingQueue, project: dict[str, Any]
) -> None:
    response = await _start(api, project, target="rag", rag_collection_id=project["collection_id"])
    run_id = response.json()["id"]
    await _execute(db_app, queue, RagScript(), with_target=False)
    run = await api.get(
        f"/projects/{project['project_id']}/runs/{run_id}", headers=project["headers"]
    )
    assert run.json()["status"] == "failed"
    results = await api.get(
        f"/projects/{project['project_id']}/runs/{run_id}/results", headers=project["headers"]
    )
    assert all("no RAG target" in r["error"] for r in results.json())
