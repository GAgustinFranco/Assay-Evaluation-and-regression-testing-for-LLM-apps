"""RAG evaluation: runs can target the RAG pipeline and results store RAG metrics.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "runs",
        sa.Column("target", sa.String(length=16), server_default="llm", nullable=False),
    )
    # Same CHECK the ORM's non-native Enum declares (named by the naming convention).
    op.create_check_constraint("run_target", "runs", "target IN ('llm', 'rag')")
    op.add_column("runs", sa.Column("rag_collection_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_runs_rag_collection_id_rag_collections"),
        "runs",
        "rag_collections",
        ["rag_collection_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column("runs", sa.Column("rag_k", sa.Integer(), nullable=True))
    op.add_column("runs", sa.Column("rag_max_retries", sa.Integer(), nullable=True))
    op.add_column("runs", sa.Column("rag_metrics", sa.JSON(), server_default="[]", nullable=False))
    op.add_column("run_results", sa.Column("rag_query_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_run_results_rag_query_id_rag_queries"),
        "run_results",
        "rag_queries",
        ["rag_query_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column("run_results", sa.Column("rag_metrics", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("run_results", "rag_metrics")
    op.drop_constraint(
        op.f("fk_run_results_rag_query_id_rag_queries"), "run_results", type_="foreignkey"
    )
    op.drop_column("run_results", "rag_query_id")
    op.drop_column("runs", "rag_metrics")
    op.drop_column("runs", "rag_max_retries")
    op.drop_column("runs", "rag_k")
    op.drop_constraint(
        op.f("fk_runs_rag_collection_id_rag_collections"), "runs", type_="foreignkey"
    )
    op.drop_column("runs", "rag_collection_id")
    op.drop_constraint("run_target", "runs", type_="check")
    op.drop_column("runs", "target")
