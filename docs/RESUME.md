# Resume bullets

Pick 3-4; numbers come from the repository (adjust if it changes).

- Built **Assay**, an evaluation and regression-testing platform for LLM apps (FastAPI, SQLAlchemy async,
  Postgres + pgvector, Redis/ARQ, Next.js/TypeScript): versioned datasets and prompts, repeated runs,
  deterministic checks and an LLM judge with versioned rubrics.
- Implemented the statistics layer from scratch: bootstrap confidence intervals, paired per-case run
  comparisons and judge calibration against blind human labels (agreement, Cohen's kappa, test-retest).
- Shipped a CI regression gate (Python CLI + composite GitHub Action) that runs a dataset on each pull
  request, compares it with `main` and fails the build on a statistically meaningful quality drop.
- Evaluated a LangGraph RAG pipeline (hybrid pgvector + full-text retrieval, reranking, cited answers with a
  groundedness loop) and a tool-using agent with human-approval interrupts, keeping the eval engine
  framework-free behind small protocols enforced by tests.
- Kept the project at zero API spend with a swappable provider layer (Ollama, Gemini and Groq free tiers,
  deterministic fake provider for offline tests), retries with backoff on rate limits and ~290 automated
  API tests under strict mypy; demo deployable on free tiers only (Render, Neon, Vercel).
- Exposed evaluations to AI agents through an MCP server and added a streaming (SSE) playground.
