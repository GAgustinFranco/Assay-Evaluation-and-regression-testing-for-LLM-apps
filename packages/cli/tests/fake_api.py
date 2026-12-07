"""In-memory stand-in for Assay's `/ci/*` endpoints, served through `httpx.MockTransport`."""

import json
from dataclasses import dataclass, field
from typing import Any

import httpx

KEY = "assay_test_key"


@dataclass
class FakeAssay:
    """Each started run reports `polls_until_done` non-terminal states, then `final_status`."""

    comparison: list[dict[str, Any]] = field(default_factory=list)
    baseline_id: str | None = "base-run-0001"
    final_status: str = "completed"
    polls_until_done: int = 1
    fail_first: dict[str, int] = field(default_factory=dict)  # path -> 503s before success
    started: list[dict[str, Any]] = field(default_factory=list)
    requests: list[str] = field(default_factory=list)
    _polls: int = 0

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def _run(self, status: str) -> dict[str, Any]:
        done = 3 if status == "completed" else 1
        error = "provider exploded" if status == "failed" else None
        return {
            "id": "cand-run-0001",
            "status": status,
            "total_cases": 3,
            "repetitions": 1,
            "done_cases": done,
            "error": error,
        }

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.requests.append(f"{request.method} {path}")
        if request.headers.get("X-API-Key") != KEY:
            return httpx.Response(401, json={"detail": "Invalid or revoked API key"})
        if self.fail_first.get(path, 0) > 0:
            self.fail_first[path] -= 1
            return httpx.Response(503, json={"detail": "busy"})
        if path == "/ci/whoami":
            return httpx.Response(200, json={"project_id": "p1", "project_name": "Demo"})
        if request.method == "POST" and path == "/ci/runs":
            self.started.append(json.loads(request.content))
            return httpx.Response(201, json=self._run("queued"))
        if path == "/ci/runs/cand-run-0001":
            self._polls += 1
            status = self.final_status if self._polls > self.polls_until_done else "running"
            return httpx.Response(200, json=self._run(status))
        if path == "/ci/runs/cand-run-0001/baseline":
            if self.baseline_id is None:
                return httpx.Response(404, json={"detail": "Baseline run not found"})
            return httpx.Response(200, json={"id": self.baseline_id})
        if path == f"/ci/runs/cand-run-0001/compare/{self.baseline_id}":
            return httpx.Response(200, json={"metrics": self.comparison})
        return httpx.Response(404, json={"detail": "Not found"})


def metric(name: str, baseline: float, candidate: float, ci: tuple[float, float]) -> dict[str, Any]:
    low, high = ci
    return {
        "name": name,
        "n_cases": 3,
        "baseline_mean": baseline,
        "candidate_mean": candidate,
        "difference": candidate - baseline,
        "ci_low": low,
        "ci_high": high,
        "significant": low > 0 or high < 0,
    }
