"""Optional Langfuse export: off by default, never fails a call, groups calls into traces."""

import base64
import json
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.observability.langfuse import INGESTION_PATH, LangfuseExporter, current_trace, trace_scope
from app.providers.fake import FakeProvider
from app.providers.traced import TracedProvider
from app.worker import ProviderCache


def _settings(public: str | None = None, secret: str | None = None) -> Settings:
    return Settings(
        _env_file=None,
        langfuse_public_key=SecretStr(public) if public is not None else None,
        langfuse_secret_key=SecretStr(secret) if secret is not None else None,
    )


def _exporter(handler: Any) -> LangfuseExporter:
    client = httpx.AsyncClient(
        base_url="https://langfuse.test",
        auth=("pk-test", "sk-test"),
        transport=httpx.MockTransport(handler),  # in-memory: no network
    )
    return LangfuseExporter(client)


@pytest.mark.parametrize(("public", "secret"), [(None, None), ("", "")])
async def test_disabled_without_keys_creates_no_client_and_wraps_nothing(
    public: str | None, secret: str | None
) -> None:
    settings = _settings(public, secret)  # ("", "") is what an untouched .env.example gives
    assert not settings.langfuse_enabled
    assert LangfuseExporter.from_settings(settings) is None
    cache = ProviderCache(settings, LangfuseExporter.from_settings(settings))
    assert isinstance(cache.get("fake", "fake-model"), FakeProvider)
    await cache.aclose()


def test_half_configured_keys_are_rejected() -> None:
    with pytest.raises(ValueError, match="LANGFUSE_PUBLIC_KEY"):
        _settings(public="pk-only")


async def test_enabled_exports_generation_with_tokens_and_cost_in_the_scoped_trace() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(207, json={"successes": [], "errors": []})

    exporter = _exporter(handler)
    provider = TracedProvider(FakeProvider(), exporter)
    with trace_scope("run-case", key="run:case:0", metadata={"run_id": "run"}) as trace:
        generation = await provider.generate("What is 2+2?", system="Be brief.")
    assert current_trace() is None  # the scope is restored after the block
    await exporter.aclose()

    assert len(requests) == 1
    request = requests[0]
    assert request.url.path == INGESTION_PATH
    expected_auth = base64.b64encode(b"pk-test:sk-test").decode()
    assert request.headers["authorization"] == f"Basic {expected_auth}"
    batch = json.loads(request.content)["batch"]
    assert [event["type"] for event in batch] == ["trace-create", "generation-create"]
    assert trace.trace_id == uuid.uuid5(uuid.NAMESPACE_URL, "assay:run:case:0").hex
    assert batch[0]["body"] == {
        "id": trace.trace_id,
        "name": "run-case",
        "metadata": {"run_id": "run"},
    }
    body = batch[1]["body"]
    assert body["traceId"] == trace.trace_id
    assert body["model"] == generation.model and body["output"] == generation.text
    assert body["input"][0] == {"role": "system", "content": "Be brief."}
    assert body["usageDetails"] == {
        "input": generation.input_tokens,
        "output": generation.output_tokens,
    }
    assert body["costDetails"] == {"total": generation.cost_usd}


async def test_spans_and_embeddings_are_exported_too() -> None:
    batches: list[list[dict[str, Any]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        batches.append(json.loads(request.content)["batch"])
        return httpx.Response(200, json={"errors": []})

    exporter = _exporter(handler)
    with trace_scope("rag") as trace:
        await TracedProvider(FakeProvider(), exporter).embed(["a", "b"])
        await exporter.span("retrieve", started_at=datetime.now(UTC), output={"chunks": 3})
    await exporter.aclose()

    kinds = [batch[1]["type"] for batch in batches]
    assert kinds == ["generation-create", "span-create"]
    assert all(batch[1]["body"]["traceId"] == trace.trace_id for batch in batches)
    assert batches[1][1]["body"]["output"] == {"chunks": 3}


@pytest.mark.parametrize("failure", ["connect", "server_error", "not_json"])
async def test_export_failures_never_break_the_provider_call(failure: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if failure == "connect":
            raise httpx.ConnectError("langfuse down", request=request)
        if failure == "server_error":
            return httpx.Response(500)
        return httpx.Response(200, content=b"<html>")

    exporter = _exporter(handler)
    generation = await TracedProvider(FakeProvider(), exporter).generate("hello")
    await exporter.aclose()
    assert generation.text.startswith("Fake answer")
