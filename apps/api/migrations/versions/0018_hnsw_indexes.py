"""HNSW indexes (T28): one approximate nearest-neighbour index per embedding dimension.

`rag_chunks.embedding` has no fixed size, so each dimension already in use gets a partial
expression index (`embedding::vector(n)` where `vector_dims(embedding) = n`). New dimensions are
indexed at ingestion time by `app.rag.ann.ensure_index`; this revision covers existing data.
Kept self-contained (no app imports) so the migration never changes when the app does.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PREFIX = "ix_rag_chunks_embedding_hnsw_"


def _create_sql(dimensions: int) -> str | None:
    if dimensions <= 2000:
        kind = "vector"
    elif dimensions <= 4000:
        kind = "halfvec"
    else:
        return None  # too large for an HNSW index: stays an exact scan
    return (
        f"CREATE INDEX IF NOT EXISTS {_PREFIX}{dimensions} ON rag_chunks "
        f"USING hnsw ((embedding::{kind}({dimensions})) {kind}_cosine_ops) "
        f"WHERE vector_dims(embedding) = {dimensions}"
    )


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    rows = bind.execute(sa.text("SELECT DISTINCT vector_dims(embedding) FROM rag_chunks"))
    for (dimensions,) in rows.all():
        ddl = _create_sql(int(dimensions))
        if ddl is not None:
            op.execute(ddl)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    rows = bind.execute(
        sa.text(
            "SELECT indexname FROM pg_indexes WHERE tablename = 'rag_chunks' AND indexname LIKE :p"
        ),
        {"p": _PREFIX.replace("_", r"\_") + "%"},
    )
    for (name,) in rows.all():
        op.execute(f'DROP INDEX IF EXISTS "{name}"')
