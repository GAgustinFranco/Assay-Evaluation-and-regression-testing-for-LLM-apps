"""Rubric judge: versioned rubrics, judge config on runs, verdicts on results.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-06
"""

from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _created_at() -> sa.Column[datetime]:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _judge_columns(table: str) -> None:
    op.add_column(table, sa.Column("rubric_version_id", sa.Uuid(), nullable=True))
    op.add_column(table, sa.Column("judge_provider", sa.String(length=32), nullable=True))
    op.add_column(table, sa.Column("judge_model", sa.String(length=200), nullable=True))
    op.create_foreign_key(
        op.f(f"fk_{table}_rubric_version_id_rubric_versions"),
        table,
        "rubric_versions",
        ["rubric_version_id"],
        ["id"],
    )


def upgrade() -> None:
    op.create_table(
        "rubrics",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("latest_version", sa.Integer(), nullable=False),
        _created_at(),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_rubrics_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rubrics")),
        sa.UniqueConstraint("project_id", "name", name=op.f("uq_rubrics_project_id")),
    )
    op.create_index(op.f("ix_rubrics_project_id"), "rubrics", ["project_id"], unique=False)
    op.create_table(
        "rubric_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("rubric_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("criteria", sa.JSON(), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        _created_at(),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_rubric_versions_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["rubric_id"],
            ["rubrics.id"],
            name=op.f("fk_rubric_versions_rubric_id_rubrics"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rubric_versions")),
        sa.UniqueConstraint("rubric_id", "version", name=op.f("uq_rubric_versions_rubric_id")),
    )
    op.create_index(
        op.f("ix_rubric_versions_rubric_id"), "rubric_versions", ["rubric_id"], unique=False
    )
    _judge_columns("runs")
    _judge_columns("run_results")
    op.add_column("run_results", sa.Column("judge_score", sa.Float(), nullable=True))
    op.add_column("run_results", sa.Column("judge_criteria", sa.JSON(), nullable=True))
    op.add_column(
        "run_results",
        sa.Column("judge_attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column("run_results", sa.Column("judge_error", sa.Text(), nullable=True))


def downgrade() -> None:
    for column in ("judge_error", "judge_attempts", "judge_criteria", "judge_score"):
        op.drop_column("run_results", column)
    for table in ("run_results", "runs"):
        op.drop_constraint(
            op.f(f"fk_{table}_rubric_version_id_rubric_versions"), table, type_="foreignkey"
        )
        for column in ("judge_model", "judge_provider", "rubric_version_id"):
            op.drop_column(table, column)
    op.drop_index(op.f("ix_rubric_versions_rubric_id"), table_name="rubric_versions")
    op.drop_table("rubric_versions")
    op.drop_index(op.f("ix_rubrics_project_id"), table_name="rubrics")
    op.drop_table("rubrics")
