"""Shared HTTP plumbing for remote providers: retries with backoff + jitter, Retry-After,
rate limiting and latency measurement."""

import asyncio
import random
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from app.providers.base import ProviderError
from app.providers.rate_limit import RateLimiter, SleepFn

RETRYABLE_STATUS = frozenset({408, 429, 500, 502, 503, 504})


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    max_attempts: int = 5
    base_delay_s: float = 0.5
    max_delay_s: float = 30.0
    # Upper bound for a server-sent Retry-After, so a bad header cannot stall a run for hours.
    max_retry_after_s: float = 120.0


def backoff_delay(policy: RetryPolicy, attempt: int, rng: Callable[[], float]) -> float:
    """Exponential backoff with "full jitter": uniform in [0, min(cap, base * 2^(attempt-1))].

    Jitter spreads retries out so many clients hitting a 429 together don't retry in lockstep.
    """
    ceiling = min(policy.max_delay_s, policy.base_delay_s * 2.0 ** (attempt - 1))
    return rng() * ceiling


def parse_retry_after(value: str | None, *, now: datetime | None = None) -> float | None:
    """`Retry-After` is either delay-seconds ("7") or an HTTP date. Returns seconds, or None."""
    if not value:
        return None
    value = value.strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    current = now or datetime.now(UTC)
    return max(0.0, (when - current).total_seconds())


class HttpTransport:
    """POSTs JSON for one provider. Retries 408/429/5xx and network errors; fails fast otherwise."""

    def __init__(
        self,
        provider: str,
        client: httpx.AsyncClient,
        *,
        policy: RetryPolicy | None = None,
        limiter: RateLimiter | None = None,
        sleep: SleepFn = asyncio.sleep,
        rng: Callable[[], float] = random.random,
    ) -> None:
        self.provider = provider
        self.client = client
        self.policy = policy or RetryPolicy()
        self.limiter = limiter
        self._sleep = sleep
        self._rng = rng

    async def post_json(
        self, url: str, payload: dict[str, Any], headers: dict[str, str] | None = None
    ) -> tuple[Any, float]:
        """Returns (parsed JSON body, latency in ms of the successful attempt)."""
        attempts = self.policy.max_attempts
        for attempt in range(1, attempts + 1):
            if self.limiter is not None:
                await self.limiter.acquire()
            started = time.perf_counter()
            try:
                response = await self.client.post(url, json=payload, headers=headers)
            except httpx.TransportError as exc:  # timeouts, connection resets, DNS...
                if attempt == attempts:
                    raise ProviderError(
                        self.provider, f"network error: {exc!r}", retryable=True
                    ) from exc
                await self._sleep(backoff_delay(self.policy, attempt, self._rng))
                continue
            latency_ms = (time.perf_counter() - started) * 1000

            if response.status_code in RETRYABLE_STATUS:
                if attempt == attempts:
                    raise ProviderError(
                        self.provider,
                        f"HTTP {response.status_code} after {attempts} attempts",
                        status_code=response.status_code,
                        retryable=True,
                    )
                await self._sleep(self._retry_delay(response, attempt))
                continue

            if response.is_error:
                raise ProviderError(
                    self.provider,
                    f"HTTP {response.status_code}: {response.text[:300]}",
                    status_code=response.status_code,
                )
            try:
                return response.json(), latency_ms
            except ValueError as exc:
                raise ProviderError(self.provider, "response is not valid JSON") from exc
        raise AssertionError("unreachable")  # the loop always returns or raises

    async def stream_lines(
        self, url: str, payload: dict[str, Any], headers: dict[str, str] | None = None
    ) -> AsyncIterator[str]:
        """POSTs JSON and yields the non-empty lines of a streamed response (NDJSON or SSE).

        Retries (408/429/5xx, network errors) happen only before the first line is yielded:
        once tokens reached the caller, retrying would duplicate them, so later errors raise.
        """
        attempts = self.policy.max_attempts
        for attempt in range(1, attempts + 1):
            if self.limiter is not None:
                await self.limiter.acquire()
            delay: float | None = None
            started = False
            try:
                async with self.client.stream("POST", url, json=payload, headers=headers) as resp:
                    if resp.status_code in RETRYABLE_STATUS:
                        if attempt == attempts:
                            raise ProviderError(
                                self.provider,
                                f"HTTP {resp.status_code} after {attempts} attempts",
                                status_code=resp.status_code,
                                retryable=True,
                            )
                        delay = self._retry_delay(resp, attempt)
                    elif resp.is_error:
                        await resp.aread()
                        raise ProviderError(
                            self.provider,
                            f"HTTP {resp.status_code}: {resp.text[:300]}",
                            status_code=resp.status_code,
                        )
                    else:
                        async for line in resp.aiter_lines():
                            if line.strip():
                                started = True
                                yield line
                        return
            except httpx.TransportError as exc:
                if started:
                    raise ProviderError(
                        self.provider, f"stream interrupted: {exc!r}", retryable=True
                    ) from exc
                if attempt == attempts:
                    raise ProviderError(
                        self.provider, f"network error: {exc!r}", retryable=True
                    ) from exc
                delay = backoff_delay(self.policy, attempt, self._rng)
            # Sleep after the `async with` closed the failed response, never while holding it.
            await self._sleep(delay if delay is not None else 0.0)
        raise AssertionError("unreachable")

    def _retry_delay(self, response: httpx.Response, attempt: int) -> float:
        """Server-sent Retry-After (capped) if present, else exponential backoff with jitter."""
        retry_after = parse_retry_after(response.headers.get("Retry-After"))
        if retry_after is not None:
            return min(retry_after, self.policy.max_retry_after_s)
        return backoff_delay(self.policy, attempt, self._rng)


def sse_data(line: str) -> str | None:
    """Payload of a Server-Sent Events `data:` line, or None for comments/other fields."""
    if not line.startswith("data:"):
        return None
    return line[5:].strip()
