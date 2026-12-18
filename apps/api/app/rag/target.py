"""The LangGraph RAG pipeline as an eval-run target (T20).

`PipelineRagTarget` implements the eval engine's `RagTarget` protocol
(`app.services.rag_eval`). The worker builds it and injects it into `execute_case`, so the eval
engine depends on a small protocol and never imports LangGraph (ADR 0002). This is the classic
*dependency inversion*: the high-level module defines the interface, the low-level one adapts.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import RagCollection
from app.observability.langfuse import LangfuseExporter
from app.providers.base import Provider
from app.rag.pipeline import RagPipeline, to_records
from app.rag.rerank import Reranker
from app.services.rag_eval import (
    RagAnswer,
    RagRequest,
    RagTargetError,
    RetrievedContext,
)

DEFAULT_CANDIDATES = 30


@dataclass
class PipelineRagTarget:
    embedder: Provider
    reranker: Reranker
    candidates: int = DEFAULT_CANDIDATES
    exporter: LangfuseExporter | None = None

    async def answer(self, session: AsyncSession, request: RagRequest) -> RagAnswer:
        """Run the pipeline and stage its RagQuery + trace rows in `session` (not committed)."""
        collection = await session.get(RagCollection, request.collection_id)
        if collection is None:
            raise RagTargetError(f"RAG collection {request.collection_id} not found")
        pipeline = RagPipeline(
            session=session,
            collection=collection,
            llm=request.llm,
            judge=request.judge,
            embedder=self.embedder,
            reranker=self.reranker,
            k=request.k,
            candidates=max(self.candidates, request.k),
            exporter=self.exporter,
        )
        state = await pipeline.run(
            request.question,
            max_retries=request.max_retries,
            route_threshold=request.route_threshold,
        )
        query, steps = to_records(
            state,
            query_id=uuid.uuid4(),
            collection=collection,
            llm=request.llm,
            judge=request.judge,
        )
        session.add(query)
        await session.flush()  # the query row must exist before its steps reference it
        session.add_all(steps)
        return RagAnswer(
            answer=state["answer"],
            contexts=[
                RetrievedContext(marker=c["marker"], chunk_id=c["chunk_id"], content=c["content"])
                for c in state["contexts"]
            ],
            query_id=query.id,
            provider=request.llm.name,
            model=request.llm.model,
            input_tokens=query.input_tokens,
            output_tokens=query.output_tokens,
            latency_ms=query.latency_ms,
            cost_usd=query.cost_usd,
        )

    async def aclose(self) -> None:
        await self.embedder.aclose()
        await self.reranker.aclose()
