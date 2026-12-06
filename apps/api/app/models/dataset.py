"""Datasets of evaluation cases with immutable, numbered versions.

A `Dataset` holds mutable metadata (name, description). Its content lives in `DatasetVersion`
snapshots: every change creates a new version with a full copy of its cases, and versions and
cases are never updated or deleted afterwards (enforced by the ORM listeners below), so a run
can always point at exactly the data it was evaluated on.
"""

import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
    func,
)
from sqlalchemy.orm import Mapped, Mapper, mapped_column

from app.db.base import Base


class Split(enum.StrEnum):
    """`dev` cases may be used to tune prompts; `holdout` cases are only for final evaluation."""

    DEV = "dev"
    HOLDOUT = "holdout"


class ImmutableRecordError(RuntimeError):
    """Raised when code tries to modify or delete a dataset version or one of its cases."""


class Dataset(Base):
    __tablename__ = "datasets"
    __table_args__ = (UniqueConstraint("project_id", "name"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    # Fixed at creation so a case never moves between splits across versions.
    holdout_fraction: Mapped[float] = mapped_column(Float)
    latest_version: Mapped[int] = mapped_column(Integer, default=0)
    # Default deterministic checks for runs on this dataset (see app.services.checks).
    checks: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Soft delete: versions stay readable for runs that reference them.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DatasetVersion(Base):
    __tablename__ = "dataset_versions"
    __table_args__ = (UniqueConstraint("dataset_id", "version"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    dataset_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("datasets.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[int] = mapped_column(Integer)
    note: Mapped[str] = mapped_column(String(500), default="")
    case_count: Mapped[int] = mapped_column(Integer)
    holdout_count: Mapped[int] = mapped_column(Integer)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DatasetCase(Base):
    __tablename__ = "dataset_cases"
    __table_args__ = (UniqueConstraint("version_id", "key"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("dataset_versions.id", ondelete="CASCADE"), index=True
    )
    # Stable identity of a case across versions (drives the split and version-to-version diffs).
    key: Mapped[str] = mapped_column(String(100))
    position: Mapped[int] = mapped_column(Integer)
    question: Mapped[str] = mapped_column(Text)
    expected_answer: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(100), index=True)
    split: Mapped[Split] = mapped_column(
        Enum(
            Split,
            name="split",
            native_enum=False,
            create_constraint=True,
            length=16,
            values_callable=lambda enum_cls: [member.value for member in enum_cls],
        )
    )


# Mapper events run inside every flush: the last line of defence for immutability.
# Stacked decorators register the same function for several (class, event) pairs.
@event.listens_for(DatasetVersion, "before_update")
@event.listens_for(DatasetCase, "before_update")
@event.listens_for(DatasetVersion, "before_delete")
@event.listens_for(DatasetCase, "before_delete")
def _forbid_changes(_mapper: Mapper[Any], _connection: Any, target: Base) -> None:
    raise ImmutableRecordError(f"{type(target).__name__} rows are immutable; create a new version")
