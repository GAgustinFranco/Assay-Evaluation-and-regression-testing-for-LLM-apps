"""Shared HTTP plumbing for remote providers: retries with backoff + jitter, Retry-After,
rate limiting and latency measurement."""

import asyncio
import random
import time
from collections.abc import Callable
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
                retry_after = parse_retry_after(response.headers.get("Retry-After"))
                delay = (
                    min(retry_after, self.policy.max_retry_after_s)
                    if retry_after is not None
                    else backoff_delay(self.policy, attempt, self._rng)
                )
                await self._sleep(delay)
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
