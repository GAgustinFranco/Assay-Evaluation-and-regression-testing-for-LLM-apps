"""Ollama (local models) adapter: POST /api/chat and /api/embed."""

import json
import time
from collections.abc import AsyncIterator, Sequence
from typing import Any

from app.providers.base import (
    Embeddings,
    Generation,
    ProviderError,
    StreamEvent,
    estimate_tokens,
)
from app.providers.http import HttpTransport
from app.providers.pricing import estimate_cost


class OllamaProvider:
    name = "ollama"

    def __init__(self, transport: HttpTransport, *, model: str, embed_model: str) -> None:
        self._http = transport
        self.model = model
        self.embed_model = embed_model

    async def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> Generation:
        payload = self._chat_payload(prompt, system, temperature, max_tokens, stream=False)
        body, latency_ms = await self._http.post_json("/api/chat", payload)
        try:
            text: str = body["message"]["content"]
        except (KeyError, TypeError) as exc:
            raise ProviderError(self.name, "unexpected chat response shape") from exc
        return self._generation(body, prompt, text, latency_ms)

    async def stream(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """`stream: true` makes /api/chat answer NDJSON: one JSON object per line, each with a
        content delta; the last one has `done: true` and the token counts."""
        payload = self._chat_payload(prompt, system, temperature, max_tokens, stream=True)
        started = time.perf_counter()
        parts: list[str] = []
        final: dict[str, Any] = {}
        async for line in self._http.stream_lines("/api/chat", payload):
            try:
                chunk = json.loads(line)
                delta: str = chunk.get("message", {}).get("content", "")
            except (ValueError, AttributeError) as exc:
                raise ProviderError(self.name, "unexpected stream chunk") from exc
            if delta:
                parts.append(delta)
                yield delta
            if chunk.get("done"):
                final = chunk
        latency_ms = (time.perf_counter() - started) * 1000
        yield self._generation(final, prompt, "".join(parts), latency_ms)

    def _chat_payload(
        self,
        prompt: str,
        system: str | None,
        temperature: float,
        max_tokens: int | None,
        *,
        stream: bool,
    ) -> dict[str, Any]:
        messages = [{"role": "system", "content": system}] if system else []
        messages.append({"role": "user", "content": prompt})
        options: dict[str, Any] = {"temperature": temperature}
        if max_tokens is not None:
            options["num_predict"] = max_tokens
        return {"model": self.model, "messages": messages, "stream": stream, "options": options}

    def _generation(
        self, body: dict[str, Any], prompt: str, text: str, latency_ms: float
    ) -> Generation:
        input_tokens = int(body.get("prompt_eval_count") or estimate_tokens(prompt))
        output_tokens = int(body.get("eval_count") or estimate_tokens(text))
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
        payload = {"model": self.embed_model, "input": list(texts)}
        body, latency_ms = await self._http.post_json("/api/embed", payload)
        try:
            vectors = [[float(x) for x in vec] for vec in body["embeddings"]]
        except (KeyError, TypeError) as exc:
            raise ProviderError(self.name, "unexpected embed response shape") from exc
        tokens = int(body.get("prompt_eval_count") or sum(estimate_tokens(t) for t in texts))
        return Embeddings(
            vectors=vectors,
            provider=self.name,
            model=self.embed_model,
            input_tokens=tokens,
            latency_ms=latency_ms,
            cost_usd=estimate_cost(self.name, self.embed_model, tokens),
        )

    async def aclose(self) -> None:
        await self._http.client.aclose()
