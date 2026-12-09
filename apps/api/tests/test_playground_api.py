"""Playground SSE endpoint: streams tokens then a final done/error event; roles and tenancy."""

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.api.playground import ProviderFactory, get_provider_factory
from app.core.config import ProviderName
from app.providers.base import Provider, ProviderError, StreamEvent
from app.providers.fake import FakeProvider
from app.services.playground import sse_event, stream_completion
from tests.conftest import register
from tests.test_tenancy_api import _join, _project


def parse_sse(body: str) -> list[tuple[str, dict[str, Any]]]:
    """[(event name, JSON data)] from an SSE body."""
    events = []
    for block in body.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((fields["event"], json.loads(fields["data"])))
    return events


class BrokenProvider(FakeProvider):
    """Sends one token, then fails like a provider dropping the stream."""

    def __init__(self) -> None:
        super().__init__()
        self.closed = False

    async def stream(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> AsyncIterator[StreamEvent]:
        yield "Hel"
        raise ProviderError("fake", "stream interrupted", retryable=True)

    async def aclose(self) -> None:
        self.closed = True


@pytest.fixture
def built(db_app: FastAPI) -> list[tuple[str, str]]:
    """Overrides the provider factory with an unpaced FakeProvider and records (name, model)."""
    calls: list[tuple[str, str]] = []

    def factory() -> ProviderFactory:
        def build(name: ProviderName, model: str) -> Provider:
            calls.append((name, model))
            return FakeProvider(model=model)

        return build

    db_app.dependency_overrides[get_provider_factory] = factory
    return calls


@pytest.fixture
async def owner(api: AsyncClient) -> dict[str, Any]:
    user = await register(api, "owner@acme.com")
    user["project_id"] = await _project(api, user)
    return user


def _url(user: dict[str, Any]) -> str:
    return f"/projects/{user['project_id']}/playground/stream"


async def test_streams_tokens_then_done_with_tokens_and_cost(
    api: AsyncClient, owner: dict[str, Any], built: list[tuple[str, str]]
) -> None:
    response = await api.post(
        _url(owner),
        json={"template": "Capital of {{ country }}?", "variables": {"country": "France"}},
        headers=owner["headers"],
    )

    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(response.text)
    names = [name for name, _ in events]
    assert names[-1] == "done" and set(names[:-1]) == {"token"} and len(names) > 2
    done = events[-1][1]
    expected = await FakeProvider().generate("Capital of France?")
    assert "".join(data["text"] for _, data in events[:-1]) == expected.text == done["text"]
    assert (done["input_tokens"], done["output_tokens"]) == (
        expected.input_tokens,
        expected.output_tokens,
    )
    assert done["cost_usd"] == 0.0
    assert done["ttft_ms"] is not None
    assert built == [("fake", "fake-model")]  # LLM_PROVIDER and its default model


async def test_uses_saved_prompt_version_and_model_override(
    api: AsyncClient, owner: dict[str, Any], built: list[tuple[str, str]]
) -> None:
    created = await api.post(
        f"/projects/{owner['project_id']}/prompts",
        json={"name": "qa", "template": "Q: {{ q }}"},
        headers=owner["headers"],
    )
    prompt_id = created.json()["id"]

    response = await api.post(
        _url(owner),
        json={"prompt_id": prompt_id, "variables": {"q": "2+2"}, "model": "fake-big"},
        headers=owner["headers"],
    )

    done = parse_sse(response.text)[-1][1]
    assert done["text"] == (await FakeProvider(model="fake-big").generate("Q: 2+2")).text
    assert done["model"] == "fake-big"
    assert built == [("fake", "fake-big")]


async def test_input_errors_are_http_errors(
    api: AsyncClient, owner: dict[str, Any], built: list[tuple[str, str]]
) -> None:
    url, headers = _url(owner), owner["headers"]
    both = await api.post(
        url, json={"template": "x", "prompt_id": owner["project_id"]}, headers=headers
    )
    neither = await api.post(url, json={}, headers=headers)
    bad_vars = await api.post(url, json={"template": "{{ a }}", "variables": {}}, headers=headers)
    missing = await api.post(url, json={"prompt_id": owner["project_id"]}, headers=headers)

    assert [r.status_code for r in (both, neither, bad_vars, missing)] == [422, 422, 422, 404]
    assert "missing variables: a" in bad_vars.json()["detail"]
    assert built == []  # rejected before any provider is built


async def test_missing_api_key_is_422_with_real_factory(
    api: AsyncClient, owner: dict[str, Any]
) -> None:
    response = await api.post(
        _url(owner), json={"template": "x", "provider": "groq"}, headers=owner["headers"]
    )
    assert response.status_code == 422
    assert "GROQ_API_KEY" in response.json()["detail"]


async def test_viewer_and_other_tenants_cannot_stream(
    api: AsyncClient, owner: dict[str, Any], built: list[tuple[str, str]]
) -> None:
    viewer = await _join(api, owner, "viewer@acme.com", "viewer")
    outsider = await register(api, "eve@evil.com", org="Evil")
    body = {"template": "hi"}

    as_viewer = await api.post(_url(owner), json=body, headers=viewer["headers"])
    as_outsider = await api.post(_url(owner), json=body, headers=outsider["headers"])
    anonymous = await api.post(_url(owner), json=body)

    assert [r.status_code for r in (as_viewer, as_outsider, anonymous)] == [403, 404, 401]
    assert built == []


async def test_provider_failure_mid_stream_becomes_error_event() -> None:
    provider = BrokenProvider()
    chunks = [chunk async for chunk in stream_completion(provider, "hi")]

    events = parse_sse("".join(chunks))
    assert events == [
        ("token", {"text": "Hel"}),
        ("error", {"detail": "fake: stream interrupted", "retryable": True}),
    ]
    assert provider.closed


async def test_ttft_uses_injected_clock() -> None:
    ticks = iter([10.0, 10.25, 11.0])  # start, first token, done
    chunks = [
        chunk
        async for chunk in stream_completion(FakeProvider(), "hi there", clock=lambda: next(ticks))
    ]
    done = parse_sse("".join(chunks))[-1][1]
    assert done["ttft_ms"] == pytest.approx(250.0)
    assert done["total_ms"] == pytest.approx(1000.0)


def test_sse_event_keeps_newlines_inside_json() -> None:
    message = sse_event("token", {"text": "a\nb"})
    assert message == 'event: token\ndata: {"text": "a\\nb"}\n\n'
