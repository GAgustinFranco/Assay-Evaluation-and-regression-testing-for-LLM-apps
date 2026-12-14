"""Provider layer tests. All HTTP goes through httpx.MockTransport: no network, no API spend."""

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.providers import ProviderError, UnsupportedOperationError, build_provider, provider_for
from app.providers.fake import FakeProvider
from app.providers.gemini import GeminiProvider
from app.providers.groq import GroqProvider
from app.providers.http import HttpTransport, RetryPolicy, backoff_delay, parse_retry_after
from app.providers.ollama import OllamaProvider
from app.providers.pricing import estimate_cost
from app.providers.rate_limit import RateLimiter

Handler = Callable[[httpx.Request], httpx.Response]


class Recorder:
    """Records requests and replays a scripted list of responses, one per call."""

    def __init__(self, *responses: httpx.Response) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.responses.pop(0)

    def body(self, index: int = 0) -> Any:
        return json.loads(self.requests[index].content)


def make_transport(
    provider: str, handler: Handler, base_url: str = "http://test", **kwargs: Any
) -> tuple[HttpTransport, list[float]]:
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=base_url)
    transport = HttpTransport(provider, client, sleep=fake_sleep, rng=lambda: 1.0, **kwargs)
    return transport, sleeps


# --- Adapters: request shape and parsed metrics -------------------------------------------


async def test_ollama_generate_and_embed() -> None:
    rec = Recorder(
        httpx.Response(
            200, json={"message": {"content": "Paris"}, "prompt_eval_count": 12, "eval_count": 3}
        ),
        httpx.Response(200, json={"embeddings": [[0.1, 0.2], [0.3, 0.4]], "prompt_eval_count": 4}),
    )
    transport, _ = make_transport("ollama", rec)
    provider = OllamaProvider(transport, model="llama3.2:3b", embed_model="nomic-embed-text")

    gen = await provider.generate("Capital of France?", system="Be brief", max_tokens=5)
    emb = await provider.embed(["a", "b"])

    assert rec.requests[0].url.path == "/api/chat"
    assert rec.body(0)["messages"][0] == {"role": "system", "content": "Be brief"}
    assert rec.body(0)["options"] == {"temperature": 0.0, "num_predict": 5}
    assert rec.body(0)["stream"] is False
    assert (gen.text, gen.input_tokens, gen.output_tokens, gen.cost_usd) == ("Paris", 12, 3, 0.0)
    assert gen.latency_ms >= 0
    assert rec.body(1) == {"model": "nomic-embed-text", "input": ["a", "b"]}
    assert emb.vectors == [[0.1, 0.2], [0.3, 0.4]]
    assert emb.input_tokens == 4


async def test_gemini_generate_sends_key_in_header_and_tracks_cost() -> None:
    rec = Recorder(
        httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": "Hel"}, {"text": "lo"}]}}],
                "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 2000},
            },
        )
    )
    transport, _ = make_transport("gemini", rec)
    provider = GeminiProvider(
        transport,
        api_key="secret-key",
        model="gemini-2.5-flash",
        embed_model="gemini-embedding-001",
    )

    gen = await provider.generate("Hi", system="sys", temperature=0.7)

    request = rec.requests[0]
    assert request.url.path == "/models/gemini-2.5-flash:generateContent"
    assert request.headers["x-goog-api-key"] == "secret-key"
    assert "secret-key" not in str(request.url)
    assert rec.body()["systemInstruction"] == {"parts": [{"text": "sys"}]}
    assert rec.body()["generationConfig"] == {"temperature": 0.7}
    assert gen.text == "Hello"
    assert (gen.input_tokens, gen.output_tokens) == (1000, 2000)
    assert gen.cost_usd == pytest.approx(estimate_cost("gemini", "gemini-2.5-flash", 1000, 2000))
    assert gen.cost_usd > 0


async def test_gemini_drops_thought_parts_of_thinking_models() -> None:
    parts = [{"text": "* The user asks 2+2...", "thought": True}, {"text": "Four"}]
    rec = Recorder(httpx.Response(200, json={"candidates": [{"content": {"parts": parts}}]}))
    transport, _ = make_transport("gemini", rec)
    provider = GeminiProvider(transport, api_key="k", model="gemma-4-31b-it", embed_model="e")

    gen = await provider.generate("What is 2+2?")

    assert gen.text == "Four"


async def test_gemini_sends_thinking_level_and_fails_when_reasoning_eats_the_budget() -> None:
    only_thoughts = {
        "candidates": [
            {"content": {"parts": [{"text": "...", "thought": True}]}, "finishReason": "MAX_TOKENS"}
        ]
    }
    rec = Recorder(httpx.Response(200, json=only_thoughts))
    transport, _ = make_transport("gemini", rec)
    provider = GeminiProvider(
        transport,
        api_key="k",
        model="gemma-4-26b-a4b-it",
        embed_model="e",
        thinking_level="minimal",
    )

    with pytest.raises(ProviderError, match="reasoning used the whole max_tokens budget"):
        await provider.generate("Explain", max_tokens=50)

    assert rec.body()["generationConfig"] == {
        "temperature": 0.0,
        "maxOutputTokens": 50,
        "thinkingConfig": {"thinkingLevel": "minimal"},
    }


async def test_gemini_embed_batches_texts() -> None:
    rec = Recorder(
        httpx.Response(200, json={"embeddings": [{"values": [1, 0]}, {"values": [0, 1]}]})
    )
    transport, _ = make_transport("gemini", rec)
    provider = GeminiProvider(transport, api_key="k", model="m", embed_model="gemini-embedding-001")

    emb = await provider.embed(["one", "two"])

    assert rec.requests[0].url.path == "/models/gemini-embedding-001:batchEmbedContents"
    assert len(rec.body()["requests"]) == 2
    assert emb.vectors == [[1.0, 0.0], [0.0, 1.0]]


async def test_gemini_without_candidates_raises() -> None:
    rec = Recorder(httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}}))
    transport, _ = make_transport("gemini", rec)
    provider = GeminiProvider(transport, api_key="k", model="m", embed_model="e")

    with pytest.raises(ProviderError, match="no candidate"):
        await provider.generate("x")


async def test_groq_generate_and_embed_unsupported() -> None:
    rec = Recorder(
        httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "ok"}}],
                "usage": {"prompt_tokens": 7, "completion_tokens": 1},
            },
        )
    )
    transport, _ = make_transport("groq", rec)
    provider = GroqProvider(transport, api_key="gsk", model="llama-3.1-8b-instant")

    gen = await provider.generate("ping", max_tokens=10)

    assert rec.requests[0].url.path == "/chat/completions"
    assert rec.requests[0].headers["Authorization"] == "Bearer gsk"
    assert rec.body()["max_tokens"] == 10
    assert (gen.text, gen.input_tokens, gen.output_tokens) == ("ok", 7, 1)
    with pytest.raises(UnsupportedOperationError):
        await provider.embed(["x"])


# --- Retries, backoff and Retry-After ------------------------------------------------------


def ok_chat() -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": "done"}}]})


async def test_retries_429_and_5xx_with_exponential_backoff() -> None:
    rec = Recorder(httpx.Response(429), httpx.Response(503), httpx.Response(500), ok_chat())
    transport, sleeps = make_transport("groq", rec, policy=RetryPolicy(base_delay_s=1))
    provider = GroqProvider(transport, api_key="k", model="m")

    gen = await provider.generate("x")

    assert gen.text == "done"
    assert len(rec.requests) == 4
    assert sleeps == [1.0, 2.0, 4.0]  # rng=1.0 -> the full jitter ceiling each time


async def test_retry_after_header_is_honored_and_capped() -> None:
    rec = Recorder(
        httpx.Response(429, headers={"Retry-After": "7"}),
        httpx.Response(429, headers={"Retry-After": "9999"}),
        ok_chat(),
    )
    transport, sleeps = make_transport(
        "groq", rec, policy=RetryPolicy(base_delay_s=1, max_retry_after_s=60)
    )
    provider = GroqProvider(transport, api_key="k", model="m")

    await provider.generate("x")

    assert sleeps == [7.0, 60.0]


async def test_gives_up_after_max_attempts() -> None:
    rec = Recorder(*(httpx.Response(429) for _ in range(3)))
    transport, sleeps = make_transport("groq", rec, policy=RetryPolicy(max_attempts=3))
    provider = GroqProvider(transport, api_key="k", model="m")

    with pytest.raises(ProviderError) as info:
        await provider.generate("x")

    assert info.value.status_code == 429
    assert info.value.retryable is True
    assert len(rec.requests) == 3
    assert len(sleeps) == 2


async def test_client_errors_are_not_retried() -> None:
    rec = Recorder(httpx.Response(401, text="bad key"))
    transport, sleeps = make_transport("groq", rec)
    provider = GroqProvider(transport, api_key="k", model="m")

    with pytest.raises(ProviderError) as info:
        await provider.generate("x")

    assert info.value.status_code == 401
    assert info.value.retryable is False
    assert sleeps == []


async def test_network_errors_are_retried() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls  # `nonlocal` lets the inner function rebind the outer variable
        calls += 1
        if calls == 1:
            raise httpx.ConnectError("refused", request=request)
        return ok_chat()

    transport, sleeps = make_transport("groq", handler)
    provider = GroqProvider(transport, api_key="k", model="m")

    assert (await provider.generate("x")).text == "done"
    assert len(sleeps) == 1


def test_backoff_delay_is_jittered_and_capped() -> None:
    policy = RetryPolicy(base_delay_s=1, max_delay_s=5)
    assert backoff_delay(policy, 1, lambda: 0.5) == 0.5
    assert backoff_delay(policy, 3, lambda: 1.0) == 4.0
    assert backoff_delay(policy, 10, lambda: 1.0) == 5.0
    assert backoff_delay(policy, 10, lambda: 0.0) == 0.0


def test_parse_retry_after_seconds_and_http_date() -> None:
    now = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
    assert parse_retry_after("3") == 3.0
    assert parse_retry_after("Thu, 01 Jan 2026 12:00:10 GMT", now=now) == 10.0
    assert parse_retry_after("Thu, 01 Jan 2026 11:00:00 GMT", now=now) == 0.0
    assert parse_retry_after("soon") is None
    assert parse_retry_after(None) is None


# --- Rate limiter -------------------------------------------------------------------------


async def test_rate_limiter_spaces_requests() -> None:
    clock = {"now": 0.0}
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock["now"] += seconds

    limiter = RateLimiter(60, burst=2, clock=lambda: clock["now"], sleep=fake_sleep)

    for _ in range(4):
        await limiter.acquire()

    # 60 rpm = 1 token/second: two burst tokens are free, then one-second waits.
    assert sleeps == pytest.approx([1.0, 1.0])


def test_rate_limiter_rejects_invalid_config() -> None:
    with pytest.raises(ValueError):
        RateLimiter(0)


async def test_transport_acquires_limiter_per_attempt() -> None:
    acquired = 0

    class CountingLimiter(RateLimiter):
        async def acquire(self) -> None:
            nonlocal acquired
            acquired += 1

    rec = Recorder(httpx.Response(503), ok_chat())
    transport, _ = make_transport("groq", rec, limiter=CountingLimiter(60))
    await GroqProvider(transport, api_key="k", model="m").generate("x")

    assert acquired == 2


# --- Fake provider and factory ------------------------------------------------------------


async def test_fake_provider_is_deterministic() -> None:
    a, b = FakeProvider(), FakeProvider()

    gen_a, gen_b = await a.generate("same prompt"), await b.generate("same prompt")
    other = await a.generate("different prompt")
    emb = await a.embed(["text", "text", "other"])

    assert gen_a == gen_b
    assert gen_a.text != other.text
    assert gen_a.cost_usd == 0.0 and gen_a.input_tokens > 0 and gen_a.output_tokens > 0
    assert emb.vectors[0] == emb.vectors[1] != emb.vectors[2]
    assert len(emb.vectors[0]) == 64
    assert sum(x * x for x in emb.vectors[0]) == pytest.approx(1.0)


async def test_fake_provider_canned_responses() -> None:
    fake = FakeProvider(responses={"judge this": '{"score": 1}'})
    assert (await fake.generate("judge this")).text == '{"score": 1}'


async def test_factory_selects_provider_from_settings() -> None:
    settings = Settings(
        _env_file=None,
        llm_provider="groq",
        judge_provider="gemini",
        embedding_provider="ollama",
        groq_api_key=SecretStr("g"),
        gemini_api_key=SecretStr("k"),
    )
    llm = provider_for("llm", settings)
    judge = provider_for("judge", settings, model="gemini-2.5-flash-lite")
    embedder = provider_for("embedding", settings)
    try:
        assert (llm.name, llm.model) == ("groq", "llama-3.1-8b-instant")
        assert (judge.name, judge.model) == ("gemini", "gemini-2.5-flash-lite")
        assert embedder.name == "ollama"
        assert isinstance(build_provider("fake", settings), FakeProvider)
    finally:
        for provider in (llm, judge, embedder):
            await provider.aclose()


def test_factory_requires_api_key() -> None:
    settings = Settings(_env_file=None, llm_provider="gemini", gemini_api_key=None)
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        provider_for("llm", settings)


def test_defaults_use_fake_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("LLM_PROVIDER", "JUDGE_PROVIDER", "EMBEDDING_PROVIDER"):
        monkeypatch.delenv(var, raising=False)
    settings = Settings(_env_file=None)
    assert {settings.llm_provider, settings.judge_provider, settings.embedding_provider} == {"fake"}
