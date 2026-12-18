"""Early stopping (T27): runs remember the repetitions requested when they stopped early.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("planned_repetitions", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("runs", "planned_repetitions")
