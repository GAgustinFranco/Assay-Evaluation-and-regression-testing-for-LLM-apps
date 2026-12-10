# ADR 0004 — Own eval engine and traces, Langfuse as optional export (no LangSmith)

- Status: accepted (T06-T10), recorded at release (T25)
- Date: 2026-12-09

## Context

Assay's core is the evaluation itself: repetitions, deterministic checks, a versioned-rubric judge,
bootstrap confidence intervals, paired comparisons, human calibration and a CI gate. Hosted platforms
(LangSmith, Langfuse, Braintrust) offer datasets, experiments and tracing. The project must cost nothing,
run offline in tests and CI, and show how the evaluation works, not just call it.

## Decision

The eval engine, statistics and traces are our own code and live in our Postgres. Langfuse is an optional
exporter (`app/observability/langfuse.py`, plain httpx to its ingestion API, enabled only when both keys are
set). LangSmith is not used: it is never imported directly and `LANGSMITH_TRACING` is never set.

## Reasons

- The statistics are the product: paired bootstrap CIs, "significant only if the CI excludes 0" and
  judge-vs-human kappa must be inspectable, tested and identical in the API, the web app and the CI gate.
- Offline and free: the fake provider plus SQLite run the whole suite with no account or network.
- Traces in our own tables can be joined with results, labels and RAG steps; any outage of an external
  service must never fail an evaluation (export errors are logged and swallowed).
- Langfuse is open source and self-hostable, so the optional export avoids lock-in; LangSmith would add a
  second, closed tracing path with the same data.

## Consequences

- We maintain UI and storage that a platform would give for free (dashboards, trace viewer).
- Langfuse users get spans for provider calls and RAG steps, but evaluation scores stay in Assay.
- `langgraph` pulls `langsmith` transitively (ADR 0002); it stays inert.
