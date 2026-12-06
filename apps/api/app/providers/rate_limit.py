"""Client-side rate limiting with a token bucket, so we stay under free-tier quotas."""

import asyncio
import time
from collections.abc import Awaitable, Callable

Clock = Callable[[], float]
SleepFn = Callable[[float], Awaitable[None]]


class RateLimiter:
    """Allows `requests_per_minute` on average, with bursts of up to `burst` requests.

    The bucket holds up to `burst` tokens and refills continuously; each request takes one.
    When it is empty, `acquire()` sleeps until the next token arrives.
    """

    def __init__(
        self,
        requests_per_minute: float,
        *,
        burst: int = 1,
        clock: Clock = time.monotonic,
        sleep: SleepFn = asyncio.sleep,
    ) -> None:
        if requests_per_minute <= 0:
            raise ValueError("requests_per_minute must be positive")
        if burst < 1:
            raise ValueError("burst must be at least 1")
        self._rate_per_s = requests_per_minute / 60
        self._capacity = float(burst)
        self._tokens = float(burst)
        self._clock = clock
        self._sleep = sleep
        self._updated = clock()
        # One waiter at a time, so concurrent callers queue instead of racing for tokens.
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            while True:
                now = self._clock()
                elapsed = now - self._updated
                self._tokens = min(self._capacity, self._tokens + elapsed * self._rate_per_s)
                self._updated = now
                if self._tokens >= 1:
                    self._tokens -= 1
                    return
                await self._sleep((1 - self._tokens) / self._rate_per_s)
