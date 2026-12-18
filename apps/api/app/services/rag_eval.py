"""RAG evaluation (T20): the RAG run target contract and three judge-based RAG metrics.

The eval engine must not import LangGraph or the pipeline (ADR 0002), so it depends only on the
`RagTarget` protocol below and the plain `RagAnswer` it returns. The worker injects the real
implementation (`app.rag.target.PipelineRagTarget`), tests inject a fake.

Metrics, each a 0..1 score scored by the judge model (never the evaluated one):
- faithfulness: share of the answer's claims supported by the retrieved contexts.
- context_relevance: share of the retrieved contexts that are relevant to the question.
- citation_correctness: share of citations (sentence -> cited source) where the source supports
  the sentence; markers naming no retrieved source count as wrong, an uncited answer scores 0.
"""

import enum
import json
import re
import uuid
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.providers.base import Provider, ProviderError
from app.services.judge import JudgeError, ask_judge, validate_reply


class RagMetric(enum.StrEnum):
    FAITHFULNESS = "faithfulness"
    CONTEXT_RELEVANCE = "context_relevance"
    CITATION_CORRECTNESS = "citation_correctness"


# ------------------------------------------------------------------------ target contract


@dataclass(frozen=True, slots=True)
class RetrievedContext:
    marker: str  # "S1", "S2", ... as shown to the generator
    chunk_id: str
    content: str


@dataclass(frozen=True, slots=True)
class RagAnswer:
    """What a RAG target returns for one question: the answer and everything needed to score it."""

    answer: str
    contexts: list[RetrievedContext]
    query_id: uuid.UUID | None  # the stored RagQuery with its trace
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0
    cost_usd: float = 0.0


@dataclass(frozen=True, slots=True)
class RagRequest:
    collection_id: uuid.UUID
    question: str
    k: int
    max_retries: int
    llm: Provider
    judge: Provider
    route_threshold: float | None = None  # T26 router; None = always the grounded path


class RagTarget(Protocol):
    """Answers one question with retrieval. May add rows (its trace) to `session` without
    committing: they are committed together with the run result."""

    async def answer(self, session: AsyncSession, request: RagRequest) -> RagAnswer: ...


class RagTargetError(Exception):
    """The RAG target cannot answer (e.g. the collection no longer exists)."""


# ------------------------------------------------------------------------- metric results


class RagMetricResult(BaseModel):
    metric: RagMetric
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    reason: str = ""
    error: str | None = None
    attempts: int = 0  # judge calls: 0 (decided without the judge), 1, or 2 with a repair


# ------------------------------------------------------------------------------- prompts

_MARKERS = re.compile(r"\[\s*(S\d+(?:\s*,\s*S\d+)*)\s*\]")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def _sources(contexts: list[RetrievedContext]) -> str:
    return "\n\n".join(f"[{c.marker}] {c.content}" for c in contexts)


def faithfulness_prompt(answer: str, contexts: list[RetrievedContext]) -> str:
    example = {"claims": [{"claim": "<one factual claim>", "supported": True}]}
    return (
        "Split the ANSWER into its individual factual claims (ignore citation markers such as "
        "[S1]). For each claim decide if the SOURCES support it. Statements that the answer is "
        "unknown are not claims. Use only the SOURCES, never outside knowledge.\n\n"
        f"SOURCES:\n{_sources(contexts)}\n\nANSWER:\n{answer}\n\n"
        f"Reply with ONLY this JSON object (empty list if there are no claims):\n"
        f"{json.dumps(example)}"
    )


def context_relevance_prompt(question: str, contexts: list[RetrievedContext]) -> str:
    example = {"contexts": [{"marker": c.marker, "relevant": True} for c in contexts]}
    return (
        "For each retrieved SOURCE decide whether it contains information useful to answer the "
        "QUESTION.\n\n"
        f"QUESTION:\n{question}\n\nSOURCES:\n{_sources(contexts)}\n\n"
        f"Judge every source exactly once. Reply with ONLY this JSON object:\n{json.dumps(example)}"
    )


@dataclass(frozen=True, slots=True)
class CitedSentence:
    id: int
    sentence: str
    marker: str


def cited_sentences(answer: str) -> list[CitedSentence]:
    """One item per (sentence, marker) pair, in order: what citation correctness judges."""
    items: list[CitedSentence] = []
    for sentence in _SENTENCE_END.split(answer.strip()):
        markers = [m.strip() for group in _MARKERS.findall(sentence) for m in group.split(",")]
        # dict.fromkeys: distinct markers in order, so "[S2][S2]" is judged once per sentence.
        for marker in dict.fromkeys(markers):
            items.append(CitedSentence(len(items) + 1, sentence.strip(), marker))
    return items


def citation_prompt(items: list[CitedSentence], contexts: list[RetrievedContext]) -> str:
    by_marker = {c.marker: c for c in contexts}
    lines = [
        f"{item.id}. SENTENCE: {item.sentence}\n   SOURCE [{item.marker}]: "
        f"{by_marker[item.marker].content}"
        for item in items
    ]
    example = {"citations": [{"id": item.id, "supported": True} for item in items]}
    return (
        "Each numbered item pairs a SENTENCE of an answer with one SOURCE it cites. Decide for "
        "every item whether that source supports what the sentence states.\n\n"
        + "\n\n".join(lines)
        + f"\n\nJudge every item exactly once. Reply with ONLY this JSON object:\n"
        f"{json.dumps(example)}"
    )


# ------------------------------------------------------------------------------- parsing


class _Claim(BaseModel):
    claim: str
    supported: bool


class _FaithfulnessReply(BaseModel):
    claims: list[_Claim]


class _ContextJudgment(BaseModel):
    marker: str
    relevant: bool


class _RelevanceReply(BaseModel):
    contexts: list[_ContextJudgment]


class _CitationJudgment(BaseModel):
    id: int
    supported: bool


class _CitationReply(BaseModel):
    citations: list[_CitationJudgment]


def _exactly_once[K](seen: list[K], expected: list[K], what: str) -> None:
    missing = [key for key in expected if key not in seen]
    unknown = [key for key in seen if key not in expected]
    if missing or unknown or len(seen) != len(set(seen)):
        raise JudgeError(
            f"judge every {what} exactly once; missing: {missing or 'none'}, "
            f"unknown: {unknown or 'none'}"
        )


def parse_faithfulness(reply: str) -> tuple[float, str]:
    claims = validate_reply(_FaithfulnessReply, reply).claims
    if not claims:
        return 1.0, "The answer makes no factual claims."
    supported = sum(claim.supported for claim in claims)
    unsupported = [claim.claim for claim in claims if not claim.supported]
    reason = f"{supported}/{len(claims)} claims supported"
    return supported / len(claims), reason + (
        f"; unsupported: {unsupported}" if unsupported else ""
    )


def parse_relevance(reply: str, markers: list[str]) -> tuple[float, str]:
    judgments = validate_reply(_RelevanceReply, reply).contexts
    _exactly_once([j.marker for j in judgments], markers, "source")
    relevant = [j.marker for j in judgments if j.relevant]
    return len(relevant) / len(markers), f"{len(relevant)}/{len(markers)} relevant: {relevant}"


def parse_citations(reply: str, items: list[CitedSentence], invalid: int) -> tuple[float, str]:
    judgments = validate_reply(_CitationReply, reply).citations
    _exactly_once([j.id for j in judgments], [item.id for item in items], "item")
    supported = sum(j.supported for j in judgments)
    total = len(items) + invalid
    reason = f"{supported}/{total} citations support their sentence"
    return supported / total, reason + (f" ({invalid} name unknown sources)" if invalid else "")


# ------------------------------------------------------------------------------- scoring


class ScoreParser(Protocol):
    def __call__(self, reply: str) -> tuple[float, str]: ...


async def _judged(
    metric: RagMetric,
    judge: Provider,
    prompt: str,
    parse: ScoreParser,
) -> RagMetricResult:
    try:
        (score, reason), attempts = await ask_judge(judge, prompt, parse)
    except JudgeError as exc:
        return RagMetricResult(metric=metric, error=str(exc), attempts=2)
    return RagMetricResult(metric=metric, score=score, reason=reason, attempts=attempts)


async def score_metric(
    metric: RagMetric, judge: Provider, *, question: str, answer: RagAnswer
) -> RagMetricResult:
    """Score one metric. Edge cases are decided without a judge call; judge replies that stay
    invalid after the repair retry become `error`. Provider errors propagate (the job retries)."""
    contexts = answer.contexts
    if metric is RagMetric.CONTEXT_RELEVANCE:
        if not contexts:
            return RagMetricResult(metric=metric, score=0.0, reason="No context was retrieved.")
        markers = [c.marker for c in contexts]
        return await _judged(
            metric,
            judge,
            context_relevance_prompt(question, contexts),
            lambda reply: parse_relevance(reply, markers),
        )
    if metric is RagMetric.FAITHFULNESS:
        if not contexts:
            return RagMetricResult(
                metric=metric, score=0.0, reason="No context: nothing can support the answer."
            )
        return await _judged(
            metric, judge, faithfulness_prompt(answer.answer, contexts), parse_faithfulness
        )
    known = {c.marker for c in contexts}
    every = cited_sentences(answer.answer)
    items = [item for item in every if item.marker in known]
    invalid = len(every) - len(items)
    if not items:
        reason = "The answer cites none of the retrieved sources."
        return RagMetricResult(metric=metric, score=0.0, reason=reason)
    return await _judged(
        metric,
        judge,
        citation_prompt(items, contexts),
        lambda reply: parse_citations(reply, items, invalid),
    )


async def score_rag_metrics(
    metrics: list[RagMetric], judge: Provider, *, question: str, answer: RagAnswer
) -> list[RagMetricResult]:
    """Every selected metric, in the given order. `ProviderError` propagates; any other failure
    of one metric is stored on that metric and does not affect the others."""
    results: list[RagMetricResult] = []
    for metric in metrics:
        try:
            results.append(await score_metric(metric, judge, question=question, answer=answer))
        except ProviderError:
            raise
        except Exception as exc:
            results.append(RagMetricResult(metric=metric, error=f"{type(exc).__name__}: {exc}"))
    return results
