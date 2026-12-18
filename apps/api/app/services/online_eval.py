"""Online eval: sample production RAG traces (`rag_queries`) into a dataset as new cases.

Sampling is deterministic: every trace gets a score `sha256(seed:trace_id)` and the lowest
scores win. The same seed over the same traces always picks the same sample, and a trace that
arrives later never reshuffles the ones already chosen (it only competes for free slots).

Each sampled trace becomes a case keyed by its normalized question (`case_key`), so repeated
production questions collapse into one case and questions already in the dataset are skipped:
sampling never overwrites a curated case. The stored production answer becomes the case's
`expected_answer` as a *candidate* reference, to be reviewed by a human before trusting it.
"""

import hashlib
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Dataset, DatasetVersion, RagQuery
from app.services.datasets import (
    CaseIn,
    VersionMode,
    case_key,
    create_version,
    latest_cases,
    question_key,
)

# Safety cap on how many traces one request scores in memory.
MAX_ELIGIBLE = 50_000


@dataclass(frozen=True)
class TraceFilter:
    collection_id: uuid.UUID
    since: datetime | None = None
    until: datetime | None = None
    grounded: bool | None = None  # e.g. False to sample only the answers the verifier rejected
    route: str | None = None  # "kb" or "direct" (T26 router)


@dataclass(frozen=True)
class SampleResult:
    eligible: int  # traces matching the filter
    sampled_trace_ids: list[uuid.UUID]  # traces turned into new cases, in sample order
    skipped_existing: int  # picked traces whose question is already a case
    skipped_duplicates: int  # picked traces repeating a question picked earlier in this sample
    skipped_blank: int  # picked traces with a blank question or answer
    cases: list[CaseIn]
    version: DatasetVersion | None  # None for a dry run or when nothing new was sampled


def sample_score(seed: int, trace_id: uuid.UUID) -> int:
    """A stable pseudo-random rank for one trace under one seed (lower = picked first)."""
    digest = hashlib.sha256(f"{seed}:{trace_id}".encode()).digest()
    return int.from_bytes(digest[:8], "big")


def rank_traces(trace_ids: Sequence[uuid.UUID], seed: int) -> list[uuid.UUID]:
    """All trace ids ordered by their sample score: a reproducible shuffle."""
    return sorted(trace_ids, key=lambda trace_id: (sample_score(seed, trace_id), str(trace_id)))


def trace_to_case(trace: RagQuery, category: str) -> CaseIn | None:
    """The trace as a case, or None when its question or answer is blank (no usable case)."""
    try:
        return CaseIn(question=trace.question, expected_answer=trace.answer, category=category)
    except ValidationError:
        return None


async def eligible_traces(session: AsyncSession, where: TraceFilter) -> list[RagQuery]:
    query = select(RagQuery).where(RagQuery.collection_id == where.collection_id)
    if where.since is not None:
        query = query.where(RagQuery.created_at >= where.since)
    if where.until is not None:
        query = query.where(RagQuery.created_at < where.until)
    if where.grounded is not None:
        query = query.where(RagQuery.grounded == where.grounded)
    if where.route is not None:
        query = query.where(RagQuery.route == where.route)
    # Past the cap, the most recent traces are the ones considered (a deterministic cut).
    query = query.order_by(RagQuery.created_at.desc(), RagQuery.id).limit(MAX_ELIGIBLE)
    return list(await session.scalars(query))


async def sample_traces(
    session: AsyncSession,
    dataset: Dataset,
    where: TraceFilter,
    *,
    size: int,
    seed: int,
    category: str,
    dry_run: bool = False,
    user_id: uuid.UUID | None = None,
) -> SampleResult:
    """Pick up to `size` new cases from matching traces; unless `dry_run`, add them as a new
    dataset version (MERGE: existing cases are kept unchanged). Flushes, does not commit."""
    traces = {trace.id: trace for trace in await eligible_traces(session, where)}
    # Keys AND questions: a curated case with an explicit key ("kb-001") still blocks a trace
    # asking the same question, whose case gets a question-hash key.
    current = await latest_cases(session, dataset)
    existing = {case_key(case) for case in current} | {question_key(c.question) for c in current}

    picked_ids: list[uuid.UUID] = []
    cases: list[CaseIn] = []
    seen: set[str] = set()
    skipped_existing = skipped_duplicates = skipped_blank = 0
    for trace_id in rank_traces(list(traces), seed):
        if len(cases) == size:
            break
        case = trace_to_case(traces[trace_id], category)
        if case is None:
            skipped_blank += 1
            continue
        key = case_key(case)
        if key in existing:
            skipped_existing += 1
        elif key in seen:
            skipped_duplicates += 1
        else:
            seen.add(key)
            picked_ids.append(trace_id)
            cases.append(case)

    version = None
    if cases and not dry_run:
        note = f"online eval: {len(cases)} of {len(traces)} traces (seed {seed})"
        version = await create_version(
            session, dataset, cases, mode=VersionMode.MERGE, note=note, user_id=user_id
        )
    return SampleResult(
        eligible=len(traces),
        sampled_trace_ids=picked_ids,
        skipped_existing=skipped_existing,
        skipped_duplicates=skipped_duplicates,
        skipped_blank=skipped_blank,
        cases=cases,
        version=version,
    )
