"""Optional export of provider calls (and, later, RAG steps) to Langfuse.

Langfuse is never required: `LangfuseExporter.from_settings` returns None unless both
LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are set, and then nothing here touches the network.
Events go to Langfuse's public ingestion endpoint with plain httpx (no SDK dependency). Export
failures are logged and swallowed: an observability outage must never fail an evaluation.

Grouping uses a `ContextVar`: `trace_scope(...)` marks "everything awaited inside this block
belongs to one trace". Each asyncio task (each worker job) gets its own copy of the variable,
so concurrent jobs never mix their traces, and callers deep in the stack need no extra argument.
"""

import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Self

import httpx

from app.core.config import Settings
from app.providers.base import Generation

logger = logging.getLogger(__name__)

INGESTION_PATH = "/api/public/ingestion"


@dataclass(frozen=True, slots=True)
class TraceContext:
    """The Langfuse trace that provider calls made inside a `trace_scope` are attached to."""

    trace_id: str
    name: str
    metadata: dict[str, str] = field(default_factory=dict)


_current_trace: ContextVar[TraceContext | None] = ContextVar("langfuse_trace", default=None)


def current_trace() -> TraceContext | None:
    return _current_trace.get()


@contextmanager
def trace_scope(
    name: str, *, key: str | None = None, metadata: dict[str, str] | None = None
) -> Iterator[TraceContext]:
    """Group the calls made inside the `with` block into one trace.

    With `key` the trace id is derived from it (uuid5), so a retried job lands in the same
    trace and the id can be recomputed from data we store (e.g. a result's idempotency key).
    Setting a ContextVar is free: this costs nothing when Langfuse is disabled.
    """
    trace_id = (uuid.uuid5(uuid.NAMESPACE_URL, f"assay:{key}") if key else uuid.uuid4()).hex
    trace = TraceContext(trace_id, name, metadata or {})
    token = _current_trace.set(trace)
    try:
        yield trace
    finally:
        _current_trace.reset(token)  # restore whatever was active before the block


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()


def _event(kind: str, body: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": uuid.uuid4().hex,
        "timestamp": _iso(datetime.now(UTC)),
        "type": kind,
        "body": body,
    }


def _messages(prompt: str, system: str | None) -> str | list[dict[str, str]]:
    if system is None:
        return prompt
    return [{"role": "system", "content": system}, {"role": "user", "content": prompt}]


class LangfuseExporter:
    """Sends generation and span events to Langfuse, each with its (upserted) trace."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    @classmethod
    def from_settings(cls, settings: Settings) -> Self | None:
        """None (export disabled, no HTTP client created) unless both Langfuse keys are set."""
        if not settings.langfuse_enabled:
            return None
        assert settings.langfuse_public_key and settings.langfuse_secret_key  # narrowed for mypy
        client = httpx.AsyncClient(
            base_url=settings.langfuse_host,
            auth=(
                settings.langfuse_public_key.get_secret_value(),
                settings.langfuse_secret_key.get_secret_value(),
            ),
            timeout=settings.langfuse_timeout_s,
        )
        return cls(client)

    async def generation(
        self,
        generation: Generation,
        *,
        name: str,
        prompt: str | list[str],
        system: str | None = None,
        started_at: datetime,
    ) -> None:
        """Export one completed provider call with its token usage and cost."""
        trace = self._trace(name)
        body = {
            "id": uuid.uuid4().hex,
            "traceId": trace.trace_id,
            "name": name,
            "startTime": _iso(started_at),
            "endTime": _iso(datetime.now(UTC)),
            "model": generation.model,
            "input": _messages(prompt, system) if isinstance(prompt, str) else prompt,
            "output": generation.text,
            "usageDetails": {
                "input": generation.input_tokens,
                "output": generation.output_tokens,
            },
            "costDetails": {"total": generation.cost_usd},
            "metadata": {"provider": generation.provider, "latency_ms": generation.latency_ms},
        }
        await self._send([self._trace_event(trace), _event("generation-create", body)])

    async def span(
        self,
        name: str,
        *,
        started_at: datetime,
        ended_at: datetime | None = None,
        input: Any = None,
        output: Any = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Export one non-LLM step (e.g. a RAG retrieve/rerank node) in the current trace."""
        trace = self._trace(name)
        body = {
            "id": uuid.uuid4().hex,
            "traceId": trace.trace_id,
            "name": name,
            "startTime": _iso(started_at),
            "endTime": _iso(ended_at or datetime.now(UTC)),
            "input": input,
            "output": output,
            "metadata": metadata or {},
        }
        await self._send([self._trace_event(trace), _event("span-create", body)])

    async def aclose(self) -> None:
        await self._client.aclose()

    @staticmethod
    def _trace(name: str) -> TraceContext:
        # Calls outside any trace_scope still get a trace of their own.
        return current_trace() or TraceContext(uuid.uuid4().hex, name)

    @staticmethod
    def _trace_event(trace: TraceContext) -> dict[str, Any]:
        # trace-create is an upsert in Langfuse: sending it with every event is safe.
        body = {"id": trace.trace_id, "name": trace.name, "metadata": trace.metadata}
        return _event("trace-create", body)

    async def _send(self, batch: list[dict[str, Any]]) -> None:
        try:
            response = await self._client.post(INGESTION_PATH, json={"batch": batch})
            response.raise_for_status()
            errors = response.json().get("errors") or []
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("langfuse export failed", extra={"error": str(exc)})
            return
        if errors:  # 207 Multi-Status: some events were rejected
            logger.warning("langfuse rejected events", extra={"errors": errors})
