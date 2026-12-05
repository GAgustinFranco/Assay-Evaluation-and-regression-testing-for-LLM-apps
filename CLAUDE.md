# Assay — Evaluation and regression testing for LLM apps

Platform to evaluate LLMs, prompts and RAG pipelines ("automated tests for AI systems"):
datasets, versioned prompts, runs repeated N times, deterministic checks + LLM-as-judge with
versioned rubrics, bootstrap CIs, blind comparator, human review/calibration, GitHub Action gate,
LangGraph RAG pipeline under evaluation, MCP server, optional Langfuse export.
Portfolio project; the owner is new to Python: explain Python idioms briefly while building.

## Stack
- `apps/api`: Python 3.12 + uv, FastAPI, Pydantic v2, pydantic-settings, SQLAlchemy 2 async + Alembic,
  Postgres + pgvector, Redis + ARQ, numpy/scipy/scikit-learn, httpx. ruff + mypy (strict) + pytest.
- `apps/web`: Next.js App Router, React, TypeScript, Recharts, API client generated from OpenAPI.
- `packages/cli`: regression-gate CLI (T17). Infra: docker compose, GitHub Actions.
- Providers swappable via env: Ollama, Gemini free tier, Groq free tier, fake (tests/CI).
  ZERO paid API spend: never use the Claude API or paid APIs. Handle 429 with retries + backoff.
- LangGraph ONLY for RAG/agent flows; its nodes call OUR provider layer. Eval engine, stats and
  calibration never import LangChain/LangGraph. NOT used: LangChain model wrappers, LangSmith,
  Qdrant/Pinecone, MinIO/S3. Own traces always in Postgres; Langfuse is optional export.

## Commands
- Infra: `docker compose up -d` (postgres+pgvector, redis)
- API (in `apps/api`): `uv sync`, `uv run ruff check .`, `uv run ruff format .`, `uv run mypy`,
  `uv run pytest`, `uv run uvicorn app.main:app --reload`
- Web (in `apps/web`): `npm ci`, `npm run lint`, `npm run typecheck`, `npm test`, `npm run dev`

## Conventions
- Type hints everywhere; small focused modules; no premature abstractions or unneeded deps.
- Tests for important logic; the fake provider keeps tests deterministic and offline.
- Conventional Commits. Branches: `feat/<id>-<slug>` (e.g. `feat/t05-provider-layer`).

## Language
- Chat with the owner in Spanish. EVERYTHING in the repo is English (code, comments, docs, UI, seeds).

## Mandatory workflow (one task per session)
1. Work ONLY on the task named (e.g. "Execute T05 per docs/ROADMAP.md"). Never start others.
2. First run only `git branch --show-current`. If on `main`, STOP and ask the owner to create
   the branch (suggest its name).
3. NEVER run git write commands (checkout, branch, add, commit, push, merge, rebase, reset) and
   never create/merge anything with `gh`. The owner does all git work manually.
   Never run `scripts/finish-task.sh`.
4. Read only the files you need; do not scan the whole repo.
5. Implement with tests; run lint, type-check and tests for what you touched.
6. Before finishing: tick the task in `docs/ROADMAP.md` and add its entry to `docs/LEARNING_LOG.md`
   (max 6 lines: concepts, one trade-off, one interview Q + short answer).
7. Final reply in Spanish: a) summary (max 6 lines, how to run/test) b) 2-3 interview concepts
   c) commit message (Conventional Commits, one line) d) PR title + 2-line body
   e) next task + branch name, asking: "Want to continue with <next task>? Create the branch from
   an updated main, then open a NEW session and send: Execute <ID> per docs/ROADMAP.md".
8. Never start the next task in the same session, even if asked to "continue".

## Saving tokens
- Full spec lives in `docs/ROADMAP.md`. Don't paste whole logs: show only the relevant error.
- Small focused diffs; no unrequested refactors or extra docs.
