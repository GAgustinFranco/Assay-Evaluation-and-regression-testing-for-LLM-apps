"""Loads human-label pairs for calibration, per rubric version (the statistics live in
`app.services.calibration`). Shared by the calibration endpoint and the case-study report."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models import HumanLabel, RunResult
from app.services.calibration import Pair, judge_class


@dataclass
class VersionPairs:
    judge_vs_human: list[Pair]  # (human label, judge class)
    retest: list[Pair]  # (first label, retest label) by the same person


async def calibration_pairs(
    session: AsyncSession, project_id: uuid.UUID, version_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, VersionPairs]:
    """Pairs from blind review labels on results the judge scored with each rubric version."""
    pairs = {vid: VersionPairs(judge_vs_human=[], retest=[]) for vid in version_ids}
    judged = await session.execute(
        select(RunResult.rubric_version_id, HumanLabel.label, RunResult.judge_score)
        .join(RunResult, RunResult.id == HumanLabel.result_id)
        .where(
            HumanLabel.project_id == project_id,
            HumanLabel.is_retest.is_(False),
            RunResult.rubric_version_id.in_(version_ids),
            RunResult.judge_score.is_not(None),
        )
    )
    for version_id, human, score in judged:
        if version_id is not None and score is not None:  # filtered above; narrows the types
            pairs[version_id].judge_vs_human.append((human, judge_class(score)))

    # A self-join: each retest label next to the same person's first label for that result.
    first, second = aliased(HumanLabel), aliased(HumanLabel)
    retested = await session.execute(
        select(RunResult.rubric_version_id, first.label, second.label)
        .join(
            second,
            (second.result_id == first.result_id)
            & (second.labeller_id == first.labeller_id)
            & second.is_retest.is_(True),
        )
        .join(RunResult, RunResult.id == first.result_id)
        .where(
            first.project_id == project_id,
            first.is_retest.is_(False),
            RunResult.rubric_version_id.in_(version_ids),
        )
    )
    for version_id, before, after in retested:
        if version_id is not None:
            pairs[version_id].retest.append((before, after))
    return pairs
