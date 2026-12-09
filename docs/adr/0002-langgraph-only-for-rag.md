# ADR 0002 — LangGraph only for the RAG pipeline

- Status: accepted (T19), amended (T20)
- Date: 2026-12-08

## Context

T19 adds a RAG pipeline with a loop: rewrite query → retrieve → rerank → generate with citations
→ verify groundedness, and go back to rewrite (at most twice) when the answer is not grounded.
The rest of Assay (eval engine, checks, judge, stats, calibration, CI gate) is straight-line
code: run cases, score them, aggregate. The question is where an orchestration framework helps.

## Decision

Use LangGraph (`StateGraph`) for the RAG/agent flows only (`app/rag/pipeline.py`, later T23).
Every node body is our own code: model calls go through our provider layer (`Provider.generate`
/ `embed`), retrieval reuses `app/rag/store.py`. No LangChain model wrappers, no LangSmith.
`app/services/*` and the worker must never import LangGraph/LangChain; a test enforces it.

## Reasons

- A cyclic flow with a conditional edge is exactly what a state graph models well: the topology
  is declared in one place, the state is typed (`TypedDict` + reducers), and LangGraph's
  `recursion_limit` is a second guard against runaway loops behind our own retry cap.
- Keeping model calls in our provider layer preserves what the evals depend on: the fake
  provider for offline tests, retries/backoff on 429s, token and cost accounting, Langfuse export.
- The eval engine and stats are plain functions; a framework there would add indirection and a
  heavy dependency to the code that most needs to be easy to read and reproduce.
- Traces are ours: each node is timed and stored in Postgres (`rag_trace_steps`); Langfuse only
  receives an optional copy as spans.

## Consequences

- `langgraph` pulls `langchain-core` and `langsmith` transitively. We never use them directly
  and never set `LANGSMITH_TRACING`, so nothing is sent to LangSmith.
- A small custom loop would also work for one graph; LangGraph pays off once T23 adds an agent
  with tool calls and human approval (interrupts, checkpoints).
- Upgrading LangGraph can change its typing; node functions are typed with a small `Protocol`.

## Amendment (T20): RAG as an eval-run target

Runs can now target the RAG pipeline, so the worker process necessarily executes LangGraph code.
The boundary moves from "the worker never loads LangGraph" to "the eval engine never depends on
it": `app/services/rag_eval.py` defines a `RagTarget` protocol and a plain `RagAnswer`;
`app/rag/target.py` adapts `RagPipeline` to it; the worker (composition root) builds that adapter
and injects it into `execute_case`. The guard test now forbids `app/services/*` from importing
anything under `app.rag`, and the worker from importing LangGraph/LangChain or the pipeline
module directly (it may import the adapter). Tests inject a fake target, so the engine's tests
stay independent of LangGraph.

## Amendment (T23): tool-using agent

`app/agent/` holds the second LangGraph flow: plan -> (approve) -> act, where `approve` uses
`interrupt()` so sensitive tools wait for a human decision. Its planner calls our provider layer.
Same boundary as RAG: `app/services/agent_eval.py` defines an `AgentTarget` protocol and a plain
`AgentTrace`; `app/agent/target.py` adapts the graph; the guard test also forbids services from
importing `app.agent`.
