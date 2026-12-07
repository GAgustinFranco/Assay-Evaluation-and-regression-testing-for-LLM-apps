"""Run repetitions: each case of a run is executed N times.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # server_default fills existing rows with 1 (they ran every case once).
    op.add_column(
        "runs", sa.Column("repetitions", sa.Integer(), server_default="1", nullable=False)
    )


def downgrade() -> None:
    op.drop_column("runs", "repetitions")
