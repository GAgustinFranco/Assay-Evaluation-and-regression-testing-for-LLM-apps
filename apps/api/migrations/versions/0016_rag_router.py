"""RAG router (T26): runs may set a route threshold; RAG queries record the route taken.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("rag_route_threshold", sa.Float(), nullable=True))
    op.add_column("rag_queries", sa.Column("route", sa.String(length=16), nullable=True))
    op.add_column("rag_queries", sa.Column("top_similarity", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("rag_queries", "top_similarity")
    op.drop_column("rag_queries", "route")
    op.drop_column("runs", "rag_route_threshold")
