"""Rubric definitions (validated with Pydantic) and immutable version creation.

A rubric is a list of criteria; each criterion has named levels with a score in [0, 1]. The
default rubric scores correctness, completeness and absence of hallucination on a
correct / partial / incorrect scale, which T15's human review uses too.
"""

import uuid
from collections.abc import Sequence
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, TypeAdapter, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Rubric, RubricVersion

Identifier = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=50)]


class Level(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    label: Identifier
    score: float = Field(ge=0.0, le=1.0)
    description: str = Field(min_length=1, max_length=1000)


DEFAULT_LEVELS = (
    Level(label="correct", score=1.0, description="Fully meets the criterion."),
    Level(label="partial", score=0.5, description="Meets the criterion only in part."),
    Level(label="incorrect", score=0.0, description="Does not meet the criterion."),
)


class Criterion(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: Identifier
    description: str = Field(min_length=1, max_length=2000)
    weight: float = Field(default=1.0, gt=0.0, le=100.0)
    levels: tuple[Level, ...] = Field(default=DEFAULT_LEVELS, min_length=2, max_length=10)

    @model_validator(mode="after")
    def _unique_labels(self) -> "Criterion":
        labels = [level.label for level in self.levels]
        if len(set(labels)) != len(labels):
            raise ValueError(f"criterion '{self.name}': level labels must be unique")
        return self

    def level(self, label: str) -> Level | None:
        return next((level for level in self.levels if level.label == label), None)


def _unique_names(criteria: list[Criterion]) -> list[Criterion]:
    names = [criterion.name for criterion in criteria]
    if len(set(names)) != len(names):
        raise ValueError("criterion names must be unique")
    return criteria


# Request field type: `AfterValidator` runs once the items themselves are valid, so a duplicate
# criterion name is a 422 at the API like any other validation error.
CriteriaList = Annotated[
    list[Criterion], Field(min_length=1, max_length=10), AfterValidator(_unique_names)
]

DEFAULT_CRITERIA = (
    Criterion(
        name="correctness",
        description="The response agrees with the reference answer; no wrong facts or claims.",
    ),
    Criterion(
        name="completeness",
        description="The response covers every key point of the reference answer.",
    ),
    Criterion(
        name="no_hallucination",
        description=(
            "The response adds no invented facts, sources or details that are not supported "
            "by the question or the reference answer."
        ),
    ),
)

_ADAPTER = TypeAdapter(list[Criterion])


def validate_criteria(criteria: Sequence[Criterion]) -> list[Criterion]:
    """Raise ValueError unless criteria are non-empty, at most 10 and uniquely named."""
    if not 1 <= len(criteria) <= 10:
        raise ValueError("a rubric needs between 1 and 10 criteria")
    return _unique_names(list(criteria))


def parse_criteria(raw: list[dict[str, Any]]) -> list[Criterion]:
    """Stored JSON -> validated criteria."""
    return _ADAPTER.validate_python(raw)


def dump_criteria(criteria: Sequence[Criterion]) -> list[dict[str, Any]]:
    return [criterion.model_dump(mode="json") for criterion in criteria]


def create_version(
    session: AsyncSession,
    rubric: Rubric,
    criteria: Sequence[Criterion],
    *,
    note: str = "",
    user_id: uuid.UUID | None = None,
) -> RubricVersion:
    """Add a new immutable version (not committed). Concurrent writers collide on the
    (rubric_id, version) unique constraint, which callers report as 409."""
    rubric.latest_version += 1
    version = RubricVersion(
        id=uuid.uuid4(),
        rubric_id=rubric.id,
        version=rubric.latest_version,
        criteria=dump_criteria(validate_criteria(criteria)),
        note=note,
        created_by_id=user_id,
    )
    session.add(version)
    return version


async def get_version(session: AsyncSession, rubric: Rubric, number: int) -> RubricVersion | None:
    return await session.scalar(
        select(RubricVersion).where(
            RubricVersion.rubric_id == rubric.id, RubricVersion.version == number
        )
    )
