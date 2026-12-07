"""Load a run's results as per-case metric values, ready for `app.services.stats`."""

import uuid
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ResultStatus, RunResult

# name -> {case_id -> one value per repetition}
MetricValues = dict[str, dict[uuid.UUID, list[float]]]

METRICS = ("judge_score", "checks_pass_rate", "latency_ms", "cost_usd")


async def run_metric_values(session: AsyncSession, run_id: uuid.UUID) -> MetricValues:
    """Values of every metric, grouped by case. Failed generations contribute no values, and a
    result only counts for a metric it has (no judge configured -> no judge_score)."""
    values: MetricValues = {name: defaultdict(list) for name in METRICS}
    results = await session.execute(
        select(
            RunResult.case_id,
            RunResult.judge_score,
            RunResult.checks_passed,
            RunResult.latency_ms,
            RunResult.cost_usd,
        ).where(RunResult.run_id == run_id, RunResult.status == ResultStatus.COMPLETED)
    )
    for case_id, judge_score, checks_passed, latency_ms, cost_usd in results:
        if judge_score is not None:
            values["judge_score"][case_id].append(judge_score)
        if checks_passed is not None:
            values["checks_pass_rate"][case_id].append(1.0 if checks_passed else 0.0)
        values["latency_ms"][case_id].append(latency_ms)
        values["cost_usd"][case_id].append(cost_usd)
    return {name: dict(per_case) for name, per_case in values.items()}
