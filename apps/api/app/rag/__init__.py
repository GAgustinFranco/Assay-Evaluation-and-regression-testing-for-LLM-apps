"""RAG ingestion and retrieval: chunking, embeddings in pgvector, hybrid search, reranking, metrics.

Pure modules (chunking, lexical, fusion, metrics) have no DB or network access; `store` talks to
the database and `rerank` to an optional local cross-encoder server.
"""
