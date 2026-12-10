# Assay

**Evaluation and regression testing for LLM apps** — automated tests for AI systems.

Version datasets and prompts, run models N times, score answers with deterministic checks and a
versioned-rubric LLM judge, compare runs with bootstrap confidence intervals, calibrate the judge
against blind human labels, and block pull requests when quality drops.

- **Live demo:** [assay-evaluation-and-regression-tes.vercel.app](https://assay-evaluation-and-regression-tes.vercel.app), sign in with `demo@assay.dev` / `assay-demo-2026` (free hosting; the API sleeps when idle, so the first
  request can take about a minute). Demo data uses the offline fake provider. Deploy guide: [`docs/DEPLOY.md`](docs/DEPLOY.md).
- **Case study:** `/case-study` in the web app; how to run it: [`docs/CASE_STUDY.md`](docs/CASE_STUDY.md).

## The problem

Changing a prompt, model or retrieval step in an LLM app is usually checked by reading a few answers.
That misses regressions, mistakes noise for signal (sampling makes every run different) and trusts an
LLM judge nobody has checked. Assay treats it like testing: fixed datasets with a holdout split,
repeated runs, metrics with confidence intervals, a judge whose agreement with humans is measured,
and a CI gate that fails the build on a statistically meaningful drop.

## What it does

- **Datasets and prompts**: CSV import with validation, immutable versions, categories, dev/holdout
  split; versioned prompt templates with diffs.
- **Runs**: a dataset x prompt x model, repeated N times, executed by a queue worker with retries and
  backoff on 429s; tokens, latency and cost per result.
- **Scoring**: deterministic checks (JSON schema, contains / not-contains, length, regex) and an LLM
  judge with versioned rubrics; the judge model must differ from the evaluated one.
- **Statistics**: bootstrap CIs per metric, paired comparisons per case ("significant only if the CI
  excludes 0"), a blind A/B comparator.
- **Human review and calibration**: blind labelling queue, judge-vs-human agreement and Cohen's
  kappa per rubric version, human test-retest.
- **CI gate**: `assay-gate` CLI + GitHub Action compares a PR's run with `main` and comments on the PR.
- **RAG under evaluation**: ingestion (chunking strategies, pgvector + full-text, hybrid fusion,
  reranking) and a LangGraph pipeline (rewrite → retrieve → rerank → generate with citations → verify,
  looping when ungrounded), evaluated for faithfulness, context relevance and citations.
- **Agent eval**: a small LangGraph tool-using agent with human-approval interrupts, scored on tool
  choice and steps.
- **Also**: MCP server (run evals from Claude Desktop or an IDE agent), streaming playground (SSE),
  optional Langfuse export.

## Architecture

```mermaid
flowchart LR
  user([Browser]) --> web["Next.js web<br/>(server-side API calls)"]
  ci([GitHub Action<br/>assay-gate]) --> api
  mcp([MCP client]) --> mcpserver[MCP server] --> api
  web --> api["FastAPI API<br/>auth · tenancy · datasets · prompts · runs"]
  api --> pg[("Postgres + pgvector<br/>data · results · traces")]
  api -- enqueue --> queue{{"Redis + ARQ worker<br/>or in-process queue"}}
  queue --> engine["Eval engine<br/>checks · judge · stats · calibration"]
  queue --> rag["RAG / agent<br/>(LangGraph)"]
  engine --> providers["Provider layer<br/>Ollama · Gemini · Groq · fake"]
  rag --> providers
  engine --> pg
  rag --> pg
  providers -. optional .-> langfuse[(Langfuse)]
```

- `apps/api` — Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 async + Alembic, ARQ, numpy/scipy.
- `apps/web` — Next.js (App Router), React, TypeScript, Recharts; API client generated from OpenAPI.
- `packages/cli` — `assay-gate` regression-gate CLI and composite GitHub Action.
- The eval engine never imports LangGraph: RAG and agent flows reach it through small protocols
  ([ADR 0002](docs/adr/0002-langgraph-only-for-rag.md)); a test enforces the boundary.

## Setup (one command)

Requirements: Docker. Then:

```bash
cp .env.example .env && docker compose up -d --build
```

This starts Postgres (pgvector), Redis, the API (migrations applied on start, docs at
http://localhost:8000/docs), the worker and the web app at http://localhost:3000. The default
provider is `fake` (offline, deterministic). Create a user with `POST /auth/register` (see `/docs`),
then preload the offline demo project:

```bash
docker compose exec api python -m app.case_study run --preset fake --email you@example.com \
  --out /tmp/demo-report.json
```

Real models, all free: Ollama locally, or Gemini / Groq free-tier keys in `.env`
(`LLM_PROVIDER`, `JUDGE_PROVIDER`, `EMBEDDING_PROVIDER`). Never a paid API.

Development without Docker for the apps: `uv sync && uv run pytest` in `apps/api`,
`npm ci && npm run dev` in `apps/web` (see `CLAUDE.md` for lint and type-check commands).

## Results

The case study (100 questions about a fictional company plus general knowledge; 2 models x 2 prompts,
RAG vs no RAG, 3 repetitions, judge calibrated against blind human labels) is built and tested
end to end with the fake provider, but **has not yet been run with real models**, so there are no
real numbers to report here yet. When it is run, the report is committed as
`apps/web/content/case-study.json` and rendered at `/case-study` with confidence intervals,
paired comparisons, calibration and stated limitations. Until then the page says so.

## Key decisions

- [ADR 0001](docs/adr/0001-cli-language.md) — Regression-gate CLI in Python.
- [ADR 0002](docs/adr/0002-langgraph-only-for-rag.md) — LangGraph only for RAG/agent flows.
- [ADR 0003](docs/adr/0003-pgvector-over-a-vector-database.md) — pgvector instead of a vector database.
- [ADR 0004](docs/adr/0004-own-evals-with-optional-langfuse.md) — Own evals and traces; Langfuse optional, no LangSmith.
- [ADR 0005](docs/adr/0005-single-annotator-calibration.md) — Judge calibration with a single annotator.
- Zero spend: free tiers or local models only; a deterministic fake provider keeps tests and CI offline.

## Limitations

- Judge calibration rests on one annotator (measured with test-retest, not removed).
- Small models and free-tier rate limits: the case study is slow to run and its effect sizes are noisy.
- The free demo runs jobs in-process (no Redis/worker): jobs pending when the host sleeps are lost.
- No ANN index on embeddings (exact scan): fine for small knowledge bases, not for millions of chunks.
- The agent's paused sessions live in memory (lost on restart); single-region, no rate limiting per user.
- The web app has no sign-up page; accounts are created through the API.

## What I'd do next

- Run the case study on real free models, label a calibration sample and publish the report.
- More annotators and inter-annotator agreement; active selection of which results to label.
- Cost-aware sampling: stop repetitions early once the CI is tight enough.
- Postgres checkpointer for agent sessions; HNSW indexes per embedding model.
- Online evaluation: sample production traces (e.g. from Langfuse) into datasets.

## How Claude Code was used

The project was built with Claude Code as a pair programmer, one roadmap task per session
([`docs/ROADMAP.md`](docs/ROADMAP.md), T00-T25):

- `CLAUDE.md` fixes the stack, conventions and a strict workflow: one task per branch, tests plus lint
  and strict type-checking before finishing, a learning-log entry per task
  ([`docs/LEARNING_LOG.md`](docs/LEARNING_LOG.md)) and an English-only repository.
- The human owns git: Claude Code never commits, pushes or merges; every change was reviewed and
  committed by hand, with one PR per task.
- Each session left a short hand-over note for the next one, so a fresh session started with context
  instead of re-reading the repository.
- Architectural boundaries are written down as ADRs and enforced by tests (e.g. the eval engine cannot
  import LangGraph), so AI-written code cannot quietly cross them.
- Constraints given to the agent: zero paid API spend (no Claude API inside the product), a fake
  provider for deterministic tests, and honest reporting (no invented numbers).

## License

Portfolio project; no license granted yet.
