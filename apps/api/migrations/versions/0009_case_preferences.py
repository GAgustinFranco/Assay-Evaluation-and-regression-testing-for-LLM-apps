"""Case preferences recorded in the blind side-by-side comparator.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-07
"""

from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamp(name: str) -> sa.Column[datetime]:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "case_preferences",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_run_id", sa.Uuid(), nullable=False),
        sa.Column("baseline_run_id", sa.Uuid(), nullable=False),
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column(
            "choice",
            sa.Enum(
                "baseline",
                "candidate",
                "tie",
                name="preference_choice",
                native_enum=False,
                create_constraint=True,
                length=16,
            ),
            nullable=False,
        ),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_case_preferences_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_run_id"],
            ["runs.id"],
            name=op.f("fk_case_preferences_candidate_run_id_runs"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["baseline_run_id"],
            ["runs.id"],
            name=op.f("fk_case_preferences_baseline_run_id_runs"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["case_id"],
            ["dataset_cases.id"],
            name=op.f("fk_case_preferences_case_id_dataset_cases"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_case_preferences_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_case_preferences")),
        sa.UniqueConstraint(
            "candidate_run_id",
            "baseline_run_id",
            "case_id",
            name=op.f("uq_case_preferences_candidate_run_id"),
        ),
    )
    op.create_index(
        op.f("ix_case_preferences_project_id"), "case_preferences", ["project_id"], unique=False
    )
    op.create_index(
        op.f("ix_case_preferences_candidate_run_id"),
        "case_preferences",
        ["candidate_run_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_case_preferences_candidate_run_id"), table_name="case_preferences")
    op.drop_index(op.f("ix_case_preferences_project_id"), table_name="case_preferences")
    op.drop_table("case_preferences")
