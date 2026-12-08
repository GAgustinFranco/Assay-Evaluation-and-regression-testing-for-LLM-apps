"""RAG building blocks: chunking, BM25, RRF, metrics, rerankers and the vector column type."""

import json
from typing import Any

import httpx
import pytest
from sqlalchemy import Float, bindparam, cast, select
from sqlalchemy.dialects import postgresql, sqlite

from app.core.config import Settings
from app.models import RagChunk
from app.providers.http import HttpTransport, RetryPolicy
from app.rag.chunking import ChunkingStrategy, chunk_document, fixed_chunks, recursive_chunks
from app.rag.fusion import reciprocal_rank_fusion
from app.rag.lexical import bm25_scores, tokenize
from app.rag.metrics import dedupe, recall_at_k, reciprocal_rank
from app.rag.rerank import FakeReranker, TeiReranker, build_reranker
from app.rag.vector import Vector

DOC = (
    "Refunds are issued within 14 days. Contact support to start one.\n\n"
    "Shipping takes 3 to 5 business days. Express shipping is available.\n\n"
    "Passwords can be reset from the login page."
)


def test_fixed_chunks_overlap_and_offsets() -> None:
    chunks = fixed_chunks("abcdefghij", chunk_size=4, chunk_overlap=1)
    assert [c.text for c in chunks] == ["abcd", "defg", "ghij"]
    assert [(c.start, c.end) for c in chunks] == [(0, 4), (3, 7), (6, 10)]


def test_fixed_chunks_strip_whitespace_and_validate() -> None:
    chunks = fixed_chunks("  ab  cd  ", chunk_size=5)
    assert [(c.text, c.start, c.end) for c in chunks] == [("ab", 2, 4), ("cd", 6, 8)]
    with pytest.raises(ValueError):
        fixed_chunks("abc", chunk_size=3, chunk_overlap=3)


def test_recursive_chunks_follow_paragraphs_and_keep_offsets() -> None:
    chunks = recursive_chunks(DOC, chunk_size=80)
    assert [c.text.split()[0] for c in chunks] == ["Refunds", "Shipping", "Passwords"]
    for chunk in chunks:
        assert DOC[chunk.start : chunk.end] == chunk.text
        assert len(chunk.text) <= 80


def test_recursive_chunks_merge_small_pieces_and_split_long_ones() -> None:
    # Everything fits: one chunk, not one per paragraph.
    assert [c.text for c in recursive_chunks(DOC, chunk_size=1000)] == [DOC]
    # A long paragraph falls back to sentences, then words, then hard cuts.
    sentences = recursive_chunks("One two. Three four. Five six.", chunk_size=12)
    assert [c.text for c in sentences] == ["One two.", "Three four.", "Five six."]
    assert [c.text for c in recursive_chunks("x" * 25, chunk_size=10)] == ["x" * 10] * 2 + ["x" * 5]
    assert recursive_chunks("   ", chunk_size=10) == []


def test_chunk_document_dispatches_on_strategy() -> None:
    assert chunk_document(DOC, ChunkingStrategy.FIXED, 50, 10) == fixed_chunks(DOC, 50, 10)
    assert chunk_document(DOC, ChunkingStrategy.RECURSIVE, 50) == recursive_chunks(DOC, 50)


def test_tokenize_and_bm25_prefer_rare_matching_terms() -> None:
    assert tokenize("What is the Refund policy?") == ["refund", "policy"]
    docs = [tokenize(t) for t in ["refund policy refund", "shipping policy", "password reset"]]
    scores = bm25_scores(tokenize("refund policy"), docs)
    assert scores[0] > scores[1] > scores[2] == 0.0
    assert bm25_scores(["x"], []) == []


def test_rrf_rewards_agreement_between_lists() -> None:
    fused = reciprocal_rank_fusion([["a", "b", "c"], ["b", "d"]], k=60)
    assert [item for item, _ in fused] == ["b", "a", "d", "c"]
    assert fused[0][1] == pytest.approx(1 / 62 + 1 / 61)
    # Ties keep first-seen order.
    assert [i for i, _ in reciprocal_rank_fusion([["x"], ["y"]])] == ["x", "y"]


def test_recall_and_reciprocal_rank() -> None:
    retrieved = dedupe(["d2", "d2", "d1", "d3"])
    assert retrieved == ["d2", "d1", "d3"]
    assert recall_at_k(retrieved, {"d1", "d4"}, 1) == 0.0
    assert recall_at_k(retrieved, {"d1", "d4"}, 2) == 0.5
    assert reciprocal_rank(retrieved, {"d1"}) == 0.5
    assert reciprocal_rank(retrieved, {"d9"}) == 0.0
    with pytest.raises(ValueError):
        recall_at_k(retrieved, set(), 1)


async def test_fake_reranker_scores_term_coverage_and_order() -> None:
    reranker = FakeReranker()
    scores = await reranker.score(
        "refund policy",
        ["our refund policy is simple", "policy on refunds", "shipping times", "policy refund"],
    )
    assert scores[0] == pytest.approx(1.5)  # all terms + the bigram in order
    assert scores[3] == pytest.approx(1.0)  # all terms, wrong order
    assert scores[1] == pytest.approx(0.5)
    assert scores[2] == 0.0
    assert await reranker.score("the", ["anything"]) == [0.0]


async def test_tei_reranker_maps_scores_back_to_input_order() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(200, json=[{"index": 1, "score": 0.9}, {"index": 0, "score": 0.1}])

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://tei")
    reranker = TeiReranker(HttpTransport("tei", client, policy=RetryPolicy(max_attempts=1)))
    assert await reranker.score("q", ["a", "b"]) == [0.1, 0.9]
    assert seen == {"query": "q", "texts": ["a", "b"], "truncate": True}
    assert await reranker.score("q", []) == []
    await reranker.aclose()


def test_build_reranker_from_settings() -> None:
    assert build_reranker(Settings(_env_file=None)).name == "fake"
    assert build_reranker(Settings(_env_file=None, reranker_provider="tei")).name == "tei"


def test_vector_type_uses_pgvector_text_on_postgres_and_json_elsewhere() -> None:
    vector = Vector()
    pg, lite = postgresql.dialect(), sqlite.dialect()  # type: ignore[no-untyped-call]
    assert vector.process_bind_param([1, 0.5], pg) == "[1.0,0.5]"
    assert vector.process_bind_param([1, 0.5], lite) == [1.0, 0.5]
    assert vector.process_result_value("[1,0.5]", pg) == [1.0, 0.5]
    assert vector.process_result_value(None, pg) is None
    assert vector.load_dialect_impl(pg).compile(dialect=pg) == "vector"


def test_vector_search_sql_compiles_for_pgvector() -> None:
    distance = RagChunk.embedding.op("<=>", return_type=Float())(
        cast(bindparam("q", [0.1], type_=Vector()), Vector())
    )
    pg = postgresql.dialect()  # type: ignore[no-untyped-call]
    sql = str(select(RagChunk.id).order_by(distance).compile(dialect=pg))
    assert "rag_chunks.embedding <=> CAST(%(q)s AS vector)" in sql
