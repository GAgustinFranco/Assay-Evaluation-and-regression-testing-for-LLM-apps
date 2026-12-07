"""Retest flag on human labels: a second blind label by the same person, for test-retest.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UNIQUE = "uq_human_labels_result_id"  # naming convention: first column only


def upgrade() -> None:
    op.add_column(
        "human_labels",
        sa.Column("is_retest", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.drop_constraint(UNIQUE, "human_labels", type_="unique")
    op.create_unique_constraint(UNIQUE, "human_labels", ["result_id", "labeller_id", "is_retest"])


def downgrade() -> None:
    op.execute("DELETE FROM human_labels WHERE is_retest")
    op.drop_constraint(UNIQUE, "human_labels", type_="unique")
    op.create_unique_constraint(UNIQUE, "human_labels", ["result_id", "labeller_id"])
    op.drop_column("human_labels", "is_retest")
