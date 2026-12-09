"""Groq (free tier) adapter over its OpenAI-compatible chat completions API."""

import json
import time
from collections.abc import AsyncIterator, Sequence
from typing import Any

from app.providers.base import (
    Embeddings,
    Generation,
    ProviderError,
    StreamEvent,
    UnsupportedOperationError,
    estimate_tokens,
)
from app.providers.http import HttpTransport, sse_data
from app.providers.pricing import estimate_cost


class GroqProvider:
    name = "groq"

    def __init__(self, transport: HttpTransport, *, api_key: str, model: str) -> None:
        self._http = transport
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self.model = model

    async def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> Generation:
        payload = self._payload(prompt, system, temperature, max_tokens)
        body, latency_ms = await self._http.post_json("/chat/completions", payload, self._headers)
        try:
            text: str = body["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(self.name, "unexpected chat response shape") from exc
        return self._generation(body.get("usage") or {}, prompt, text, latency_ms)

    async def stream(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """OpenAI-style SSE: `data: {chunk}` lines with `choices[0].delta.content`, ending with
        `data: [DONE]`. `include_usage` adds a final chunk with token usage (Groq also sends it
        as `x_groq.usage` on the last content chunk)."""
        payload = self._payload(prompt, system, temperature, max_tokens)
        payload["stream"] = True
        payload["stream_options"] = {"include_usage": True}
        started = time.perf_counter()
        parts: list[str] = []
        usage: dict[str, Any] = {}
        async for line in self._http.stream_lines("/chat/completions", payload, self._headers):
            data = sse_data(line)
            if not data:
                continue
            if data == "[DONE]":
                break
            try:
                chunk = json.loads(data)
                choices = chunk.get("choices") or []
                # The usage-only chunk has an empty `choices` list.
                delta: str = ""
                if choices:
                    delta = (choices[0].get("delta") or {}).get("content") or ""
            except (ValueError, IndexError, TypeError, AttributeError) as exc:
                raise ProviderError(self.name, "unexpected stream chunk") from exc
            usage = chunk.get("usage") or (chunk.get("x_groq") or {}).get("usage") or usage
            if delta:
                parts.append(delta)
                yield delta
        latency_ms = (time.perf_counter() - started) * 1000
        yield self._generation(usage, prompt, "".join(parts), latency_ms)

    def _payload(
        self, prompt: str, system: str | None, temperature: float, max_tokens: int | None
    ) -> dict[str, Any]:
        messages = [{"role": "system", "content": system}] if system else []
        messages.append({"role": "user", "content": prompt})
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        return payload

    def _generation(
        self, usage: dict[str, Any], prompt: str, text: str, latency_ms: float
    ) -> Generation:
        input_tokens = int(usage.get("prompt_tokens") or estimate_tokens(prompt))
        output_tokens = int(usage.get("completion_tokens") or estimate_tokens(text))
        return Generation(
            text=text,
            provider=self.name,
            model=self.model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_ms=latency_ms,
            cost_usd=estimate_cost(self.name, self.model, input_tokens, output_tokens),
        )

    async def embed(self, texts: Sequence[str]) -> Embeddings:
        raise UnsupportedOperationError(
            self.name, "Groq has no embeddings API; set EMBEDDING_PROVIDER to ollama/gemini/fake"
        )

    async def aclose(self) -> None:
        await self._http.client.aclose()
