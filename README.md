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

Real case study, run in December 2026 on the Google AI Studio free tier (zero spend). There are 100 cases:
70 about a fictional e-bike company that only the RAG knowledge base describes, and 30 general-knowledge
questions. Each case ran 3 times at temperature 0.7, giving 1,900 results, all of which succeeded. Model A
is `gemma-4-26b-a4b-it` and model B is `gemini-3.1-flash-lite`. The judge is `gemma-4-31b-it`, and
embeddings come from `gemini-embedding-001`. The full report, with every interval, is at `/case-study`
([content](apps/web/content/case-study.json)). Brackets below are 95% bootstrap CIs of the paired
difference.

- **RAG on knowledge-base questions:** the judge score rises from 0.32 to 0.95 for model A [+0.58, +0.69]
  and from 0.25 to 0.97 for model B [+0.63, +0.80]. This is large by construction, because the company is
  fictional. It costs ~40-50 s more per answer on free-tier latency.
- **RAG on general questions:** the score falls from 1.00 to 0.33 for both models. The grounded pipeline
  refuses to answer what is not in the knowledge base. This is a real design flaw the eval surfaced; the
  router below fixes it.
- **Router fix (after vs before):** a `route` node embeds the question and compares its top cosine
  similarity to the closest knowledge-base chunk with a threshold; below it, the question goes to the bare
  model. On general questions the score rises from 0.33 to 1.00 for both models (+0.67 [+0.67, +0.67],
  30 cases), and it now matches the no-RAG baseline (difference 0.00). On knowledge-base questions it
  costs nothing: router vs plain RAG is -0.002 [-0.005, 0.000] for A and 0.00 [0.00, 0.00] for B, and
  router vs no RAG keeps the gain (+0.63 [+0.58, +0.68] for A, +0.71 [+0.63, +0.80] for B). Routing was
  perfect: no knowledge-base answer (210 for A, 208 for B) and every general answer (90 per model) went
  to the bare model.
  The threshold (0.62) was calibrated on 20 held-out questions not in the dataset: knowledge-base
  similarities were 0.73-0.83 and general ones 0.43-0.51, so any value in the gap separates them. Router
  runs: 600 results, 2 failed after repeated free-tier 503s and 4 had no valid judge verdict.
  Trade-off: a similarity threshold costs no extra LLM call and is deterministic and testable, but it
  depends on the embedding model and must be recalibrated when that changes. An LLM classifier would be
  more semantic, but it adds a call per question and is nondeterministic. Router latency differences are
  dominated by free-tier load and retries, so they are not a finding.
- **Concise prompt vs baseline:** no significant change in judge score (A [-0.10, +0.03], B [-0.03, +0.13]).
  The deterministic format checks pass 100% of the time with the concise prompt, against 53% (A) and 42% (B)
  with the baseline.
- **Model B vs model A:** no significant difference with either prompt ([-0.10, +0.01] and [-0.03, +0.11]).
- **Judge calibration fails:** on 30 blind human labels per rubric version, the judge agreed with the
  human 40% of the time on rubric v1 (Cohen's kappa 0.01) and 50% on v2 (kappa 0.14), which is only
  "slight" agreement. The human test-retest was also low (40% and 60% on 10 relabelled outputs each).
  With one annotator and 3 classes, the judge scores above are **not validated**: they are useful for
  relative comparisons inside this study, not as absolute quality.

Caveats specific to this run:

- All models come from one provider, and the judge belongs to the same family as model A.
- Thinking models ran with `GEMINI_THINKING_LEVEL=minimal`.
- Reranking was lexical.
- Latency reflects free-tier load: about 10% of calls got a temporary 503 and were retried.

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
