"""MCP server tools, called through a real MCP client against the app with the fake provider.

The client connects to the server in-process; the server's HTTP calls go to the FastAPI app
through ASGITransport, so tools, API-key auth, endpoints, worker logic and stats all run.
"""

import os
import sys
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from mcp import Client, StdioServerParameters
from mcp.server.mcpserver import MCPServer
from mcp_types import CallToolResult

from app.mcp_server import AssayApi, build_server
from app.providers.fake import FakeProvider
from app.services.runs import execute_case
from tests.test_runs import owner  # noqa: F401  (fixture: project with a dataset and a prompt)
from tests.test_tenancy_api import _api_key

API_DIR = Path(__file__).resolve().parents[1]  # apps/api, where `app` is importable


class InlineQueue:
    """`JobQueue` that executes each job right away with the fake provider (no Redis, no worker)."""

    def __init__(self, app: FastAPI) -> None:
        self.app = app
        self.jobs = 0

    async def enqueue_case(self, run_id: uuid.UUID, case_id: uuid.UUID, repetition: int) -> None:
        self.jobs += 1
        provider = FakeProvider()
        await execute_case(
            self.app.state.sessionmaker, lambda _n, _m: provider, run_id, case_id, repetition
        )

    async def aclose(self) -> None:
        return None


class IdleQueue:
    """`JobQueue` that accepts jobs and never runs them: runs stay queued."""

    async def enqueue_case(self, run_id: uuid.UUID, case_id: uuid.UUID, repetition: int) -> None:
        return None

    async def aclose(self) -> None:
        return None


async def _assay_api(db_app: FastAPI, key: str) -> AssayApi:
    http = AsyncClient(
        transport=ASGITransport(app=db_app), base_url="http://test", headers={"X-API-Key": key}
    )
    return AssayApi(http)


@pytest.fixture
async def server(
    api: AsyncClient,
    db_app: FastAPI,
    owner: dict[str, Any],  # noqa: F811
) -> AsyncIterator[MCPServer]:
    """The server only: each test opens its own `Client`, because anyio task groups (used by the
    client) must be entered and exited in the same task, and pytest runs fixture setup and
    teardown in different tasks."""
    db_app.state.job_queue = InlineQueue(db_app)
    key = await _api_key(api, owner, owner["project_id"])
    assay = await _assay_api(db_app, key["key"])
    yield build_server(assay, poll_interval=0.01)
    await assay.http.aclose()


def _data(result: CallToolResult) -> Any:
    """The tool's structured output; list results come wrapped as {"result": [...]}."""
    assert not result.is_error, result.content
    data = result.structured_content
    assert data is not None
    return data["result"] if set(data) == {"result"} else data


async def _call(client: Client, tool: str, **arguments: Any) -> Any:
    return _data(await client.call_tool(tool, arguments))


async def test_tools_are_listed_with_input_schemas(server: MCPServer) -> None:
    async with Client(server) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        assert set(tools) >= {
            "get_project",
            "list_datasets",
            "list_prompts",
            "run_eval",
            "get_results",
            "compare_runs",
        }
        assert set(tools["run_eval"].input_schema["required"]) == {"dataset_id", "prompt_id"}
        assert tools["run_eval"].description


async def test_eval_flow_run_results_and_comparison(
    server: MCPServer,
    owner: dict[str, Any],  # noqa: F811
) -> None:
    async with Client(server) as client:
        assert (await _call(client, "get_project"))["project_id"] == owner["project_id"]
        datasets = await _call(client, "list_datasets")
        prompts = await _call(client, "list_prompts")
        assert [d["id"] for d in datasets] == [owner["dataset_id"]]
        assert [p["id"] for p in prompts] == [owner["prompt_id"]]

        ids = {"dataset_id": owner["dataset_id"], "prompt_id": owner["prompt_id"]}
        baseline = await _call(client, "run_eval", **ids, wait_seconds=5)
        candidate = await _call(client, "run_eval", **ids, repetitions=2, wait_seconds=5)
        assert (baseline["status"], baseline["done_cases"]) == ("completed", 3)
        assert (candidate["model"], candidate["repetitions"]) == ("fake-model", 2)

        results = await _call(client, "get_results", run_id=candidate["id"], limit=2)
        assert results["run"]["status"] == "completed"
        assert (results["total_results"], len(results["results"])) == (6, 2)
        assert results["results"][0]["output"]  # the fake provider answered
        latency = next(m for m in results["metrics"] if m["name"] == "latency_ms")
        assert (
            latency["n_cases"] == 3 and latency["ci_low"] <= latency["mean"] <= latency["ci_high"]
        )

        comparison = await _call(
            client, "compare_runs", run_id=candidate["id"], baseline_id=baseline["id"]
        )
        assert comparison["baseline_run_id"] == baseline["id"]
        assert {m["name"] for m in comparison["metrics"]} >= {"latency_ms", "cost_usd"}


async def test_run_eval_returns_pending_run_when_wait_times_out(
    server: MCPServer,
    db_app: FastAPI,
    owner: dict[str, Any],  # noqa: F811
) -> None:
    db_app.state.job_queue = IdleQueue()
    async with Client(server) as client:
        ids = {"dataset_id": owner["dataset_id"], "prompt_id": owner["prompt_id"]}
        run = await _call(client, "run_eval", **ids, wait_seconds=0.05)
        assert (run["status"], run["done_cases"]) == ("queued", 0)
        pending = await _call(client, "get_results", run_id=run["id"], limit=0)
        assert (pending["metrics"], pending["results"]) == ([], [])


async def test_api_errors_become_tool_errors(
    server: MCPServer,
    owner: dict[str, Any],  # noqa: F811
) -> None:
    async with Client(server) as client:
        missing = await client.call_tool("get_results", {"run_id": str(uuid.uuid4())})
        assert missing.is_error
        assert "404" in str(missing.content[0])

        not_a_uuid = await client.call_tool("compare_runs", {"run_id": "../x", "baseline_id": "y"})
        assert not_a_uuid.is_error

        invalid = await client.call_tool(
            "run_eval",
            {"dataset_id": owner["dataset_id"], "prompt_id": owner["prompt_id"], "repetitions": 0},
        )
        assert invalid.is_error


async def test_a_bad_api_key_is_reported(db_app: FastAPI) -> None:
    assay = await _assay_api(db_app, "assay_wrong")
    async with Client(build_server(assay)) as client:
        result = await client.call_tool("list_datasets", {})
    await assay.http.aclose()
    assert result.is_error
    assert "401" in str(result.content[0])


def test_from_env_requires_url_and_key() -> None:
    with pytest.raises(SystemExit):
        AssayApi.from_env({"ASSAY_API_URL": "http://localhost:8000"})
    api = AssayApi.from_env({"ASSAY_API_URL": "http://localhost:8000", "ASSAY_API_KEY": "k"})
    assert api.http.headers["X-API-Key"] == "k"


async def test_server_speaks_mcp_over_stdio() -> None:
    """Launch `python -m app.mcp_server` as a subprocess, as an MCP client would, and list tools.

    Listing tools needs no API, so the URL can point nowhere; a stray print to stdout would
    corrupt the protocol and fail this test.
    """
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.mcp_server"],
        env={**os.environ, "ASSAY_API_URL": "http://127.0.0.1:9", "ASSAY_API_KEY": "assay_x"},
        cwd=API_DIR,
    )
    async with Client(params) as client:
        names = {tool.name for tool in (await client.list_tools()).tools}
        unreachable = await client.call_tool("get_project", {})
    assert "run_eval" in names
    assert unreachable.is_error
    assert "cannot reach the Assay API" in str(unreachable.content[0])
