"""Approximate nearest-neighbour (HNSW) indexes for `rag_chunks.embedding` on Postgres.

The column has no fixed dimension (one table serves every embedding model), but pgvector can
only index vectors of a known size. So there is one partial expression index per dimension:

    CREATE INDEX ix_rag_chunks_embedding_hnsw_768 ON rag_chunks
    USING hnsw ((embedding::vector(768)) vector_cosine_ops) WHERE vector_dims(embedding) = 768

A query uses it only when it repeats the same expression and predicate, which `nearest_sql`
builds. Models of the same size share one graph; the `collection_id` filter is applied while
scanning (pgvector >= 0.8 iterative scans keep returning rows until `limit` are found).
HNSW indexes `vector` up to 2000 dimensions and `halfvec` (16-bit floats) up to 4000; larger
embeddings fall back to the exact scan.
"""

from typing import Literal

from sqlalchemy import TextClause, Uuid, bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.rag.vector import Vector

IndexKind = Literal["vector", "halfvec"]

MAX_VECTOR_DIMS = 2000
MAX_HALFVEC_DIMS = 4000
# Candidates the graph search keeps (pgvector default 40); it must be >= the rows asked for.
MIN_EF_SEARCH = 40


def _checked(dimensions: int) -> int:
    # Dimensions are interpolated into SQL (DDL and casts take no bind parameters): ints only.
    if isinstance(dimensions, bool) or not isinstance(dimensions, int) or dimensions < 1:
        raise ValueError(f"invalid embedding dimension: {dimensions!r}")
    return dimensions


def index_kind(dimensions: int) -> IndexKind | None:
    """Which pgvector type the HNSW index casts to; None when no index can hold this size."""
    dimensions = _checked(dimensions)
    if dimensions <= MAX_VECTOR_DIMS:
        return "vector"
    if dimensions <= MAX_HALFVEC_DIMS:
        return "halfvec"
    return None


def index_name(dimensions: int) -> str:
    return f"ix_rag_chunks_embedding_hnsw_{_checked(dimensions)}"


def create_index_sql(dimensions: int) -> str | None:
    """Idempotent DDL for the index of one dimension; None when the size cannot be indexed."""
    kind = index_kind(dimensions)
    if kind is None:
        return None
    return (
        f"CREATE INDEX IF NOT EXISTS {index_name(dimensions)} ON rag_chunks "
        f"USING hnsw ((embedding::{kind}({dimensions})) {kind}_cosine_ops) "
        f"WHERE vector_dims(embedding) = {dimensions}"
    )


def nearest_sql(dimensions: int) -> TextClause:
    """(id, cosine distance) of the closest chunks of a collection, best first.

    Parameters: `query` (the vector), `collection_id`, `limit`. Ordering by the distance alone
    (no tie-breaker) is what lets Postgres walk the index instead of sorting every row.
    """
    kind = index_kind(dimensions)
    if kind is None:
        distance = "embedding <=> CAST(:query AS vector)"
        dims_filter = ""
    else:
        distance = (
            f"embedding::{kind}({dimensions}) <=> CAST(:query AS vector)::{kind}({dimensions})"
        )
        dims_filter = f" AND vector_dims(embedding) = {dimensions}"
    return text(
        f"SELECT id, {distance} AS distance FROM rag_chunks "
        f"WHERE collection_id = :collection_id{dims_filter} "
        f"ORDER BY {distance} LIMIT :limit"
    ).bindparams(bindparam("collection_id", type_=Uuid()), bindparam("query", type_=Vector()))


async def configure_search(session: AsyncSession, limit: int) -> None:
    """Transaction-local search settings: a wide enough beam, and iterative scans for filters."""
    await session.execute(
        text(
            "SELECT set_config('hnsw.ef_search', :ef_search, true), "
            "set_config('hnsw.iterative_scan', 'strict_order', true)"
        ),
        {"ef_search": str(max(MIN_EF_SEARCH, limit))},
    )


async def ensure_index(session: AsyncSession, dimensions: int) -> bool:
    """Create the HNSW index for this dimension if missing. True when one was created.

    Runs inside the caller's transaction. The advisory lock serialises concurrent first
    ingestions of a new size, since `IF NOT EXISTS` alone can still race.
    """
    ddl = create_index_sql(dimensions)
    if ddl is None:
        return False
    name = index_name(dimensions)
    exists = text("SELECT to_regclass(:name) IS NOT NULL")
    if await session.scalar(exists, {"name": name}):
        return False
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtext('rag_chunks_hnsw'))"))
    if await session.scalar(exists, {"name": name}):
        return False
    await session.execute(text(ddl))
    return True
