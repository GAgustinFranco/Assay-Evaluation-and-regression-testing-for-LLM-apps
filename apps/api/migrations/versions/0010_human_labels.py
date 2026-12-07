"""Human labels recorded in the blind review queue.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-07
"""

from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamp(name: str) -> sa.Column[datetime]:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "human_labels",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("result_id", sa.Uuid(), nullable=False),
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column(
            "label",
            sa.Enum(
                "correct",
                "partial",
                "incorrect",
                name="human_label",
                native_enum=False,
                create_constraint=True,
                length=16,
            ),
            nullable=False,
        ),
        sa.Column("labeller_id", sa.Uuid(), nullable=False),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_human_labels_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.id"], name=op.f("fk_human_labels_run_id_runs"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["result_id"],
            ["run_results.id"],
            name=op.f("fk_human_labels_result_id_run_results"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["case_id"], ["dataset_cases.id"], name=op.f("fk_human_labels_case_id_dataset_cases")
        ),
        sa.ForeignKeyConstraint(
            ["labeller_id"],
            ["users.id"],
            name=op.f("fk_human_labels_labeller_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_human_labels")),
        sa.UniqueConstraint("result_id", "labeller_id", name=op.f("uq_human_labels_result_id")),
    )
    op.create_index(
        op.f("ix_human_labels_project_id"), "human_labels", ["project_id"], unique=False
    )
    op.create_index(op.f("ix_human_labels_run_id"), "human_labels", ["run_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_human_labels_run_id"), table_name="human_labels")
    op.drop_index(op.f("ix_human_labels_project_id"), table_name="human_labels")
    op.drop_table("human_labels")
