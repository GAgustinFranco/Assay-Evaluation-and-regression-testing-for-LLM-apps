"""RAG API: collections, ingestion (JSON + raw upload), hybrid search, evaluation, roles, tenancy.

Runs on SQLite with the fake embedder and fake reranker: the vector and full-text retrievers use
their offline fallbacks (numpy cosine, BM25), so results are deterministic.
"""

import uuid
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select, update

from app.models import RagChunk, RagCollection
from tests.conftest import register
from tests.test_tenancy_api import _join, _project

CORPUS = {
    "refunds": "Refunds are issued within 14 days of purchase. Contact support to request one.",
    "shipping": "Standard shipping takes 3 to 5 business days. Express delivery costs extra.",
    "passwords": "Forgot your password? Reset it from the login page with your email address.",
    "warranty": "Every device has a two year warranty covering manufacturing defects.",
}


@pytest.fixture
async def owner(api: AsyncClient) -> dict[str, Any]:
    user = await register(api, "owner@acme.com")
    user["project_id"] = await _project(api, user)
    return user


async def _collection(api: AsyncClient, user: dict[str, Any], **body: Any) -> str:
    response = await api.post(
        f"/projects/{user['project_id']}/rag/collections",
        json={"name": "kb", **body},
        headers=user["headers"],
    )
    assert response.status_code == 201, response.text
    collection_id: str = response.json()["id"]
    return collection_id


async def _ingest_corpus(api: AsyncClient, user: dict[str, Any], base: str) -> dict[str, str]:
    ids: dict[str, str] = {}
    for title, content in CORPUS.items():
        response = await api.post(
            f"{base}/documents", json={"title": title, "content": content}, headers=user["headers"]
        )
        assert response.status_code == 201, response.text
        ids[title] = response.json()["id"]
    return ids


async def test_ingest_chunks_and_embeds_documents(api: AsyncClient, owner: dict[str, Any]) -> None:
    pid, headers = owner["project_id"], owner["headers"]
    cid = await _collection(api, owner, chunking="fixed", chunk_size=60, chunk_overlap=10)
    base = f"/projects/{pid}/rag/collections/{cid}"

    content = CORPUS["refunds"] + " " + CORPUS["shipping"]
    response = await api.post(
        f"{base}/documents", json={"title": "faq", "content": content}, headers=headers
    )
    assert response.status_code == 201, response.text
    document = response.json()
    assert len(content) == 154
    assert document["chunk_count"] == 3  # windows start at 0, 50 and 100 (step = 60 - 10)

    chunks = (await api.get(f"{base}/documents/{document['id']}/chunks", headers=headers)).json()
    assert [c["position"] for c in chunks] == [0, 1, 2]
    for chunk in chunks:
        assert content[chunk["start_char"] : chunk["end_char"]] == chunk["content"]
    assert chunks[1]["start_char"] < chunks[0]["end_char"]  # overlapping windows

    collection = (await api.get(base, headers=headers)).json()
    assert collection["embedding_provider"] == "fake"
    assert collection["dimensions"] == 64  # pinned by the first document

    duplicate = await api.post(
        f"{base}/documents", json={"title": "again", "content": content}, headers=headers
    )
    assert duplicate.status_code == 409


async def test_raw_upload_and_validation(api: AsyncClient, owner: dict[str, Any]) -> None:
    pid, headers = owner["project_id"], owner["headers"]
    base = f"/projects/{pid}/rag/collections/{await _collection(api, owner)}"
    upload = f"{base}/documents/upload"

    markdown = "# Guide\n\nUse the dashboard.\n".encode("utf-8-sig")
    response = await api.post(
        upload,
        params={"title": "guide.md"},
        content=markdown,
        headers={**headers, "Content-Type": "text/markdown"},
    )
    assert response.status_code == 201, response.text
    assert response.json()["title"] == "guide.md"

    bad = await api.post(upload, params={"title": "x"}, content=b"\xff\xfe\x00", headers=headers)
    assert bad.status_code == 422
    empty = await api.post(upload, params={"title": "x"}, content=b"  \n", headers=headers)
    assert empty.status_code == 422

    invalid = await api.post(
        f"/projects/{pid}/rag/collections",
        json={"name": "bad", "chunking": "fixed", "chunk_size": 100, "chunk_overlap": 100},
        headers=headers,
    )
    assert invalid.status_code == 422
    taken = await api.post(f"/projects/{pid}/rag/collections", json={"name": "kb"}, headers=headers)
    assert taken.status_code == 409


async def test_search_modes_rerank_and_delete(
    api: AsyncClient, owner: dict[str, Any], db_app: FastAPI
) -> None:
    pid, headers = owner["project_id"], owner["headers"]
    base = f"/projects/{pid}/rag/collections/{await _collection(api, owner)}"
    ids = await _ingest_corpus(api, owner, base)

    # The fake embedder maps equal texts to equal vectors: an exact copy is the nearest neighbour.
    vector = await api.post(
        f"{base}/search",
        json={"query": CORPUS["warranty"], "mode": "vector", "rerank": False, "k": 1},
        headers=headers,
    )
    hit = vector.json()[0]
    assert hit["document_title"] == "warranty"
    assert hit["vector_rank"] == 1 and hit["fulltext_rank"] is None
    assert hit["rerank_score"] is None

    hybrid = await api.post(
        f"{base}/search", json={"query": "how long do refunds take?", "k": 2}, headers=headers
    )
    assert hybrid.status_code == 200, hybrid.text
    top = hybrid.json()[0]
    assert top["document_title"] == "refunds"
    assert top["fulltext_rank"] == 1 and top["vector_rank"] is not None
    assert top["score"] == top["rerank_score"] > 0

    fulltext = await api.post(
        f"{base}/search", json={"query": "zebra", "mode": "fulltext"}, headers=headers
    )
    assert fulltext.json() == []

    deleted = await api.delete(f"{base}/documents/{ids['refunds']}", headers=headers)
    assert deleted.status_code == 204
    async with db_app.state.sessionmaker() as session:
        assert await session.scalar(select(func.count()).select_from(RagChunk)) == 3
    after = await api.post(f"{base}/search", json={"query": "refunds"}, headers=headers)
    assert "refunds" not in {h["document_title"] for h in after.json()}


async def test_evaluate_reports_recall_at_k_per_mode(
    api: AsyncClient, owner: dict[str, Any]
) -> None:
    pid, headers = owner["project_id"], owner["headers"]
    base = f"/projects/{pid}/rag/collections/{await _collection(api, owner)}"
    ids = await _ingest_corpus(api, owner, base)
    cases = [
        {"query": "When are refunds issued?", "relevant_document_ids": [ids["refunds"]]},
        {"query": "express shipping business days", "relevant_document_ids": [ids["shipping"]]},
        {"query": "reset my password", "relevant_document_ids": [ids["passwords"]]},
        {"query": "warranty defects", "relevant_document_ids": [ids["warranty"]]},
    ]
    response = await api.post(
        f"{base}/evaluate", json={"cases": cases, "ks": [4, 1, 1]}, headers=headers
    )
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["ks"] == [1, 4]
    modes = report["modes"]
    assert set(modes) == {"vector", "fulltext", "hybrid", "hybrid_rerank"}
    for mode in ("fulltext", "hybrid_rerank"):
        assert modes[mode]["recall_at_k"]["1"] == 1.0
        assert modes[mode]["mrr"] == 1.0
    # With 4 single-chunk documents every mode finds everything by k=4.
    assert all(m["recall_at_k"]["4"] == 1.0 for m in modes.values())
    assert report["cases"][0]["retrieved_document_ids"]["fulltext"][0] == ids["refunds"]

    unknown = await api.post(
        f"{base}/evaluate",
        json={"cases": [{"query": "x", "relevant_document_ids": [str(uuid.uuid4())]}]},
        headers=headers,
    )
    assert unknown.status_code == 422


async def test_embedding_model_change_is_rejected(
    api: AsyncClient, owner: dict[str, Any], db_app: FastAPI
) -> None:
    pid, headers = owner["project_id"], owner["headers"]
    cid = await _collection(api, owner)
    async with db_app.state.sessionmaker() as session:
        await session.execute(
            update(RagCollection)
            .where(RagCollection.id == uuid.UUID(cid))
            .values(embedding_model="nomic-embed-text")
        )
        await session.commit()
    base = f"/projects/{pid}/rag/collections/{cid}"
    response = await api.post(
        f"{base}/documents", json={"title": "t", "content": "text"}, headers=headers
    )
    assert response.status_code == 409
    assert "nomic-embed-text" in response.json()["detail"]


async def test_roles_and_tenancy(api: AsyncClient, owner: dict[str, Any]) -> None:
    pid = owner["project_id"]
    base = f"/projects/{pid}/rag/collections/{await _collection(api, owner)}"
    viewer = await _join(api, owner, "viewer@acme.com", "viewer")

    assert (await api.get(base, headers=viewer["headers"])).status_code == 200
    denied = await api.post(
        f"{base}/documents", json={"title": "t", "content": "c"}, headers=viewer["headers"]
    )
    assert denied.status_code == 403
    searched = await api.post(f"{base}/search", json={"query": "q"}, headers=viewer["headers"])
    assert searched.status_code == 200

    stranger = await register(api, "eve@evil.com", org="Evil")
    assert (await api.get(base, headers=stranger["headers"])).status_code == 404
