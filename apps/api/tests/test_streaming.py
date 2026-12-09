"""Provider streaming: NDJSON/SSE parsing per adapter and retry-before-first-token in the
transport. All HTTP goes through httpx.MockTransport: no network, no API spend."""

import json
from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpx
import pytest

from app.providers.base import Generation, Provider, ProviderError, StreamEvent
from app.providers.fake import FakeProvider
from app.providers.gemini import GeminiProvider
from app.providers.groq import GroqProvider
from app.providers.ollama import OllamaProvider
from app.providers.pricing import estimate_cost
from tests.test_providers import Recorder, make_transport


def ndjson(*objects: dict[str, Any]) -> bytes:
    return "".join(json.dumps(o) + "\n" for o in objects).encode()


def sse(*payloads: dict[str, Any] | str) -> bytes:
    lines = [p if isinstance(p, str) else json.dumps(p) for p in payloads]
    return "".join(f"data: {line}\n\n" for line in lines).encode()


async def collect(provider: Provider, prompt: str = "Hi", **kwargs: Any) -> list[StreamEvent]:
    return [event async for event in provider.stream(prompt, **kwargs)]


def split(events: list[StreamEvent]) -> tuple[list[str], Generation]:
    """(text deltas, final generation); asserts the final event is the only Generation."""
    *deltas, final = events
    assert isinstance(final, Generation)
    assert all(isinstance(d, str) for d in deltas)
    return [str(d) for d in deltas], final


async def test_fake_stream_matches_generate() -> None:
    provider = FakeProvider()
    deltas, final = split(await collect(provider, "What is the capital of France?"))
    assert len(deltas) > 3
    assert "".join(deltas) == final.text
    assert final == await provider.generate("What is the capital of France?")


async def test_ollama_streams_ndjson_and_reads_final_counts() -> None:
    body = ndjson(
        {"message": {"content": "Par"}, "done": False},
        {"message": {"content": "is"}, "done": False},
        {"message": {"content": ""}, "done": True, "prompt_eval_count": 9, "eval_count": 2},
    )
    rec = Recorder(httpx.Response(200, content=body))
    transport, _ = make_transport("ollama", rec)
    provider = OllamaProvider(transport, model="llama3.2:3b", embed_model="e")

    deltas, final = split(await collect(provider, system="Be brief", max_tokens=4))

    assert rec.body()["stream"] is True
    assert rec.body()["options"] == {"temperature": 0.0, "num_predict": 4}
    assert deltas == ["Par", "is"]
    assert (final.text, final.input_tokens, final.output_tokens) == ("Paris", 9, 2)
    assert final.cost_usd == 0.0


async def test_gemini_streams_sse_with_cumulative_usage() -> None:
    def chunk(text: str, out_tokens: int) -> dict[str, Any]:
        return {
            "candidates": [{"content": {"parts": [{"text": text}]}}],
            "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": out_tokens},
        }

    rec = Recorder(httpx.Response(200, content=sse(chunk("Hel", 1), chunk("lo", 2))))
    transport, _ = make_transport("gemini", rec)
    provider = GeminiProvider(transport, api_key="k", model="gemini-2.5-flash", embed_model="e")

    deltas, final = split(await collect(provider))

    request = rec.requests[0]
    assert request.url.path == "/models/gemini-2.5-flash:streamGenerateContent"
    assert request.url.params["alt"] == "sse"
    assert deltas == ["Hel", "lo"]
    assert (final.text, final.input_tokens, final.output_tokens) == ("Hello", 100, 2)
    assert final.cost_usd == pytest.approx(estimate_cost("gemini", "gemini-2.5-flash", 100, 2))


async def test_gemini_stream_without_text_raises() -> None:
    blocked = {"promptFeedback": {"blockReason": "SAFETY"}}
    rec = Recorder(httpx.Response(200, content=sse(blocked)))
    transport, _ = make_transport("gemini", rec)
    provider = GeminiProvider(transport, api_key="k", model="m", embed_model="e")

    with pytest.raises(ProviderError, match="no candidate"):
        await collect(provider)


async def test_groq_streams_openai_sse_and_usage_chunk() -> None:
    body = sse(
        {"choices": [{"delta": {"role": "assistant"}}]},
        {"choices": [{"delta": {"content": "o"}}]},
        {"choices": [{"delta": {"content": "k"}}]},
        {"choices": [], "usage": {"prompt_tokens": 20, "completion_tokens": 2}},
        "[DONE]",
    )
    rec = Recorder(httpx.Response(200, content=body))
    transport, _ = make_transport("groq", rec)
    provider = GroqProvider(transport, api_key="k", model="llama-3.1-8b-instant")

    deltas, final = split(await collect(provider))

    assert rec.body()["stream"] is True
    assert rec.body()["stream_options"] == {"include_usage": True}
    assert deltas == ["o", "k"]
    assert (final.text, final.input_tokens, final.output_tokens) == ("ok", 20, 2)
    assert final.cost_usd > 0


async def test_stream_retries_429_before_first_token() -> None:
    ok = sse({"choices": [{"delta": {"content": "hi"}}]}, "[DONE]")
    rec = Recorder(
        httpx.Response(429, headers={"Retry-After": "3"}),
        httpx.Response(503),
        httpx.Response(200, content=ok),
    )
    transport, sleeps = make_transport("groq", rec)
    provider = GroqProvider(transport, api_key="k", model="m")

    deltas, final = split(await collect(provider))

    assert len(rec.requests) == 3
    assert sleeps == [3.0, 1.0]  # Retry-After honored, then backoff (rng=1.0 -> 0.5 * 2^1)
    assert (deltas, final.text) == (["hi"], "hi")


async def test_stream_client_error_is_not_retried() -> None:
    rec = Recorder(httpx.Response(401, text="bad key"))
    transport, sleeps = make_transport("groq", rec)
    provider = GroqProvider(transport, api_key="k", model="m")

    with pytest.raises(ProviderError, match="HTTP 401") as info:
        await collect(provider)
    assert info.value.status_code == 401
    assert sleeps == []


class _BreaksAfterFirstLine(httpx.AsyncByteStream):
    """A response body that sends one line, then drops the connection."""

    def __init__(self, first: bytes) -> None:
        self.first = first

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield self.first
        raise httpx.ReadError("connection reset")


async def test_stream_error_after_first_token_is_not_retried() -> None:
    first = ndjson({"message": {"content": "Par"}, "done": False})
    responses: Iterator[httpx.Response] = iter(
        [httpx.Response(200, stream=_BreaksAfterFirstLine(first))]
    )
    transport, sleeps = make_transport("ollama", lambda _request: next(responses))
    provider = OllamaProvider(transport, model="m", embed_model="e")

    events: list[StreamEvent] = []
    with pytest.raises(ProviderError, match="stream interrupted"):
        async for event in provider.stream("Hi"):
            events.append(event)
    assert events == ["Par"]  # the token already sent is not duplicated by a retry
    assert sleeps == []
