"""Project-scoped RAG collections: document ingestion, hybrid search and retrieval evaluation.

Roles: viewers search and evaluate, members create collections and ingest/delete documents.
Embedding happens inside the request (small documents); a large-corpus version would enqueue
ingestion on the ARQ worker instead.
"""

import enum
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated, Any, Self

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import ProjectAccess, SessionDep, SettingsDep, not_found, require_project_role
from app.core.config import Settings
from app.models import RagChunk, RagCollection, RagDocument, RagQuery, RagTraceStep, Role
from app.observability.langfuse import LangfuseExporter, trace_scope
from app.providers import Provider, ProviderError, provider_for
from app.providers.factory import default_judge_model
from app.providers.traced import TracedProvider
from app.rag.chunking import ChunkingStrategy
from app.rag.metrics import dedupe, recall_at_k, reciprocal_rank
from app.rag.pipeline import MAX_RETRIES, RagPipeline, to_records
from app.rag.rerank import Reranker, build_reranker
from app.rag.store import (
    Candidates,
    DimensionMismatchError,
    EmbeddingModelMismatchError,
    content_hash,
    embedding_model,
    first_stage,
    ingest_document,
    load_chunks,
    rerank,
)

router = APIRouter(prefix="/projects/{project_id}/rag/collections", tags=["rag"])

ProjectViewer = Annotated[ProjectAccess, Depends(require_project_role(Role.VIEWER))]
ProjectMember = Annotated[ProjectAccess, Depends(require_project_role(Role.MEMBER))]

MAX_DOCUMENT_BYTES = 2 * 1024 * 1024


class CollectionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    chunking: ChunkingStrategy = ChunkingStrategy.RECURSIVE
    chunk_size: int = Field(default=800, ge=50, le=8000, description="Characters per chunk.")
    chunk_overlap: int = Field(default=0, ge=0, description="Only used by the fixed strategy.")

    @model_validator(mode="after")
    def _overlap_smaller_than_size(self) -> Self:
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("chunk_overlap must be smaller than chunk_size")
        return self


class CollectionOut(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    description: str
    chunking: ChunkingStrategy
    chunk_size: int
    chunk_overlap: int
    embedding_provider: str
    embedding_model: str
    dimensions: int | None
    created_at: datetime


class DocumentCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(min_length=1, max_length=MAX_DOCUMENT_BYTES)


class DocumentOut(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    collection_id: uuid.UUID
    title: str
    content_sha256: str
    chunk_count: int
    created_at: datetime


class ChunkOut(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    document_id: uuid.UUID
    position: int
    content: str
    start_char: int
    end_char: int


class SearchMode(enum.StrEnum):
    VECTOR = "vector"
    FULLTEXT = "fulltext"
    HYBRID = "hybrid"


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    k: int = Field(default=5, ge=1, le=50)
    mode: SearchMode = SearchMode.HYBRID
    rerank: bool = True
    candidates: int = Field(default=30, ge=1, le=200, description="First-stage results per list.")


class SearchHit(BaseModel):
    chunk: ChunkOut
    document_title: str
    score: float = Field(description="Rerank score if reranked, else the fused RRF score.")
    vector_rank: int | None
    fulltext_rank: int | None
    rerank_score: float | None


class LabeledQuery(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    relevant_document_ids: list[uuid.UUID] = Field(min_length=1)


class EvaluateRequest(BaseModel):
    cases: list[LabeledQuery] = Field(min_length=1, max_length=200)
    ks: list[int] = Field(default=[1, 3, 5, 10], min_length=1, max_length=10)
    candidates: int = Field(default=30, ge=1, le=200)

    @model_validator(mode="after")
    def _valid_ks(self) -> Self:
        if any(k < 1 or k > 50 for k in self.ks):
            raise ValueError("every k must be between 1 and 50")
        self.ks = sorted(set(self.ks))
        return self


class EvalMode(enum.StrEnum):
    VECTOR = "vector"
    FULLTEXT = "fulltext"
    HYBRID = "hybrid"
    HYBRID_RERANK = "hybrid_rerank"


class ModeMetrics(BaseModel):
    recall_at_k: dict[int, float]
    mrr: float


class CaseResult(BaseModel):
    query: str
    retrieved_document_ids: dict[EvalMode, list[uuid.UUID]]
    recall_at_k: dict[EvalMode, dict[int, float]]


class EvaluateOut(BaseModel):
    ks: list[int]
    modes: dict[EvalMode, ModeMetrics]
    cases: list[CaseResult]


@asynccontextmanager
async def _retrievers(settings: Settings) -> AsyncIterator[tuple[Provider, Reranker]]:
    """Embedder + reranker for one request; provider errors become 502 Bad Gateway."""
    embedder = provider_for("embedding", settings)
    reranker = build_reranker(settings)
    try:
        yield embedder, reranker
    except ProviderError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    except EmbeddingModelMismatchError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    finally:
        await embedder.aclose()
        await reranker.aclose()


async def _collection(
    session: AsyncSession, access: ProjectAccess, collection_id: uuid.UUID
) -> RagCollection:
    collection = await session.get(RagCollection, collection_id)
    if collection is None or collection.project_id != access.project.id:
        raise not_found("Collection")
    return collection


@router.post("", response_model=CollectionOut, status_code=status.HTTP_201_CREATED)
async def create_collection(
    body: CollectionCreate, access: ProjectMember, session: SessionDep, settings: SettingsDep
) -> RagCollection:
    """The collection pins the embedding model configured now (EMBEDDING_PROVIDER)."""
    embedder = provider_for("embedding", settings)
    await embedder.aclose()
    collection = RagCollection(
        project_id=access.project.id,
        name=body.name,
        description=body.description,
        chunking=body.chunking.value,
        chunk_size=body.chunk_size,
        chunk_overlap=body.chunk_overlap if body.chunking is ChunkingStrategy.FIXED else 0,
        embedding_provider=embedder.name,
        embedding_model=embedding_model(embedder),
    )
    session.add(collection)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Collection name taken") from exc
    await session.refresh(collection)
    return collection


@router.get("", response_model=list[CollectionOut])
async def list_collections(access: ProjectViewer, session: SessionDep) -> list[RagCollection]:
    result = await session.scalars(
        select(RagCollection)
        .where(RagCollection.project_id == access.project.id)
        .order_by(RagCollection.created_at, RagCollection.name)
    )
    return list(result)


@router.get("/{collection_id}", response_model=CollectionOut)
async def get_collection(
    collection_id: uuid.UUID, access: ProjectViewer, session: SessionDep
) -> RagCollection:
    return await _collection(session, access, collection_id)


async def _ingest(
    session: AsyncSession, collection: RagCollection, title: str, content: str, settings: Settings
) -> RagDocument:
    duplicate = await session.scalar(
        select(RagDocument.id).where(
            RagDocument.collection_id == collection.id,
            RagDocument.content_sha256 == content_hash(content),
        )
    )
    if duplicate is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail=f"Same content as document {duplicate}"
        )
    async with _retrievers(settings) as (embedder, _reranker):
        try:
            document = await ingest_document(session, collection, title, content, embedder)
        except DimensionMismatchError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    try:
        await session.commit()
    except IntegrityError as exc:  # a concurrent upload of the same content
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Duplicate document") from exc
    await session.refresh(document)
    return document


@router.post(
    "/{collection_id}/documents", response_model=DocumentOut, status_code=status.HTTP_201_CREATED
)
async def add_document(
    collection_id: uuid.UUID,
    body: DocumentCreate,
    access: ProjectMember,
    session: SessionDep,
    settings: SettingsDep,
) -> RagDocument:
    """Chunk and embed a text document (JSON body)."""
    collection = await _collection(session, access, collection_id)
    return await _ingest(session, collection, body.title, body.content, settings)


@router.post(
    "/{collection_id}/documents/upload",
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
    # The body is the raw file (not JSON), so we document it by hand for OpenAPI.
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "text/plain": {"schema": {"type": "string"}},
                "text/markdown": {"schema": {"type": "string"}},
            },
        }
    },
)
async def upload_document(
    collection_id: uuid.UUID,
    request: Request,
    access: ProjectMember,
    session: SessionDep,
    settings: SettingsDep,
    title: Annotated[str, Query(min_length=1, max_length=300)],
) -> RagDocument:
    """Upload a UTF-8 text or Markdown file as the raw request body."""
    collection = await _collection(session, access, collection_id)
    data = await request.body()
    if len(data) > MAX_DOCUMENT_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Document too large")
    try:
        content = data.decode("utf-8-sig")  # -sig drops a BOM some Windows editors add
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Document must be UTF-8 text"
        ) from exc
    if not content.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Document is empty")
    return await _ingest(session, collection, title, content, settings)


@router.get("/{collection_id}/documents", response_model=list[DocumentOut])
async def list_documents(
    collection_id: uuid.UUID, access: ProjectViewer, session: SessionDep
) -> list[RagDocument]:
    collection = await _collection(session, access, collection_id)
    result = await session.scalars(
        select(RagDocument)
        .where(RagDocument.collection_id == collection.id)
        .order_by(RagDocument.created_at, RagDocument.title)
    )
    return list(result)


async def _document(
    session: AsyncSession, collection: RagCollection, document_id: uuid.UUID
) -> RagDocument:
    document = await session.get(RagDocument, document_id)
    if document is None or document.collection_id != collection.id:
        raise not_found("Document")
    return document


@router.get("/{collection_id}/documents/{document_id}/chunks", response_model=list[ChunkOut])
async def list_chunks(
    collection_id: uuid.UUID, document_id: uuid.UUID, access: ProjectViewer, session: SessionDep
) -> list[RagChunk]:
    collection = await _collection(session, access, collection_id)
    document = await _document(session, collection, document_id)
    result = await session.scalars(
        select(RagChunk).where(RagChunk.document_id == document.id).order_by(RagChunk.position)
    )
    return list(result)


@router.delete("/{collection_id}/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    collection_id: uuid.UUID, document_id: uuid.UUID, access: ProjectMember, session: SessionDep
) -> None:
    """Delete a document; its chunks go with it (ON DELETE CASCADE)."""
    collection = await _collection(session, access, collection_id)
    await session.delete(await _document(session, collection, document_id))
    await session.commit()


def _ranks(ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    return {chunk_id: rank for rank, chunk_id in enumerate(ids, start=1)}


@router.post("/{collection_id}/search", response_model=list[SearchHit])
async def search(
    collection_id: uuid.UUID,
    body: SearchRequest,
    access: ProjectViewer,
    session: SessionDep,
    settings: SettingsDep,
) -> list[SearchHit]:
    """Vector and/or full-text retrieval, fused with RRF, optionally reranked by a cross-encoder."""
    collection = await _collection(session, access, collection_id)
    async with _retrievers(settings) as (embedder, reranker):
        found = await first_stage(
            session,
            collection,
            body.query,
            embedder,
            body.candidates,
            use_vector=body.mode is not SearchMode.FULLTEXT,
            use_fulltext=body.mode is not SearchMode.VECTOR,
        )
        # RRF over the active lists also scores single-list modes, so every hit has a score.
        ranked = found.hybrid()[: body.candidates]
        chunks = await load_chunks(session, [chunk_id for chunk_id, _ in ranked])
        rerank_scores: dict[uuid.UUID, float] = {}
        if body.rerank and ranked:
            ranked = await rerank(reranker, body.query, [i for i, _ in ranked], chunks)
            rerank_scores = dict(ranked)
    top = ranked[: body.k]
    rows = await session.execute(
        select(RagDocument.id, RagDocument.title).where(
            RagDocument.id.in_({chunks[i].document_id for i, _ in top})
        )
    )
    titles = {row.id: row.title for row in rows}
    vector_ranks, fulltext_ranks = _ranks(found.vector), _ranks(found.fulltext)
    return [
        SearchHit(
            chunk=ChunkOut.model_validate(chunks[chunk_id]),
            document_title=titles[chunks[chunk_id].document_id],
            score=score,
            vector_rank=vector_ranks.get(chunk_id),
            fulltext_rank=fulltext_ranks.get(chunk_id),
            rerank_score=rerank_scores.get(chunk_id),
        )
        for chunk_id, score in top
    ]


async def _rankings(
    session: AsyncSession,
    found: Candidates,
    query: str,
    reranker: Reranker,
    candidates: int,
) -> dict[EvalMode, list[uuid.UUID]]:
    """Distinct document ids, best first, for every evaluation mode of one query."""
    hybrid = [chunk_id for chunk_id, _ in found.hybrid()[:candidates]]
    chunks = await load_chunks(session, list({*found.vector, *found.fulltext}))
    reranked = [chunk_id for chunk_id, _ in await rerank(reranker, query, hybrid, chunks)]
    by_mode = {
        EvalMode.VECTOR: found.vector,
        EvalMode.FULLTEXT: found.fulltext,
        EvalMode.HYBRID: hybrid,
        EvalMode.HYBRID_RERANK: reranked,
    }
    return {
        mode: dedupe([chunks[chunk_id].document_id for chunk_id in ids])
        for mode, ids in by_mode.items()
    }


@router.post("/{collection_id}/evaluate", response_model=EvaluateOut)
async def evaluate(
    collection_id: uuid.UUID,
    body: EvaluateRequest,
    access: ProjectViewer,
    session: SessionDep,
    settings: SettingsDep,
) -> EvaluateOut:
    """Document-level recall@k and MRR of every retrieval mode on a labeled query set."""
    collection = await _collection(session, access, collection_id)
    known = set(
        await session.scalars(
            select(RagDocument.id).where(RagDocument.collection_id == collection.id)
        )
    )
    unknown = {d for case in body.cases for d in case.relevant_document_ids} - known
    if unknown:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Not documents of this collection: {sorted(map(str, unknown))}",
        )

    cases: list[CaseResult] = []
    reciprocal: dict[EvalMode, list[float]] = {mode: [] for mode in EvalMode}
    async with _retrievers(settings) as (embedder, reranker):
        for case in body.cases:
            found = await first_stage(session, collection, case.query, embedder, body.candidates)
            rankings = await _rankings(session, found, case.query, reranker, body.candidates)
            relevant = set(case.relevant_document_ids)
            for mode, docs in rankings.items():
                reciprocal[mode].append(reciprocal_rank(docs, relevant))
            cases.append(
                CaseResult(
                    query=case.query,
                    retrieved_document_ids={m: d[: max(body.ks)] for m, d in rankings.items()},
                    recall_at_k={
                        mode: {k: recall_at_k(docs, relevant, k) for k in body.ks}
                        for mode, docs in rankings.items()
                    },
                )
            )

    n = len(cases)
    modes = {
        mode: ModeMetrics(
            recall_at_k={k: sum(c.recall_at_k[mode][k] for c in cases) / n for k in body.ks},
            mrr=sum(reciprocal[mode]) / n,
        )
        for mode in EvalMode
    }
    return EvaluateOut(ks=body.ks, modes=modes, cases=cases)


# ------------------------------------------------------------------- RAG pipeline (LangGraph)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    k: int = Field(default=5, ge=1, le=20, description="Sources shown to the generator.")
    candidates: int = Field(default=30, ge=1, le=200, description="First-stage results per list.")
    max_retries: int = Field(default=MAX_RETRIES, ge=0, le=MAX_RETRIES)
    route_threshold: float | None = Field(
        default=None,
        ge=-1.0,
        le=1.0,
        description="Router: below this top cosine similarity the bare model answers, without "
        "grounding. Default: no router.",
    )


class CitationOut(BaseModel):
    marker: str
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    start_char: int
    end_char: int


class TraceStepOut(BaseModel):
    model_config = {"from_attributes": True}

    sequence: int
    attempt: int
    node: str
    started_at: datetime
    latency_ms: float
    input: dict[str, Any]
    output: dict[str, Any]
    input_tokens: int
    output_tokens: int
    cost_usd: float


class RagQueryOut(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    collection_id: uuid.UUID
    question: str
    search_query: str
    answer: str
    citations: list[CitationOut]
    grounded: bool
    verdict_reason: str
    attempts: int
    route: str | None = None
    top_similarity: float | None = None
    llm_provider: str
    llm_model: str
    judge_provider: str
    judge_model: str
    latency_ms: float
    input_tokens: int
    output_tokens: int
    cost_usd: float
    created_at: datetime
    steps: list[TraceStepOut]


async def _query_out(session: AsyncSession, query: RagQuery) -> RagQueryOut:
    steps = await session.scalars(
        select(RagTraceStep)
        .where(RagTraceStep.query_id == query.id)
        .order_by(RagTraceStep.sequence)
    )
    fields = {name: getattr(query, name) for name in RagQueryOut.model_fields if name != "steps"}
    return RagQueryOut(**fields, steps=[TraceStepOut.model_validate(s) for s in steps])


@router.post("/{collection_id}/ask", response_model=RagQueryOut)
async def ask(
    collection_id: uuid.UUID,
    body: AskRequest,
    access: ProjectViewer,
    session: SessionDep,
    settings: SettingsDep,
) -> RagQueryOut:
    """Answer a question with the LangGraph pipeline; the answer and per-node trace are stored.

    rewrite -> retrieve -> rerank -> generate (citing chunk ids) -> verify groundedness, retrying
    from rewrite while the answer is not grounded, at most `max_retries` (<= 2) times.
    """
    collection = await _collection(session, access, collection_id)
    query_id = uuid.uuid4()
    exporter = LangfuseExporter.from_settings(settings)
    llm: Provider = provider_for("llm", settings)
    judge: Provider = provider_for("judge", settings, model=default_judge_model(settings))
    if exporter is not None:  # optional copy of every model call to Langfuse
        llm, judge = TracedProvider(llm, exporter), TracedProvider(judge, exporter)
    try:
        async with _retrievers(settings) as (embedder, reranker):
            pipeline = RagPipeline(
                session=session,
                collection=collection,
                llm=llm,
                judge=judge,
                embedder=embedder,
                reranker=reranker,
                k=body.k,
                candidates=body.candidates,
                exporter=exporter,
            )
            with trace_scope("rag.ask", key=f"rag-query:{query_id}"):
                state = await pipeline.run(
                    body.question,
                    max_retries=body.max_retries,
                    route_threshold=body.route_threshold,
                )
    finally:
        await llm.aclose()
        await judge.aclose()
        if exporter is not None:
            await exporter.aclose()

    query, steps = to_records(state, query_id=query_id, collection=collection, llm=llm, judge=judge)
    session.add(query)
    await session.flush()  # the query row must exist before its steps reference it
    session.add_all(steps)
    await session.commit()
    await session.refresh(query)
    return await _query_out(session, query)


@router.get("/{collection_id}/queries/{query_id}", response_model=RagQueryOut)
async def get_query(
    collection_id: uuid.UUID, query_id: uuid.UUID, access: ProjectViewer, session: SessionDep
) -> RagQueryOut:
    """A stored pipeline answer with its per-node trace."""
    collection = await _collection(session, access, collection_id)
    query = await session.get(RagQuery, query_id)
    if query is None or query.collection_id != collection.id:
        raise not_found("Query")
    return await _query_out(session, query)
