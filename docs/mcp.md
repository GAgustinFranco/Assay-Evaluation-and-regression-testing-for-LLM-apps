# Assay MCP server

`apps/api/app/mcp_server.py` is a [Model Context Protocol](https://modelcontextprotocol.io) server
built with the official Python SDK (`mcp`). An MCP client (Claude Desktop, Claude Code, MCP
Inspector, any IDE agent) launches it as a subprocess and talks to it over **stdio**.

## Tools

| Tool | What it does |
| --- | --- |
| `get_project` | Which project the API key belongs to. |
| `list_datasets` | Datasets of the project (id, name, latest version). |
| `list_prompts` | Prompt templates of the project (id, name, latest version). |
| `run_eval` | Start a run (dataset, prompt, model, repetitions, temperature, optional rubric). `wait_seconds` (0-600) waits for it to finish. |
| `get_results` | Run status, metrics with 95% bootstrap CIs, and the first `limit` per-case results. |
| `compare_runs` | Paired comparison `run - baseline` per metric with a 95% CI and a `significant` flag. |

## Authentication and scope

The server is a thin client of the Assay HTTP API and authenticates with a **project API key**
(`X-API-Key`), like the `assay-gate` CLI. The key scopes every tool to one project; it uses the
`/ci/...` endpoints, so run creation, stats and comparisons share code with the UI and the CI gate.
It needs no database credentials, and runs are executed by the normal ARQ worker.

Create a key with `POST /projects/{project_id}/api-keys` (owner JWT; the plain key is shown once).

## Run it

Start the stack first (`docker compose up -d`, the API and the worker), then:

```bash
cd apps/api
ASSAY_API_URL=http://localhost:8000 ASSAY_API_KEY=assay_... uv run python -m app.mcp_server
```

The process waits for MCP messages on stdin; you normally let a client start it.

## Connect a client

Claude Desktop (`claude_desktop_config.json`) or any client using the same `mcpServers` format:

```json
{
  "mcpServers": {
    "assay": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/to/apps/api", "run", "python", "-m", "app.mcp_server"],
      "env": {
        "ASSAY_API_URL": "http://localhost:8000",
        "ASSAY_API_KEY": "assay_..."
      }
    }
  }
}
```

Claude Code:

```bash
claude mcp add assay --env ASSAY_API_URL=http://localhost:8000 --env ASSAY_API_KEY=assay_... \
  -- uv --directory /absolute/path/to/apps/api run python -m app.mcp_server
```

MCP Inspector (a browser UI to call the tools by hand):

```bash
npx @modelcontextprotocol/inspector -e ASSAY_API_URL=http://localhost:8000 \
  -e ASSAY_API_KEY=assay_... -- uv --directory apps/api run python -m app.mcp_server
```

Example request to the agent: "List my Assay datasets, run the `qa` prompt on `support-faq` with 3
repetitions, wait for it, and compare it with run `<baseline id>`."

## Tests

`apps/api/tests/test_mcp_server.py` calls every tool through a real MCP `Client` connected to the
server in-process, with the server's HTTP calls routed to the FastAPI app (SQLite + fake provider,
jobs executed inline). One test launches `python -m app.mcp_server` as a stdio subprocess.
