"""Human preferences from the blind side-by-side comparator: which run answered a case better.

The UI shows the two outputs as "A" and "B" in a random order; the choice is stored against the
real runs (baseline / candidate), so the shuffle never leaks into the data. One row per
(candidate, baseline, case): recording again overwrites the previous choice.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.run import _enum_column


class PreferenceChoice(enum.StrEnum):
    BASELINE = "baseline"
    CANDIDATE = "candidate"
    TIE = "tie"


class CasePreference(Base):
    __tablename__ = "case_preferences"
    __table_args__ = (UniqueConstraint("candidate_run_id", "baseline_run_id", "case_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    candidate_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), index=True
    )
    baseline_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("dataset_cases.id"))
    choice: Mapped[PreferenceChoice] = mapped_column(
        _enum_column(PreferenceChoice, "preference_choice")
    )
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
