# Assay

**Evaluation and regression testing for LLM apps.**

Assay is like automated tests for AI systems: version datasets and prompts, run models repeatedly,
score answers with deterministic checks and an LLM judge, compare results with confidence intervals,
and block pull requests when quality drops.

> Work in progress. See [`docs/ROADMAP.md`](docs/ROADMAP.md).

## Quick start (development)

```bash
cp .env.example .env
docker compose up -d                       # postgres (pgvector) + redis
(cd apps/api && uv sync && uv run pytest) # API
(cd apps/web && npm ci && npm run dev)     # Web
```
