"""HNSW index helpers: DDL and query shape, creation logic, and (opt-in) a real Postgres check.

The Postgres test runs only when ASSAY_TEST_PG_URL points at a pgvector database, e.g.
postgresql+asyncpg://assay:assay@localhost:5432/assay. It works in a rolled-back transaction
on a temporary table, so it never touches real data.
"""

import os
import random
import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.rag import ann


def test_index_kind_switches_to_halfvec_and_then_gives_up() -> None:
    assert ann.index_kind(768) == "vector"
    assert ann.index_kind(2000) == "vector"
    assert ann.index_kind(3072) == "halfvec"  # gemini-embedding-001's default size
    assert ann.index_kind(4000) == "halfvec"
    assert ann.index_kind(4001) is None


@pytest.mark.parametrize("bad", [0, -3, True, "768", 7.5])
def test_dimensions_must_be_positive_ints(bad: Any) -> None:
    with pytest.raises(ValueError):
        ann.index_name(bad)


def test_create_index_sql_is_partial_per_dimension() -> None:
    assert ann.create_index_sql(768) == (
        "CREATE INDEX IF NOT EXISTS ix_rag_chunks_embedding_hnsw_768 ON rag_chunks "
        "USING hnsw ((embedding::vector(768)) vector_cosine_ops) "
        "WHERE vector_dims(embedding) = 768"
    )
    assert "halfvec_cosine_ops" in (ann.create_index_sql(3072) or "")
    assert ann.create_index_sql(5000) is None


def _compiled(dimensions: int) -> str:
    pg = postgresql.dialect()  # type: ignore[no-untyped-call]
    return str(ann.nearest_sql(dimensions).compile(dialect=pg))


def test_nearest_sql_repeats_the_index_expression_and_predicate() -> None:
    sql = _compiled(768)
    expression = "embedding::vector(768) <=> CAST(%(query)s AS vector)::vector(768)"
    assert f"ORDER BY {expression} LIMIT" in sql  # distance alone: no tie-breaker
    assert "AND vector_dims(embedding) = 768" in sql
    assert "::halfvec(3072)" in _compiled(3072)


def test_nearest_sql_falls_back_to_exact_scan_for_huge_vectors() -> None:
    sql = _compiled(5000)
    assert "ORDER BY embedding <=> CAST(%(query)s AS vector) LIMIT" in sql
    assert "vector_dims" not in sql


class _RecordingSession:
    """Answers `to_regclass` checks from a script and records every statement."""

    def __init__(self, exists: list[bool]) -> None:
        self.exists = exists
        self.statements: list[str] = []

    async def scalar(self, statement: Any, _params: Any = None) -> bool:
        self.statements.append(str(statement))
        return self.exists.pop(0)

    async def execute(self, statement: Any, _params: Any = None) -> None:
        self.statements.append(str(statement))


async def _ensure(session: _RecordingSession, dimensions: int) -> bool:
    return await ann.ensure_index(session, dimensions)  # type: ignore[arg-type]


async def test_ensure_index_locks_then_creates_when_missing() -> None:
    session = _RecordingSession(exists=[False, False])
    assert await _ensure(session, 768)
    assert "pg_advisory_xact_lock" in session.statements[1]
    assert session.statements[-1] == ann.create_index_sql(768)


async def test_ensure_index_skips_existing_or_raced_or_unindexable() -> None:
    present = _RecordingSession(exists=[True])
    assert not await _ensure(present, 768)
    assert len(present.statements) == 1

    raced = _RecordingSession(exists=[False, True])  # another ingestion created it meanwhile
    assert not await _ensure(raced, 768)
    assert not any("CREATE INDEX" in s for s in raced.statements)

    huge = _RecordingSession(exists=[])
    assert not await _ensure(huge, 5000)
    assert huge.statements == []


PG_URL = os.environ.get("ASSAY_TEST_PG_URL")


@pytest.mark.skipif(not PG_URL, reason="set ASSAY_TEST_PG_URL to run against pgvector")
async def test_postgres_uses_the_hnsw_index_and_finds_the_true_neighbours() -> None:
    assert PG_URL is not None
    engine = create_async_engine(PG_URL)
    rng = random.Random(7)
    dims = 8
    collection = uuid.uuid4()
    rows = [
        {"id": uuid.uuid4(), "c": collection, "e": str([rng.gauss(0, 1) for _ in range(dims)])}
        for _ in range(500)
    ]
    try:
        async with engine.connect() as connection:
            session = AsyncSession(bind=connection)
            # A temporary table shadows the real one (pg_temp comes first in the search path).
            await session.execute(
                text("CREATE TEMP TABLE rag_chunks (id uuid, collection_id uuid, embedding vector)")
            )
            await session.execute(
                text("INSERT INTO rag_chunks VALUES (:id, :c, CAST(:e AS vector))"), rows
            )
            assert await ann.ensure_index(session, dims)
            assert not await ann.ensure_index(session, dims)  # idempotent

            query = [rng.gauss(0, 1) for _ in range(dims)]
            params = {"query": query, "collection_id": collection, "limit": 5}
            await ann.configure_search(session, 5)
            await session.execute(text("SET LOCAL enable_seqscan = off"))
            plan = "\n".join(
                row[0]
                for row in await session.execute(
                    text("EXPLAIN " + ann.nearest_sql(dims).text),
                    {**params, "query": str(query)},  # untyped text: pass pgvector's literal
                )
            )
            assert ann.index_name(dims) in plan

            found = [row[0] for row in await session.execute(ann.nearest_sql(dims), params)]
            exact = await session.execute(
                text("SELECT id FROM rag_chunks ORDER BY embedding <=> CAST(:q AS vector) LIMIT 5"),
                {"q": str(query)},
            )
            assert found == [row[0] for row in exact]  # tiny corpus: recall is perfect
            await connection.rollback()
    finally:
        await engine.dispose()
