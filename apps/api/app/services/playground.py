"""Playground streaming: turns a provider's token stream into Server-Sent Events (SSE).

SSE is plain text over a long-lived HTTP response. Each event is a few `field: value` lines
followed by a blank line, e.g.

    event: token
    data: {"text": "Hello"}

Events sent here: `token` (one text delta), then either `done` (final text, tokens, latency,
cost, time to first token and total stream time) or `error` (the provider failed; the HTTP
status is already 200).
"""

import json
import time
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import asdict

from app.providers.base import Generation, Provider, ProviderError


def sse_event(event: str, data: Mapping[str, object]) -> str:
    """One SSE message. `data` is JSON on a single line, so newlines in tokens are safe."""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def stream_completion(
    provider: Provider,
    prompt: str,
    *,
    system: str | None = None,
    temperature: float = 0.0,
    max_tokens: int | None = None,
    clock: Callable[[], float] = time.perf_counter,
) -> AsyncIterator[str]:
    """Yields SSE messages for one completion and closes `provider` at the end (it owns it).

    Errors become an `error` event instead of an exception: once streaming started, the 200
    status and headers are already sent, so the only way to report a failure is in-band.
    """
    started = clock()
    ttft_ms: float | None = None
    try:
        async for event in provider.stream(
            prompt, system=system, temperature=temperature, max_tokens=max_tokens
        ):
            if isinstance(event, Generation):
                # Wall-clock times seen by the caller (the fake provider's latency is a stand-in).
                total_ms = (clock() - started) * 1000
                yield sse_event("done", {**asdict(event), "ttft_ms": ttft_ms, "total_ms": total_ms})
            else:
                if ttft_ms is None:
                    ttft_ms = (clock() - started) * 1000
                yield sse_event("token", {"text": event})
    except ProviderError as exc:
        yield sse_event("error", {"detail": str(exc), "retryable": exc.retryable})
    finally:
        await provider.aclose()
