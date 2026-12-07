"""Git ref on runs: CI runs record the branch that triggered them, to find main baselines.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("git_ref", sa.String(length=200), nullable=True))
    op.create_index(op.f("ix_runs_git_ref"), "runs", ["git_ref"])


def downgrade() -> None:
    op.drop_index(op.f("ix_runs_git_ref"), table_name="runs")
    op.drop_column("runs", "git_ref")
