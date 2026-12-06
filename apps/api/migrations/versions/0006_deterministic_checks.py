"""Deterministic checks: config on datasets and runs, per-result outcomes.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _checks() -> sa.Column[object]:
    # server_default fills existing rows; the ORM sets the value on new ones.
    return sa.Column("checks", sa.JSON(), server_default=sa.text("'[]'"), nullable=False)


def upgrade() -> None:
    op.add_column("datasets", _checks())
    op.add_column("runs", _checks())
    op.add_column("run_results", _checks())
    op.add_column("run_results", sa.Column("checks_passed", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("run_results", "checks_passed")
    op.drop_column("run_results", "checks")
    op.drop_column("runs", "checks")
    op.drop_column("datasets", "checks")
