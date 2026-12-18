"""RAG question answering as a LangGraph state machine.

    START -> rewrite -> retrieve -> rerank -> generate -> verify --grounded--> END
                ^                                           |
                +------------- not grounded (max 2) --------+

With a route threshold (T26), a router runs first:

    START -> route --kb--> rewrite -> ... (as above)
               |
               +--direct--> direct -> END   (the bare model, no grounding or verify)

The router embeds the question and compares the cosine similarity of the closest chunk with the
threshold: below it, the knowledge base does not cover the question, and forcing a grounded
answer would only produce "I don't know". It costs one embedding call and no LLM call.

LangGraph only orchestrates: every node body is our own code. Model calls go through our
provider layer (`Provider.generate`/`embed`), retrieval reuses T18's `first_stage`/`rerank`, and
no LangChain model wrapper is involved. The eval engine, stats and calibration never import this
module (see docs/adr/0002-langgraph-only-for-rag.md).

Each node is wrapped by `_traced`, which times it and appends one `Step` to the state. The state
key `steps` is declared with a *reducer* (`operator.add`): LangGraph concatenates the lists that
nodes return instead of overwriting them, so the final state holds the whole trace, which
`trace_rows` turns into Postgres rows. If Langfuse is configured, each step is also exported as a
span.
"""

import operator
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, Protocol, TypedDict, cast

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import RagCollection, RagQuery, RagTraceStep
from app.observability.langfuse import LangfuseExporter
from app.providers.base import Generation, Provider
from app.rag.rerank import Reranker
from app.rag.store import check_embedder, first_stage, load_chunks, rerank, top_similarity

MAX_RETRIES = 2  # hard cap: at most 1 + MAX_RETRIES passes through the graph
NODES_PER_PASS = 5
ROUTER_NODES = 1  # the router runs once, before the first pass

Route = Literal["kb", "direct"]

REWRITE_SYSTEM = (
    "You turn a user's question into a short search query for a document retriever. "
    "Keep the key terms, drop filler words. Reply with the query only, on one line."
)
GENERATE_SYSTEM = (
    "You answer questions using only the numbered sources given. After every sentence, cite the "
    "sources that support it with their markers, e.g. [S1] or [S1, S2]. If the sources do not "
    "contain the answer, say you do not know. Never use outside knowledge."
)
VERIFY_SYSTEM = (
    "You check whether an answer is grounded: every claim must be supported by the cited "
    'sources. Reply with JSON only: {"grounded": true|false, "reason": "<one sentence>"}.'
)
NO_SOURCES_ANSWER = "I don't know: no relevant sources were found in the collection."
DIRECT_REASON = "Routed to the bare model: the knowledge base does not cover the question."


class Context(TypedDict):
    """A retrieved chunk shown to the generator under a short marker such as "S1"."""

    marker: str
    chunk_id: str
    document_id: str
    content: str
    start_char: int
    end_char: int
    score: float


class Citation(TypedDict):
    marker: str
    chunk_id: str
    document_id: str
    start_char: int
    end_char: int


class Step(TypedDict):
    node: str
    attempt: int
    started_at: datetime
    latency_ms: float
    input: dict[str, Any]
    output: dict[str, Any]
    input_tokens: int
    output_tokens: int
    cost_usd: float


class RagState(TypedDict):
    question: str
    max_retries: int
    attempt: int
    search_query: str
    candidate_ids: list[str]
    contexts: list[Context]
    answer: str
    citations: list[Citation]
    invalid_markers: list[str]
    grounded: bool
    verdict_reason: str
    route_threshold: float | None  # None: no router, every question takes the grounded path
    route: Route | None
    top_similarity: float | None
    # Annotated[..., reducer]: updates are appended (old + new), not replaced.
    steps: Annotated[list[Step], operator.add]


@dataclass
class StepRecord:
    """What a node body reports for its trace step, besides its state update."""

    input: dict[str, Any]
    output: dict[str, Any]
    generations: list[Generation] = field(default_factory=list)


NodeBody = Callable[[RagState], Awaitable[tuple[dict[str, Any], StepRecord]]]


class Node(Protocol):
    # A Protocol, not Callable[...]: LangGraph may pass `state` by keyword, so the name matters.
    def __call__(self, state: RagState) -> Awaitable[dict[str, Any]]: ...


# ------------------------------------------------------------------------- prompts/parsing


def rewrite_prompt(question: str, previous_query: str, feedback: str) -> str:
    if not previous_query:
        return f"Question: {question}"
    return (
        f"Question: {question}\n"
        f"Previous query: {previous_query}\n"
        f"The answer built from it was rejected: {feedback}\n"
        "Write a different query that would find better sources."
    )


def clean_query(reply: str, fallback: str) -> str:
    """First non-empty line, without surrounding quotes; the question if the reply is empty."""
    for line in reply.splitlines():
        if line := line.strip().strip("\"'`").strip():
            return line[:500]
    return fallback


def generate_prompt(question: str, contexts: list[Context]) -> str:
    sources = "\n\n".join(f"[{c['marker']}] {c['content']}" for c in contexts)
    return f"Sources:\n{sources}\n\nQuestion: {question}"


# [S1] or [S1, S2]: markers stay short so real LLMs copy them reliably (UUIDs get mangled).
_CITATION = re.compile(r"\[\s*(S\d+(?:\s*,\s*S\d+)*)\s*\]")


def extract_citations(answer: str, contexts: list[Context]) -> tuple[list[Citation], list[str]]:
    """(valid citations in order of first use, markers that name no retrieved source)."""
    by_marker = {c["marker"]: c for c in contexts}
    citations: list[Citation] = []
    invalid: list[str] = []
    for group in _CITATION.findall(answer):
        for marker in (m.strip() for m in group.split(",")):
            context = by_marker.get(marker)
            if context is None:
                if marker not in invalid:
                    invalid.append(marker)
            elif all(c["marker"] != marker for c in citations):
                citations.append(
                    Citation(
                        marker=marker,
                        chunk_id=context["chunk_id"],
                        document_id=context["document_id"],
                        start_char=context["start_char"],
                        end_char=context["end_char"],
                    )
                )
    return citations, invalid


def verify_prompt(answer: str, cited: list[Context]) -> str:
    sources = "\n\n".join(f"[{c['marker']}] {c['content']}" for c in cited)
    return f"Cited sources:\n{sources}\n\nAnswer:\n{answer}"


class GroundednessVerdict(BaseModel):
    grounded: bool
    reason: str = ""


def parse_groundedness(reply: str) -> GroundednessVerdict:
    """The judge's JSON verdict; anything unparseable counts as not grounded (fail closed)."""
    start, end = reply.find("{"), reply.rfind("}")
    try:
        return GroundednessVerdict.model_validate_json(
            reply[start : end + 1] if 0 <= start < end else reply
        )
    except ValidationError:
        return GroundednessVerdict(grounded=False, reason=f"Unparseable verdict: {reply[:200]}")


def choose_route(top_similarity: float | None, threshold: float) -> Route:
    """The knowledge base covers the question when its closest chunk reaches the threshold.

    An empty collection (no similarity at all) covers nothing."""
    return "kb" if top_similarity is not None and top_similarity >= threshold else "direct"


def next_after_route(state: RagState) -> Route:
    return state["route"] or "kb"


def next_after_verify(state: RagState) -> Literal["retry", "done"]:
    """The conditional edge: retry while not grounded and retries remain."""
    if state["grounded"] or state["attempt"] > state["max_retries"]:
        return "done"
    return "retry"


# ------------------------------------------------------------------------------ the graph


@dataclass
class RagPipeline:
    session: AsyncSession
    collection: RagCollection
    llm: Provider
    judge: Provider
    embedder: Provider
    reranker: Reranker
    k: int = 5
    candidates: int = 30
    exporter: LangfuseExporter | None = None

    async def run(
        self,
        question: str,
        *,
        max_retries: int = MAX_RETRIES,
        route_threshold: float | None = None,
    ) -> RagState:
        graph = StateGraph(RagState)
        graph.add_node("rewrite", self._traced("rewrite", self._rewrite))
        graph.add_node("retrieve", self._traced("retrieve", self._retrieve))
        graph.add_node("rerank", self._traced("rerank", self._rerank))
        graph.add_node("generate", self._traced("generate", self._generate))
        graph.add_node("verify", self._traced("verify", self._verify))
        if route_threshold is None:
            graph.add_edge(START, "rewrite")
        else:
            graph.add_node("route", self._traced("route", self._route))
            graph.add_node("direct", self._traced("direct", self._direct))
            graph.add_edge(START, "route")
            graph.add_conditional_edges(
                "route", next_after_route, {"kb": "rewrite", "direct": "direct"}
            )
            graph.add_edge("direct", END)
        graph.add_edge("rewrite", "retrieve")
        graph.add_edge("retrieve", "rerank")
        graph.add_edge("rerank", "generate")
        graph.add_edge("generate", "verify")
        graph.add_conditional_edges("verify", next_after_verify, {"retry": "rewrite", "done": END})

        retries = max(0, min(max_retries, MAX_RETRIES))
        initial = RagState(
            question=question,
            max_retries=retries,
            attempt=0,
            search_query="",
            candidate_ids=[],
            contexts=[],
            answer="",
            citations=[],
            invalid_markers=[],
            grounded=False,
            verdict_reason="",
            route_threshold=route_threshold,
            route=None,
            top_similarity=None,
            steps=[],
        )
        # recursion_limit is LangGraph's own guard against runaway loops; ours is max_retries.
        limit = NODES_PER_PASS * (retries + 1) + ROUTER_NODES + 1
        final = await graph.compile().ainvoke(initial, config={"recursion_limit": limit})
        return cast(RagState, final)

    def _traced(self, name: str, body: NodeBody) -> Node:
        async def node(state: RagState) -> dict[str, Any]:
            started_at = datetime.now(UTC)
            clock = time.perf_counter()
            update, record = await body(state)
            latency_ms = (time.perf_counter() - clock) * 1000
            attempt = int(update.get("attempt", state["attempt"]))
            step = Step(
                node=name,
                attempt=attempt,
                started_at=started_at,
                latency_ms=latency_ms,
                input=record.input,
                output=record.output,
                input_tokens=sum(g.input_tokens for g in record.generations),
                output_tokens=sum(g.output_tokens for g in record.generations),
                cost_usd=sum(g.cost_usd for g in record.generations),
            )
            if self.exporter is not None:
                await self.exporter.span(
                    f"rag.{name}",
                    started_at=started_at,
                    input=record.input,
                    output=record.output,
                    metadata={"attempt": attempt},
                )
            return {**update, "steps": [step]}

        return node

    async def _route(self, state: RagState) -> tuple[dict[str, Any], StepRecord]:
        threshold = state["route_threshold"]
        assert threshold is not None  # the node exists only when a threshold is set
        check_embedder(self.collection, self.embedder)
        vector = (await self.embedder.embed([state["question"]])).vectors[0]
        similarity = await top_similarity(self.session, self.collection.id, vector)
        route = choose_route(similarity, threshold)
        return (
            {"route": route, "top_similarity": similarity},
            StepRecord(
                input={"question": state["question"], "threshold": threshold},
                output={"route": route, "top_similarity": similarity},
            ),
        )

    async def _direct(self, state: RagState) -> tuple[dict[str, Any], StepRecord]:
        """The question as is, to the bare model: what the "no RAG" target would answer."""
        generation = await self.llm.generate(state["question"], temperature=0.0)
        answer = generation.text.strip()
        return (
            {"attempt": 1, "answer": answer, "verdict_reason": DIRECT_REASON},
            StepRecord(
                input={"question": state["question"]},
                output={"answer": answer},
                generations=[generation],
            ),
        )

    async def _rewrite(self, state: RagState) -> tuple[dict[str, Any], StepRecord]:
        prompt = rewrite_prompt(state["question"], state["search_query"], state["verdict_reason"])
        generation = await self.llm.generate(
            prompt, system=REWRITE_SYSTEM, temperature=0.0, max_tokens=64
        )
        query = clean_query(generation.text, state["question"])
        return (
            {"attempt": state["attempt"] + 1, "search_query": query},
            StepRecord(
                input={"question": state["question"], "previous_query": state["search_query"]},
                output={"search_query": query},
                generations=[generation],
            ),
        )

    async def _retrieve(self, state: RagState) -> tuple[dict[str, Any], StepRecord]:
        found = await first_stage(
            self.session, self.collection, state["search_query"], self.embedder, self.candidates
        )
        ids = [str(chunk_id) for chunk_id, _ in found.hybrid()[: self.candidates]]
        return (
            {"candidate_ids": ids},
            StepRecord(
                input={"search_query": state["search_query"], "candidates": self.candidates},
                output={
                    "vector_hits": len(found.vector),
                    "fulltext_hits": len(found.fulltext),
                    "candidate_ids": ids,
                },
            ),
        )

    async def _rerank(self, state: RagState) -> tuple[dict[str, Any], StepRecord]:
        ids = [uuid.UUID(i) for i in state["candidate_ids"]]
        chunks = await load_chunks(self.session, ids)
        # The cross-encoder scores against the user's question: it is what the answer must serve.
        ranked = await rerank(self.reranker, state["question"], ids, chunks) if ids else []
        contexts = [
            Context(
                marker=f"S{position}",
                chunk_id=str(chunk_id),
                document_id=str(chunks[chunk_id].document_id),
                content=chunks[chunk_id].content,
                start_char=chunks[chunk_id].start_char,
                end_char=chunks[chunk_id].end_char,
                score=score,
            )
            for position, (chunk_id, score) in enumerate(ranked[: self.k], start=1)
        ]
        return (
            {"contexts": contexts},
            StepRecord(
                input={"question": state["question"], "candidates": len(ids), "k": self.k},
                output={
                    "contexts": [
                        {"marker": c["marker"], "chunk_id": c["chunk_id"], "score": c["score"]}
                        for c in contexts
                    ]
                },
            ),
        )

    async def _generate(self, state: RagState) -> tuple[dict[str, Any], StepRecord]:
        contexts = state["contexts"]
        generations: list[Generation] = []
        if contexts:
            generation = await self.llm.generate(
                generate_prompt(state["question"], contexts),
                system=GENERATE_SYSTEM,
                temperature=0.0,
            )
            generations.append(generation)
            answer = generation.text.strip()
        else:
            answer = NO_SOURCES_ANSWER  # nothing to ground on: skip the model call
        citations, invalid = extract_citations(answer, contexts)
        return (
            {"answer": answer, "citations": citations, "invalid_markers": invalid},
            StepRecord(
                input={"question": state["question"], "sources": [c["marker"] for c in contexts]},
                output={
                    "answer": answer,
                    "cited_chunk_ids": [c["chunk_id"] for c in citations],
                    "invalid_markers": invalid,
                },
                generations=generations,
            ),
        )

    async def _verify(self, state: RagState) -> tuple[dict[str, Any], StepRecord]:
        cited_markers = {c["marker"] for c in state["citations"]}
        cited = [c for c in state["contexts"] if c["marker"] in cited_markers]
        generations: list[Generation] = []
        if not cited:
            # Deterministic pre-check: an answer citing nothing cannot be grounded.
            verdict = GroundednessVerdict(
                grounded=False, reason="The answer cites none of the retrieved sources."
            )
        else:
            generation = await self.judge.generate(
                verify_prompt(state["answer"], cited), system=VERIFY_SYSTEM, temperature=0.0
            )
            generations.append(generation)
            verdict = parse_groundedness(generation.text)
        if verdict.grounded and state["invalid_markers"]:
            verdict = GroundednessVerdict(
                grounded=False,
                reason=f"The answer cites unknown sources: {', '.join(state['invalid_markers'])}",
            )
        return (
            {"grounded": verdict.grounded, "verdict_reason": verdict.reason},
            StepRecord(
                input={"answer": state["answer"], "cited_markers": sorted(cited_markers)},
                output={"grounded": verdict.grounded, "reason": verdict.reason},
                generations=generations,
            ),
        )


def to_records(
    state: RagState,
    *,
    query_id: uuid.UUID,
    collection: RagCollection,
    llm: Provider,
    judge: Provider,
) -> tuple[RagQuery, list[RagTraceStep]]:
    """Our own trace: the query row and one row per executed node, in execution order."""
    steps = state["steps"]
    query = RagQuery(
        id=query_id,
        collection_id=collection.id,
        question=state["question"],
        search_query=state["search_query"],
        answer=state["answer"],
        citations=[dict(c) for c in state["citations"]],
        grounded=state["grounded"],
        verdict_reason=state["verdict_reason"],
        attempts=state["attempt"],
        route=state["route"],
        top_similarity=state["top_similarity"],
        llm_provider=llm.name,
        llm_model=llm.model,
        judge_provider=judge.name,
        judge_model=judge.model,
        latency_ms=sum(s["latency_ms"] for s in steps),
        input_tokens=sum(s["input_tokens"] for s in steps),
        output_tokens=sum(s["output_tokens"] for s in steps),
        cost_usd=sum(s["cost_usd"] for s in steps),
    )
    rows = [
        RagTraceStep(
            query_id=query_id,
            sequence=sequence,
            attempt=step["attempt"],
            node=step["node"],
            started_at=step["started_at"],
            latency_ms=step["latency_ms"],
            input=step["input"],
            output=step["output"],
            input_tokens=step["input_tokens"],
            output_tokens=step["output_tokens"],
            cost_usd=step["cost_usd"],
        )
        for sequence, step in enumerate(steps)
    ]
    return query, rows
