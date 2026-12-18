"""LangGraph RAG pipeline: end-to-end runs with fake providers, the retry cap, citations, traces.

`ScriptedProvider` is the fake provider plus canned replies chosen by the node's system prompt
(the prompts themselves contain chunk ids, which change every run). Everything stays offline.
"""

import ast
import json
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import RagCollection, RagTraceStep
from app.observability.langfuse import LangfuseExporter
from app.providers.base import Generation
from app.providers.fake import FakeProvider
from app.rag.pipeline import (
    DIRECT_REASON,
    GENERATE_SYSTEM,
    REWRITE_SYSTEM,
    VERIFY_SYSTEM,
    Context,
    RagPipeline,
    RagState,
    choose_route,
    clean_query,
    extract_citations,
    parse_groundedness,
    to_records,
)
from app.rag.rerank import FakeReranker
from app.rag.store import top_similarity
from tests.conftest import register
from tests.test_tenancy_api import _project

CORPUS = {
    "refunds": "Refunds are issued within 14 days of purchase. Contact support to request one.",
    "shipping": "Standard shipping takes 3 to 5 business days. Express delivery costs extra.",
    "warranty": "Every device has a two year warranty covering manufacturing defects.",
}
PASS = ["rewrite", "retrieve", "rerank", "generate", "verify"]
GROUNDED = json.dumps({"grounded": True, "reason": "Every claim is supported."})
UNGROUNDED = json.dumps({"grounded": False, "reason": "The 30-day claim is unsupported."})


class ScriptedProvider(FakeProvider):
    """Replies from `script[system]` in order; the last reply repeats once the list runs out."""

    def __init__(self, script: dict[str, list[str]]) -> None:
        super().__init__()
        self.script = {system: list(replies) for system, replies in script.items()}
        self.calls: list[tuple[str, str]] = []

    async def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> Generation:
        self.calls.append((system or "", prompt))
        replies = self.script.get(system or "")
        if replies:
            self._responses[prompt] = replies.pop(0) if len(replies) > 1 else replies[0]
        return await super().generate(
            prompt, system=system, temperature=temperature, max_tokens=max_tokens
        )

    def prompts(self, system: str) -> list[str]:
        return [prompt for called, prompt in self.calls if called == system]


@pytest.fixture
async def owner(api: AsyncClient) -> dict[str, Any]:
    user = await register(api, "owner@acme.com")
    user["project_id"] = await _project(api, user)
    return user


@pytest.fixture
async def kb(api: AsyncClient, owner: dict[str, Any]) -> dict[str, Any]:
    """A collection with the corpus ingested: its API base path and document ids by title."""
    response = await api.post(
        f"/projects/{owner['project_id']}/rag/collections",
        json={"name": "kb"},
        headers=owner["headers"],
    )
    assert response.status_code == 201, response.text
    collection_id = response.json()["id"]
    base = f"/projects/{owner['project_id']}/rag/collections/{collection_id}"
    documents: dict[str, str] = {}
    for title, content in CORPUS.items():
        created = await api.post(
            f"{base}/documents", json={"title": title, "content": content}, headers=owner["headers"]
        )
        assert created.status_code == 201, created.text
        documents[title] = created.json()["id"]
    return {"id": uuid.UUID(collection_id), "base": base, "documents": documents}


@pytest.fixture
async def session(db_app: FastAPI) -> AsyncIterator[AsyncSession]:
    async with db_app.state.sessionmaker() as db_session:
        yield db_session


async def _run(
    session: AsyncSession,
    kb: dict[str, Any],
    llm: FakeProvider,
    judge: FakeProvider,
    *,
    max_retries: int = 2,
    exporter: LangfuseExporter | None = None,
    question: str = "How long do refunds take?",
    route_threshold: float | None = None,
) -> RagState:
    collection = await session.get(RagCollection, kb["id"])
    assert collection is not None
    pipeline = RagPipeline(
        session=session,
        collection=collection,
        llm=llm,
        judge=judge,
        embedder=FakeProvider(),
        reranker=FakeReranker(),
        k=2,
        exporter=exporter,
    )
    return await pipeline.run(question, max_retries=max_retries, route_threshold=route_threshold)


def _llm(*answers: str) -> ScriptedProvider:
    return ScriptedProvider({REWRITE_SYSTEM: ["refunds days"], GENERATE_SYSTEM: list(answers)})


async def test_graph_answers_with_citations_to_chunk_ids(
    session: AsyncSession, kb: dict[str, Any]
) -> None:
    llm = _llm("Refunds are issued within 14 days [S1].")
    judge = ScriptedProvider({VERIFY_SYSTEM: [GROUNDED]})

    state = await _run(session, kb, llm, judge)

    assert state["grounded"] is True
    assert state["attempt"] == 1
    assert [s["node"] for s in state["steps"]] == PASS
    assert state["search_query"] == "refunds days"
    [citation] = state["citations"]
    assert citation["marker"] == "S1"
    assert citation["document_id"] == kb["documents"]["refunds"]
    assert citation["chunk_id"] == state["contexts"][0]["chunk_id"]
    # The generator saw the sources under their markers; the judge saw only the cited one.
    assert "[S1] Refunds are issued" in llm.prompts(GENERATE_SYSTEM)[0]
    [verify_prompt] = judge.prompts(VERIFY_SYSTEM)
    assert "[S1]" in verify_prompt and "[S2]" not in verify_prompt
    generate_step = state["steps"][3]
    assert generate_step["output"]["cited_chunk_ids"] == [citation["chunk_id"]]
    assert generate_step["input_tokens"] > 0 and generate_step["latency_ms"] >= 0


async def test_retry_loop_stops_after_two_retries(
    session: AsyncSession, kb: dict[str, Any]
) -> None:
    llm = _llm("Refunds take 30 days [S1].")
    judge = ScriptedProvider({VERIFY_SYSTEM: [UNGROUNDED]})

    state = await _run(session, kb, llm, judge)

    assert state["grounded"] is False
    assert state["attempt"] == 3  # first pass + 2 retries, then it gives up
    assert [s["node"] for s in state["steps"]] == PASS * 3
    assert [s["attempt"] for s in state["steps"]] == [1] * 5 + [2] * 5 + [3] * 5
    assert len(judge.prompts(VERIFY_SYSTEM)) == 3
    # Retries rewrite the query with the verifier's feedback.
    first, second, _third = llm.prompts(REWRITE_SYSTEM)
    assert "rejected" not in first
    assert "The 30-day claim is unsupported." in second


@pytest.mark.parametrize(("max_retries", "passes"), [(0, 1), (1, 2), (5, 3)])
async def test_max_retries_is_capped(
    session: AsyncSession, kb: dict[str, Any], max_retries: int, passes: int
) -> None:
    state = await _run(
        session,
        kb,
        _llm("Refunds take 30 days [S1]."),
        ScriptedProvider({VERIFY_SYSTEM: [UNGROUNDED]}),
        max_retries=max_retries,
    )
    assert state["attempt"] == passes
    assert len(state["steps"]) == 5 * passes


async def test_retry_can_recover(session: AsyncSession, kb: dict[str, Any]) -> None:
    llm = _llm("Refunds take 30 days [S1].", "Refunds are issued within 14 days [S1].")
    judge = ScriptedProvider({VERIFY_SYSTEM: [UNGROUNDED, GROUNDED]})

    state = await _run(session, kb, llm, judge)

    assert state["grounded"] is True
    assert state["attempt"] == 2
    assert state["answer"] == "Refunds are issued within 14 days [S1]."


async def test_uncited_answers_fail_without_calling_the_judge(
    session: AsyncSession, kb: dict[str, Any]
) -> None:
    judge = ScriptedProvider({VERIFY_SYSTEM: [GROUNDED]})
    state = await _run(session, kb, _llm("Refunds take two weeks."), judge, max_retries=0)
    assert state["grounded"] is False
    assert "cites none" in state["verdict_reason"]
    assert judge.calls == []


async def test_citing_an_unknown_source_is_not_grounded(
    session: AsyncSession, kb: dict[str, Any]
) -> None:
    judge = ScriptedProvider({VERIFY_SYSTEM: [GROUNDED]})
    llm = _llm("Refunds take 14 days [S1][S7].")
    state = await _run(session, kb, llm, judge, max_retries=0)
    assert state["invalid_markers"] == ["S7"]
    assert [c["marker"] for c in state["citations"]] == ["S1"]
    assert state["grounded"] is False
    assert "S7" in state["verdict_reason"]


async def test_nodes_are_exported_to_langfuse_as_spans(
    session: AsyncSession, kb: dict[str, Any]
) -> None:
    events: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        events.extend(json.loads(request.content)["batch"])
        return httpx.Response(207, json={"successes": [], "errors": []})

    exporter = LangfuseExporter(
        httpx.AsyncClient(base_url="http://langfuse", transport=httpx.MockTransport(handler))
    )
    llm = _llm("Refunds are issued within 14 days [S1].")
    await _run(session, kb, llm, ScriptedProvider({VERIFY_SYSTEM: [GROUNDED]}), exporter=exporter)
    await exporter.aclose()
    spans = [e["body"]["name"] for e in events if e["type"] == "span-create"]
    assert spans == [f"rag.{node}" for node in PASS]


async def test_ask_endpoint_stores_per_node_traces(
    api: AsyncClient, owner: dict[str, Any], kb: dict[str, Any], db_app: FastAPI
) -> None:
    """Default fake providers never produce a grounded verdict, so the API run hits the cap."""
    response = await api.post(
        f"{kb['base']}/ask",
        json={"question": "How long do refunds take?"},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["attempts"] == 3
    assert body["grounded"] is False
    assert [s["node"] for s in body["steps"]] == PASS * 3
    assert [s["sequence"] for s in body["steps"]] == list(range(15))
    assert body["llm_provider"] == "fake" and body["judge_model"] == "fake-judge"
    assert body["input_tokens"] == sum(s["input_tokens"] for s in body["steps"])

    async with db_app.state.sessionmaker() as db_session:
        stored = await db_session.scalar(
            select(func.count())
            .select_from(RagTraceStep)
            .where(RagTraceStep.query_id == uuid.UUID(body["id"]))
        )
    assert stored == 15

    fetched = await api.get(f"{kb['base']}/queries/{body['id']}", headers=owner["headers"])
    assert fetched.status_code == 200

    # SQLite drops the timezone of stored datetimes (Postgres keeps it), so skip started_at.
    def without_times(query: dict[str, Any]) -> dict[str, Any]:
        steps = [{k: v for k, v in s.items() if k != "started_at"} for s in query["steps"]]
        return {**query, "steps": steps}

    assert without_times(fetched.json()) == without_times(body)
    missing = await api.get(f"{kb['base']}/queries/{uuid.uuid4()}", headers=owner["headers"])
    assert missing.status_code == 404


# ------------------------------------------------------------------------------ router (T26)
# The fake embedder hashes the whole text, so only a question identical to a chunk is "close"
# (similarity 1.0); any other text lands far away. That makes coverage deterministic offline.


def test_choose_route_compares_the_top_similarity_with_the_threshold() -> None:
    assert choose_route(0.8, 0.7) == "kb"
    assert choose_route(0.7, 0.7) == "kb"  # reaching the threshold is enough
    assert choose_route(0.69, 0.7) == "direct"
    assert choose_route(None, -1.0) == "direct"  # an empty collection covers nothing


async def test_top_similarity_finds_the_closest_chunk(
    session: AsyncSession, kb: dict[str, Any]
) -> None:
    [vector] = (await FakeProvider().embed([CORPUS["shipping"]])).vectors
    assert await top_similarity(session, kb["id"], vector) == pytest.approx(1.0)
    assert await top_similarity(session, uuid.uuid4(), vector) is None


async def test_router_sends_uncovered_questions_to_the_bare_model(
    session: AsyncSession, kb: dict[str, Any]
) -> None:
    llm = ScriptedProvider({"": ["Paris."]})  # the direct call has no system prompt
    judge = ScriptedProvider({VERIFY_SYSTEM: [GROUNDED]})

    state = await _run(
        session, kb, llm, judge, question="What is the capital of France?", route_threshold=0.9
    )

    assert state["route"] == "direct"
    assert state["top_similarity"] is not None and state["top_similarity"] < 0.9
    assert [s["node"] for s in state["steps"]] == ["route", "direct"]
    assert state["answer"] == "Paris."
    assert state["attempt"] == 1
    assert state["grounded"] is False and state["verdict_reason"] == DIRECT_REASON
    assert state["contexts"] == [] and state["citations"] == []
    # One model call with the question as is, no rewrite and no groundedness check.
    assert llm.calls == [("", "What is the capital of France?")]
    assert judge.calls == []
    route_step = state["steps"][0]
    assert route_step["input"]["threshold"] == 0.9
    assert route_step["output"]["route"] == "direct"


async def test_router_keeps_covered_questions_on_the_grounded_path(
    session: AsyncSession, kb: dict[str, Any]
) -> None:
    llm = _llm("Refunds are issued within 14 days [S1].")
    judge = ScriptedProvider({VERIFY_SYSTEM: [GROUNDED]})

    state = await _run(session, kb, llm, judge, question=CORPUS["refunds"], route_threshold=0.9)

    assert state["route"] == "kb"
    assert state["top_similarity"] == pytest.approx(1.0)
    assert [s["node"] for s in state["steps"]] == ["route", *PASS]
    assert state["grounded"] is True


async def test_router_route_is_stored_in_the_trace(
    session: AsyncSession, kb: dict[str, Any]
) -> None:
    llm, judge = ScriptedProvider({"": ["Paris."]}), ScriptedProvider({})
    collection = await session.get(RagCollection, kb["id"])
    assert collection is not None

    routed = await _run(session, kb, llm, judge, question="Capital of France?", route_threshold=1.1)
    query, rows = to_records(
        routed, query_id=uuid.uuid4(), collection=collection, llm=llm, judge=judge
    )
    assert query.route == "direct" and query.top_similarity == routed["top_similarity"]
    assert [row.node for row in rows] == ["route", "direct"]

    plain = await _run(session, kb, _llm("No idea."), judge, max_retries=0)
    query, _rows = to_records(
        plain, query_id=uuid.uuid4(), collection=collection, llm=llm, judge=judge
    )
    assert query.route is None and query.top_similarity is None  # no router: as before T26


async def test_ask_endpoint_accepts_a_route_threshold(
    api: AsyncClient, owner: dict[str, Any], kb: dict[str, Any]
) -> None:
    response = await api.post(
        f"{kb['base']}/ask",
        json={"question": "Who painted the Mona Lisa?", "route_threshold": 0.9},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["route"] == "direct"
    assert [s["node"] for s in body["steps"]] == ["route", "direct"]
    too_high = await api.post(
        f"{kb['base']}/ask",
        json={"question": "x", "route_threshold": 1.5},
        headers=owner["headers"],
    )
    assert too_high.status_code == 422


async def test_ask_endpoint_is_tenant_scoped(api: AsyncClient, kb: dict[str, Any]) -> None:
    stranger = await register(api, "eve@evil.com", org="Evil")
    response = await api.post(
        f"{kb['base']}/ask", json={"question": "refunds?"}, headers=stranger["headers"]
    )
    assert response.status_code == 404


def _contexts(*markers: str) -> list[Context]:
    return [
        Context(
            marker=m,
            chunk_id=f"chunk-{m}",
            document_id="doc",
            content="text",
            start_char=0,
            end_char=4,
            score=1.0,
        )
        for m in markers
    ]


def test_extract_citations_keeps_first_use_order_and_flags_unknown_markers() -> None:
    citations, invalid = extract_citations(
        "A [S2, S1]. B [S9]. C [ S1 ].", _contexts("S1", "S2", "S3")
    )
    assert [c["chunk_id"] for c in citations] == ["chunk-S2", "chunk-S1"]
    assert invalid == ["S9"]


def test_clean_query_and_verdict_parsing() -> None:
    assert clean_query('\n  "refund policy"  \nextra', "q") == "refund policy"
    assert clean_query("   ", "fallback question") == "fallback question"
    assert parse_groundedness('Sure: {"grounded": true}').grounded is True
    assert parse_groundedness("looks fine to me").grounded is False  # fail closed


def test_langgraph_stays_out_of_the_eval_engine() -> None:
    """ADR 0002: only the RAG pipeline may import LangGraph/LangChain.

    The eval engine (app/services) imports nothing from app.rag: RAG runs reach the pipeline
    through the `RagTarget` protocol. The worker, as composition root, may import the adapter
    (app.rag.target) to inject it, but never LangGraph or the pipeline module directly.
    """
    app_dir = Path(__file__).resolve().parents[1] / "app"
    framework = ("langgraph", "langchain", "langsmith", "app.rag.pipeline")
    rules: list[tuple[Path, tuple[str, ...]]] = [
        (path, (*framework, "app.rag", "app.agent")) for path in (app_dir / "services").glob("*.py")
    ]
    rules += [(app_dir / name, framework) for name in ("worker.py", "inline_queue.py")]
    offenders: list[str] = []
    for path, forbidden in rules:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            offenders += [f"{path.name}: {n}" for n in names if n.startswith(forbidden)]
    assert offenders == []
