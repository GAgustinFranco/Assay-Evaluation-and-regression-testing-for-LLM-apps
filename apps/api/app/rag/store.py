"""Database side of RAG: ingest documents and run the two first-stage retrievers.

On Postgres, both retrievers run in SQL: pgvector's `<=>` (cosine distance, through a per-dimension
HNSW index, see `ann`) and full-text search
over the generated `content_tsv` column. On SQLite (tests) the same functions fall back to exact
cosine (numpy) and BM25 in Python, so tests stay offline while exercising the same pipeline.
"""

import hashlib
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from sqlalchemy import Uuid, bindparam, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import RagChunk, RagCollection, RagDocument
from app.providers.base import Provider
from app.rag import ann
from app.rag.chunking import ChunkingStrategy, chunk_document
from app.rag.fusion import reciprocal_rank_fusion
from app.rag.lexical import bm25_scores, tokenize
from app.rag.rerank import Reranker

EMBED_BATCH_SIZE = 32


class DimensionMismatchError(ValueError):
    """The embedder returned vectors of a different size than the collection already holds."""


class EmbeddingModelMismatchError(ValueError):
    """The configured embedding model is not the one the collection was embedded with."""


def embedding_model(embedder: Provider) -> str:
    """Remote providers keep a separate `embed_model`; the fake one embeds with `model`."""
    model: str = getattr(embedder, "embed_model", embedder.model)
    return model


def check_embedder(collection: RagCollection, embedder: Provider) -> None:
    """Vectors from different models live in different spaces: never mix them."""
    current = (embedder.name, embedding_model(embedder))
    if current != (collection.embedding_provider, collection.embedding_model):
        raise EmbeddingModelMismatchError(
            f"collection is embedded with {collection.embedding_provider}/"
            f"{collection.embedding_model}, but the embedder is {current[0]}/{current[1]}"
        )


async def embed_texts(embedder: Provider, texts: Sequence[str]) -> list[list[float]]:
    vectors: list[list[float]] = []
    for start in range(0, len(texts), EMBED_BATCH_SIZE):
        result = await embedder.embed(texts[start : start + EMBED_BATCH_SIZE])
        vectors.extend(result.vectors)
    return vectors


def content_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


async def ingest_document(
    session: AsyncSession,
    collection: RagCollection,
    title: str,
    content: str,
    embedder: Provider,
) -> RagDocument:
    """Chunk, embed and stage a document with its chunks (the caller commits)."""
    check_embedder(collection, embedder)
    chunks = chunk_document(
        content,
        ChunkingStrategy(collection.chunking),
        collection.chunk_size,
        collection.chunk_overlap,
    )
    vectors = await embed_texts(embedder, [chunk.text for chunk in chunks])
    sizes = {len(v) for v in vectors}
    if collection.dimensions is not None:
        sizes.add(collection.dimensions)
    if len(sizes) > 1:
        raise DimensionMismatchError(f"embedding sizes {sorted(sizes)} do not match")
    if vectors:
        collection.dimensions = len(vectors[0])
        if _is_postgres(session):
            await ann.ensure_index(session, collection.dimensions)

    document = RagDocument(
        id=uuid.uuid4(),
        collection_id=collection.id,
        title=title,
        content=content,
        content_sha256=content_hash(content),
        chunk_count=len(chunks),
    )
    session.add(document)
    await session.flush()  # the document row must exist before its chunks reference it
    session.add_all(
        RagChunk(
            document_id=document.id,
            collection_id=collection.id,
            position=position,
            content=chunk.text,
            start_char=chunk.start,
            end_char=chunk.end,
            embedding=vector,
        )
        for position, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True))
    )
    return document


def _is_postgres(session: AsyncSession) -> bool:
    return session.get_bind().dialect.name == "postgresql"


async def _pg_nearest(
    session: AsyncSession, collection_id: uuid.UUID, query_vector: list[float], limit: int
) -> list[tuple[uuid.UUID, float]]:
    """(chunk id, cosine distance), best first, through the HNSW index of the vector's size."""
    await ann.configure_search(session, limit)
    result = await session.execute(
        ann.nearest_sql(len(query_vector)),
        {"query": query_vector, "collection_id": collection_id, "limit": limit},
    )
    return [(row[0], float(row[1])) for row in result]


def _cosine_similarities(embeddings: Sequence[list[float]], query_vector: list[float]) -> Any:
    matrix = np.array(embeddings, dtype=float)
    query = np.array(query_vector, dtype=float)
    norms = np.linalg.norm(matrix, axis=1) * (np.linalg.norm(query) or 1.0)
    return matrix @ query / np.where(norms == 0, 1.0, norms)


async def vector_search(
    session: AsyncSession, collection_id: uuid.UUID, query_vector: list[float], limit: int
) -> list[uuid.UUID]:
    """Chunk ids by cosine similarity to the query vector, best first.

    Approximate (HNSW) on Postgres, exact (numpy) elsewhere.
    """
    if _is_postgres(session):
        nearest = await _pg_nearest(session, collection_id, query_vector, limit)
        return [chunk_id for chunk_id, _ in nearest]

    rows = (
        await session.execute(
            select(RagChunk.id, RagChunk.embedding).where(RagChunk.collection_id == collection_id)
        )
    ).all()
    if not rows:
        return []
    similarity = _cosine_similarities([row.embedding for row in rows], query_vector)
    order = np.argsort(-similarity, kind="stable")[:limit]
    return [rows[i].id for i in order]


async def top_similarity(
    session: AsyncSession, collection_id: uuid.UUID, query_vector: list[float]
) -> float | None:
    """Cosine similarity of the closest chunk to the query vector; None for an empty collection.

    The RAG router's signal: how close the knowledge base gets to the question at all.
    """
    if _is_postgres(session):
        nearest = await _pg_nearest(session, collection_id, query_vector, 1)
        return 1.0 - nearest[0][1] if nearest else None  # cosine distance = 1 - similarity

    embeddings = list(
        await session.scalars(
            select(RagChunk.embedding).where(RagChunk.collection_id == collection_id)
        )
    )
    if not embeddings:
        return None
    return float(np.max(_cosine_similarities(embeddings, query_vector)))


# OR of the query terms, ranked by cover density; english config stems "refunds" -> "refund".
_PG_FULLTEXT = text(
    "SELECT id FROM rag_chunks, to_tsquery('english', :terms) AS query "
    "WHERE collection_id = :collection_id AND content_tsv @@ query "
    "ORDER BY ts_rank_cd(content_tsv, query) DESC, id LIMIT :limit"
).bindparams(bindparam("collection_id", type_=Uuid()))


async def fulltext_search(
    session: AsyncSession, collection_id: uuid.UUID, query: str, limit: int
) -> list[uuid.UUID]:
    """Chunk ids matching any query keyword, best first."""
    terms = tokenize(query)
    if not terms:
        return []
    if _is_postgres(session):
        result = await session.execute(
            _PG_FULLTEXT,
            {
                "terms": " | ".join(dict.fromkeys(terms)),
                "collection_id": collection_id,
                "limit": limit,
            },
        )
        return [row[0] for row in result]

    rows = (
        await session.execute(
            select(RagChunk.id, RagChunk.content).where(RagChunk.collection_id == collection_id)
        )
    ).all()
    scores = bm25_scores(terms, [tokenize(row.content) for row in rows])
    ranked = sorted(
        ((score, row.id) for score, row in zip(scores, rows, strict=True) if score > 0),
        key=lambda pair: pair[0],
        reverse=True,
    )
    return [chunk_id for _, chunk_id in ranked[:limit]]


@dataclass
class Candidates:
    """First-stage results for one query: what every retrieval mode is computed from."""

    vector: list[uuid.UUID] = field(default_factory=list)
    fulltext: list[uuid.UUID] = field(default_factory=list)

    def hybrid(self) -> list[tuple[uuid.UUID, float]]:
        return reciprocal_rank_fusion([self.vector, self.fulltext])


async def first_stage(
    session: AsyncSession,
    collection: RagCollection,
    query: str,
    embedder: Provider,
    limit: int,
    *,
    use_vector: bool = True,
    use_fulltext: bool = True,
) -> Candidates:
    candidates = Candidates()
    if use_vector:
        check_embedder(collection, embedder)
        query_vector = (await embedder.embed([query])).vectors[0]
        candidates.vector = await vector_search(session, collection.id, query_vector, limit)
    if use_fulltext:
        candidates.fulltext = await fulltext_search(session, collection.id, query, limit)
    return candidates


async def load_chunks(session: AsyncSession, ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, RagChunk]:
    if not ids:
        return {}
    chunks = await session.scalars(select(RagChunk).where(RagChunk.id.in_(ids)))
    return {chunk.id: chunk for chunk in chunks}


async def rerank(
    reranker: Reranker, query: str, ids: Sequence[uuid.UUID], chunks: dict[uuid.UUID, RagChunk]
) -> list[tuple[uuid.UUID, float]]:
    """(chunk id, cross-encoder score), best first; ties keep the first-stage order."""
    scores = await reranker.score(query, [chunks[i].content for i in ids])
    return sorted(zip(ids, scores, strict=True), key=lambda pair: pair[1], reverse=True)
