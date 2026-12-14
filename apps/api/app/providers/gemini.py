"""Google Gemini (free tier) adapter over the REST API: generateContent and batchEmbedContents."""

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
from app.providers.http import HttpTransport, sse_data
from app.providers.pricing import estimate_cost


class GeminiProvider:
    name = "gemini"

    def __init__(
        self,
        transport: HttpTransport,
        *,
        api_key: str,
        model: str,
        embed_model: str,
        thinking_level: str | None = None,
    ) -> None:
        self._http = transport
        # Sent as a header, never in the URL, so it cannot leak into logs or error messages.
        self._headers = {"x-goog-api-key": api_key}
        self.model = model
        self.embed_model = embed_model
        self._thinking_level = thinking_level

    async def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> Generation:
        payload = self._payload(prompt, system, temperature, max_tokens)
        body, latency_ms = await self._http.post_json(
            f"/models/{self.model}:generateContent", payload, self._headers
        )
        try:
            text = self._candidate_text(body)
        except (KeyError, IndexError, TypeError) as exc:
            # No candidates usually means the prompt was blocked by safety filters.
            raise ProviderError(self.name, "response has no candidate text") from exc
        if not text and body["candidates"][0].get("finishReason") == "MAX_TOKENS":
            # A thinking model spent the whole budget reasoning: fail visibly, never judge "".
            raise ProviderError(self.name, "no answer: reasoning used the whole max_tokens budget")
        return self._generation(body.get("usageMetadata") or {}, prompt, text, latency_ms)

    async def stream(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """`streamGenerateContent?alt=sse` sends SSE `data:` lines, each a partial response with
        new text; `usageMetadata` is cumulative, so the last one seen holds the totals."""
        payload = self._payload(prompt, system, temperature, max_tokens)
        started = time.perf_counter()
        parts: list[str] = []
        usage: dict[str, Any] = {}
        async for line in self._http.stream_lines(
            f"/models/{self.model}:streamGenerateContent?alt=sse", payload, self._headers
        ):
            data = sse_data(line)
            if not data:
                continue
            try:
                chunk = json.loads(data)
                delta = self._candidate_text(chunk) if chunk.get("candidates") else ""
            except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
                raise ProviderError(self.name, "unexpected stream chunk") from exc
            usage = chunk.get("usageMetadata") or usage
            if delta:
                parts.append(delta)
                yield delta
        if not parts:
            raise ProviderError(self.name, "stream has no candidate text")
        latency_ms = (time.perf_counter() - started) * 1000
        yield self._generation(usage, prompt, "".join(parts), latency_ms)

    def _payload(
        self, prompt: str, system: str | None, temperature: float, max_tokens: int | None
    ) -> dict[str, Any]:
        config: dict[str, Any] = {"temperature": temperature}
        if max_tokens is not None:
            config["maxOutputTokens"] = max_tokens
        if self._thinking_level:
            config["thinkingConfig"] = {"thinkingLevel": self._thinking_level}
        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": config,
        }
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}
        return payload

    @staticmethod
    def _candidate_text(body: dict[str, Any]) -> str:
        # Thinking models (e.g. Gemma 4) also return their reasoning as parts flagged
        # `"thought": true`; only the other parts are the answer.
        parts = body["candidates"][0]["content"]["parts"]
        return "".join(part.get("text", "") for part in parts if not part.get("thought"))

    def _generation(
        self, usage: dict[str, Any], prompt: str, text: str, latency_ms: float
    ) -> Generation:
        input_tokens = int(usage.get("promptTokenCount") or estimate_tokens(prompt))
        output_tokens = int(usage.get("candidatesTokenCount") or estimate_tokens(text))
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
        model_ref = f"models/{self.embed_model}"
        payload = {
            "requests": [{"model": model_ref, "content": {"parts": [{"text": t}]}} for t in texts]
        }
        body, latency_ms = await self._http.post_json(
            f"/{model_ref}:batchEmbedContents", payload, self._headers
        )
        try:
            vectors = [[float(x) for x in item["values"]] for item in body["embeddings"]]
        except (KeyError, TypeError) as exc:
            raise ProviderError(self.name, "unexpected embed response shape") from exc
        # The embed endpoint does not report usage, so tokens are estimated.
        tokens = sum(estimate_tokens(t) for t in texts)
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
