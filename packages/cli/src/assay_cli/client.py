"""Thin synchronous HTTP client for Assay's `/ci/*` endpoints (API-key auth).

Only what the gate needs: start a run, poll it, find the baseline, compare. Transient errors
(429 and 5xx gateway errors, network failures) are retried with exponential backoff.
"""

import time
from collections.abc import Callable
from typing import Any

import httpx

RETRYABLE_STATUS = frozenset({429, 502, 503, 504})
TERMINAL_STATUSES = frozenset({"completed", "failed", "cancelled"})

# `dict[str, Any]` mirrors the API's JSON; the gate reads only a few well-known keys.
Json = dict[str, Any]
Sleep = Callable[[float], None]
Clock = Callable[[], float]


class ApiError(Exception):
    """The API answered with an error status (after retries, for transient ones)."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(f"HTTP {status_code}: {detail}")
        self.status_code = status_code
        self.detail = detail


class RunTimeoutError(Exception):
    """The run did not reach a terminal status in time."""


class AssayClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        transport: httpx.BaseTransport | None = None,
        max_attempts: int = 4,
        backoff_seconds: float = 1.0,
        sleep: Sleep = time.sleep,
    ) -> None:
        # Tests pass an `httpx.MockTransport`, so no network is ever touched.
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"X-API-Key": api_key},
            timeout=30.0,
            transport=transport,
        )
        self._max_attempts = max_attempts
        self._backoff = backoff_seconds
        self._sleep = sleep

    def close(self) -> None:
        self._http.close()

    # `__enter__`/`__exit__` make the client usable in a `with` block that closes it.
    def __enter__(self) -> "AssayClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _request(self, method: str, path: str, **kwargs: Any) -> Json:
        for attempt in range(1, self._max_attempts + 1):
            try:
                response = self._http.request(method, path, **kwargs)
            except httpx.TransportError as exc:
                if attempt == self._max_attempts:
                    raise ApiError(0, f"network error: {exc}") from exc
            else:
                if response.status_code not in RETRYABLE_STATUS or attempt == self._max_attempts:
                    break
            self._sleep(self._backoff * 2 ** (attempt - 1))
        if response.is_error:
            raise ApiError(response.status_code, _detail(response))
        body: Json = response.json()
        return body

    def whoami(self) -> Json:
        return self._request("GET", "/ci/whoami")

    def start_run(self, body: Json) -> Json:
        return self._request("POST", "/ci/runs", json=body)

    def get_run(self, run_id: str) -> Json:
        return self._request("GET", f"/ci/runs/{run_id}")

    def find_baseline(self, run_id: str, ref: str) -> Json | None:
        """Newest completed run of `ref` comparable with `run_id`, or None if there is none."""
        try:
            return self._request("GET", f"/ci/runs/{run_id}/baseline", params={"ref": ref})
        except ApiError as exc:
            if exc.status_code == 404:
                return None
            raise

    def compare(self, run_id: str, baseline_id: str) -> Json:
        return self._request("GET", f"/ci/runs/{run_id}/compare/{baseline_id}")

    def wait(
        self,
        run_id: str,
        *,
        poll_interval: float = 5.0,
        timeout: float = 1800.0,
        clock: Clock = time.monotonic,
        on_progress: Callable[[Json], None] | None = None,
    ) -> Json:
        """Poll until the run is completed, failed or cancelled."""
        deadline = clock() + timeout
        while True:
            run = self.get_run(run_id)
            if on_progress is not None:
                on_progress(run)
            if run["status"] in TERMINAL_STATUSES:
                return run
            if clock() >= deadline:
                raise RunTimeoutError(f"run {run_id} still {run['status']} after {timeout:.0f}s")
            self._sleep(poll_interval)


def _detail(response: httpx.Response) -> str:
    try:
        detail = response.json().get("detail", response.text)
    except ValueError:
        return response.text
    return str(detail)
