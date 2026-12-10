# ADR 0003 — pgvector instead of a dedicated vector database

- Status: accepted (T18), recorded at release (T25)
- Date: 2026-12-09

## Context

The RAG pipeline (T18-T20) needs vector search over a small knowledge base (the case study has 9
documents, a few hundred chunks), hybrid with keyword search, plus everything else Assay already stores:
runs, results, traces, labels. Options: pgvector in the existing Postgres, or a dedicated store
(Qdrant, Pinecone, Weaviate) next to it.

## Decision

Use pgvector in the same Postgres. Chunks, their embeddings and their `tsvector` live in one table;
vector and full-text candidates are fused with reciprocal rank fusion in our code (`app/rag/fusion.py`).
The `vector` column has no fixed dimension, so collections embedded with different models share it.

## Reasons

- One database to run, back up, migrate (Alembic) and host for free (Neon includes pgvector).
- Joins and transactions: a RAG trace, its retrieved chunk ids and the eval result are written together;
  scoping by organization/project is the same `WHERE` as everywhere else.
- At this scale an exact scan is milliseconds; a vector DB's strength (ANN over millions of vectors) is unused.
- Tests run on SQLite with a JSON fallback column and BM25 in Python, so the suite stays offline.

## Consequences

- No ANN index yet: an HNSW index needs a fixed dimension (one per embedding model, or a partial index per
  collection). Add it when a collection grows past ~100k chunks.
- Vector search competes with the OLTP workload for the same CPU and memory; a dedicated store would scale it
  independently. Revisit if retrieval latency or load becomes the bottleneck.
