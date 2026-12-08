"""Assay MCP server: lets an MCP client (Claude Desktop, Claude Code, MCP Inspector...) list
datasets and prompts, start eval runs, read their results and compare two runs.

It is a thin client of the Assay HTTP API, authenticated with a project API key exactly like the
`assay-gate` CLI: the key scopes every tool to one project, and run creation, stats and
comparisons reuse the same endpoints (and services) as the UI and CI. It needs no database
credentials, and jobs are executed by the normal worker.

Run it over stdio (see docs/mcp.md):
    ASSAY_API_URL=http://localhost:8000 ASSAY_API_KEY=assay_... uv run python -m app.mcp_server

stdout carries the MCP protocol: never print to it (logs go to stderr).
"""

import asyncio
import os
import time
import uuid
from collections.abc import Mapping
from typing import Annotated, Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

PENDING_STATUSES = {"queued", "running"}
MAX_OUTPUT_CHARS = 500  # long answers are truncated so results fit in the model's context

INSTRUCTIONS = """Assay evaluates LLM prompts on versioned datasets. Typical flow: list_datasets and
list_prompts to find ids, run_eval to start a run (optionally waiting for it), get_results for
metrics with 95% bootstrap confidence intervals, compare_runs for a paired comparison against a
baseline run. A difference is only meaningful when its interval does not cross 0."""


class AssayApi:
    """Calls the Assay API's API-key endpoints (`/ci/...`) and turns errors into tool errors."""

    def __init__(self, http: httpx.AsyncClient) -> None:
        self.http = http

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "AssayApi":
        url, key = env.get("ASSAY_API_URL"), env.get("ASSAY_API_KEY")
        if not url or not key:
            raise SystemExit("error: set ASSAY_API_URL and ASSAY_API_KEY")
        return cls(httpx.AsyncClient(base_url=url, headers={"X-API-Key": key}, timeout=30.0))

    async def request(self, method: str, path: str, json: dict[str, Any] | None = None) -> Any:
        try:
            response = await self.http.request(method, path, json=json)
        except httpx.HTTPError as exc:
            raise ToolError(f"cannot reach the Assay API: {type(exc).__name__}") from exc
        if response.is_error:
            try:
                detail = response.json().get("detail", response.text)
            except ValueError:
                detail = response.text
            raise ToolError(f"Assay API returned {response.status_code}: {detail}")
        return response.json()


def _run_summary(run: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "id", "status", "target", "model", "temperature", "repetitions", "total_cases",
        "done_cases", "failed_cases", "dataset_version_id", "prompt_version_id",
        "judge_model", "error", "created_at", "finished_at",
    )  # fmt: skip
    return {key: run.get(key) for key in keys}


def _result_summary(result: dict[str, Any]) -> dict[str, Any]:
    output = result.get("output") or ""
    if len(output) > MAX_OUTPUT_CHARS:
        output = output[:MAX_OUTPUT_CHARS] + "..."
    return {
        "case_key": result["case_key"],
        "category": result["category"],
        "repetition": result["repetition"],
        "status": result["status"],
        "output": output,
        "expected_answer": result["expected_answer"],
        "checks_passed": result["checks_passed"],
        "judge_score": result["judge_score"],
        "error": result["error"] or result["judge_error"],
    }


def build_server(api: AssayApi, *, poll_interval: float = 2.0) -> MCPServer:
    """Register the tools on a new server. Tests pass an API client wired to an in-memory app."""
    server = MCPServer("assay", instructions=INSTRUCTIONS)

    # A decorator registers the function as a tool: its type hints become the tool's JSON
    # input schema, its docstring the description the model reads to decide when to call it.
    # Ids are typed `uuid.UUID`, so the SDK rejects anything else before it reaches a URL path.
    @server.tool()
    async def get_project() -> dict[str, Any]:
        """Which Assay project the configured API key belongs to."""
        project: dict[str, Any] = await api.request("GET", "/ci/whoami")
        return project

    @server.tool()
    async def list_datasets() -> list[dict[str, Any]]:
        """Datasets of the project (id, name, latest version) to evaluate prompts on."""
        datasets = await api.request("GET", "/ci/datasets")
        keys = ("id", "name", "description", "latest_version")
        return [{key: dataset[key] for key in keys} for dataset in datasets]

    @server.tool()
    async def list_prompts() -> list[dict[str, Any]]:
        """Versioned prompt templates of the project (id, name, latest version)."""
        prompts = await api.request("GET", "/ci/prompts")
        keys = ("id", "name", "description", "latest_version")
        return [{key: prompt[key] for key in keys} for prompt in prompts]

    @server.tool()
    async def run_eval(
        dataset_id: uuid.UUID,
        prompt_id: uuid.UUID,
        model: Annotated[str | None, Field(description="Default: the configured model.")] = None,
        repetitions: Annotated[int, Field(ge=1, le=20, description="Runs per case.")] = 1,
        temperature: Annotated[float, Field(ge=0.0, le=2.0)] = 0.0,
        dataset_version: Annotated[int | None, Field(ge=1, description="Default: latest.")] = None,
        prompt_version: Annotated[int | None, Field(ge=1, description="Default: latest.")] = None,
        rubric_id: Annotated[uuid.UUID | None, Field(description="Enables the LLM judge.")] = None,
        wait_seconds: Annotated[
            float,
            Field(ge=0, le=600, description="Wait up to this long for the run to finish."),
        ] = 0,
    ) -> dict[str, Any]:
        """Start an eval run of a prompt on a dataset; the worker executes it in the background.

        Returns the run (its status may still be 'queued' or 'running': call get_results later).
        """
        body: dict[str, Any] = {
            "dataset_id": str(dataset_id),
            "prompt_id": str(prompt_id),
            "repetitions": repetitions,
            "temperature": temperature,
        }
        optional = {
            "model": model,
            "dataset_version": dataset_version,
            "prompt_version": prompt_version,
            "rubric_id": str(rubric_id) if rubric_id else None,
        }
        # Dict comprehension with a filter: only send the options the caller set.
        body.update({key: value for key, value in optional.items() if value is not None})
        run: dict[str, Any] = await api.request("POST", "/ci/runs", json=body)
        deadline = time.monotonic() + wait_seconds
        while run["status"] in PENDING_STATUSES and time.monotonic() < deadline:
            await asyncio.sleep(poll_interval)
            run = await api.request("GET", f"/ci/runs/{run['id']}")
        return _run_summary(run)

    @server.tool()
    async def get_results(
        run_id: uuid.UUID,
        limit: Annotated[int, Field(ge=0, le=200, description="Per-case results to include.")] = 20,
    ) -> dict[str, Any]:
        """Status of a run, its metrics (mean, std, 95% bootstrap CI) and per-case results."""
        run = await api.request("GET", f"/ci/runs/{run_id}")
        metrics = await api.request("GET", f"/ci/runs/{run_id}/metrics")
        results = await api.request("GET", f"/ci/runs/{run_id}/results") if limit else []
        return {
            "run": _run_summary(run),
            "metrics": metrics["metrics"],
            "total_results": len(results),
            "results": [_result_summary(result) for result in results[:limit]],
        }

    @server.tool()
    async def compare_runs(run_id: uuid.UUID, baseline_id: uuid.UUID) -> dict[str, Any]:
        """Paired comparison (run - baseline) per metric with a 95% bootstrap CI.

        Both runs must evaluate the same dataset version. `significant` is false when the
        interval crosses 0.
        """
        comparison: dict[str, Any] = await api.request(
            "GET", f"/ci/runs/{run_id}/compare/{baseline_id}"
        )
        return comparison

    return server


def main() -> None:
    build_server(AssayApi.from_env(os.environ)).run()  # stdio transport by default


if __name__ == "__main__":  # true only when run with `python -m app.mcp_server`
    main()
