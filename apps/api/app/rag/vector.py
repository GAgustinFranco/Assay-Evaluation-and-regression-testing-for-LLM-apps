"""A `vector` column without the pgvector Python package.

On Postgres the column is pgvector's `vector` type, exchanged in its text form "[0.1,0.2]".
On other dialects (SQLite in tests) it falls back to JSON, so the same model works offline.
"""

import json
from typing import Any

from sqlalchemy import JSON
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator, TypeEngine, UserDefinedType


class _PgVector(UserDefinedType[list[float]]):
    cache_ok = True

    def get_col_spec(self, **_kw: Any) -> str:
        # No fixed dimension: one table serves collections embedded with different models.
        return "vector"


class Vector(TypeDecorator[list[float]]):
    impl = JSON
    cache_ok = True  # stateless, so SQLAlchemy may cache statements that use it

    def load_dialect_impl(self, dialect: Dialect) -> TypeEngine[Any]:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(_PgVector())
        return dialect.type_descriptor(JSON())

    def process_bind_param(self, value: list[float] | None, dialect: Dialect) -> Any:
        if value is None:
            return None
        if dialect.name == "postgresql":
            return "[" + ",".join(repr(float(x)) for x in value) + "]"
        return [float(x) for x in value]

    def process_result_value(self, value: Any, dialect: Dialect) -> list[float] | None:
        if value is None:
            return None
        if isinstance(value, str):  # pgvector text output is also valid JSON
            value = json.loads(value)
        return [float(x) for x in value]
