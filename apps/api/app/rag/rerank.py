"""Rerankers: score (query, passage) pairs jointly, after cheap retrieval picked the candidates.

A bi-encoder (embeddings) encodes query and passage separately, so it is fast enough to search a
whole corpus; a cross-encoder reads both together and is far more accurate but too slow to run
on everything. Retrieve ~20-50 candidates, then let the cross-encoder reorder them.

Swappable via RERANKER_PROVIDER:
- `fake`: deterministic keyword-overlap scorer, offline (tests/CI).
- `tei`: a local Hugging Face Text Embeddings Inference server running a cross-encoder such as
  BAAI/bge-reranker-base (free, CPU, `docker compose --profile rag up -d reranker`).
"""

from collections.abc import Sequence
from itertools import pairwise
from typing import Protocol

import httpx

from app.core.config import Settings
from app.providers.base import ProviderError
from app.providers.http import HttpTransport, RetryPolicy
from app.rag.lexical import tokenize


class Reranker(Protocol):
    @property
    def name(self) -> str: ...

    async def score(self, query: str, passages: Sequence[str]) -> list[float]:
        """One relevance score per passage, in input order (higher = more relevant)."""
        ...

    async def aclose(self) -> None: ...


class FakeReranker:
    """Share of query terms present in the passage, plus a bonus for query bigrams kept in order.

    Not a real cross-encoder, but it reads query and passage together the same way, which keeps
    reranking tests meaningful and deterministic.
    """

    name = "fake"

    async def score(self, query: str, passages: Sequence[str]) -> list[float]:
        terms = tokenize(query)
        if not terms:
            return [0.0 for _ in passages]
        bigrams = set(pairwise(terms))
        scores: list[float] = []
        for passage in passages:
            tokens = tokenize(passage)
            present = set(tokens)
            coverage = sum(term in present for term in set(terms)) / len(set(terms))
            kept = len(bigrams & set(pairwise(tokens)))
            scores.append(coverage + 0.5 * kept / max(1, len(bigrams)))
        return scores

    async def aclose(self) -> None:
        return None


class TeiReranker:
    """Cross-encoder served by Text Embeddings Inference: POST /rerank {query, texts}."""

    name = "tei"

    def __init__(self, transport: HttpTransport) -> None:
        self._http = transport

    async def score(self, query: str, passages: Sequence[str]) -> list[float]:
        if not passages:
            return []
        body, _latency = await self._http.post_json(
            "/rerank", {"query": query, "texts": list(passages), "truncate": True}
        )
        scores = [0.0] * len(passages)
        try:
            # The response is sorted by score; "index" points back to the input position.
            for item in body:
                scores[int(item["index"])] = float(item["score"])
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderError(self.name, "unexpected rerank response shape") from exc
        return scores

    async def aclose(self) -> None:
        await self._http.client.aclose()


def build_reranker(settings: Settings) -> Reranker:
    if settings.reranker_provider == "fake":
        return FakeReranker()
    transport = HttpTransport(
        "tei",
        httpx.AsyncClient(base_url=settings.reranker_base_url, timeout=settings.provider_timeout_s),
        policy=RetryPolicy(max_attempts=settings.provider_max_attempts),
    )
    return TeiReranker(transport)
