"""Groq (free tier) adapter over its OpenAI-compatible chat completions API."""

from collections.abc import Sequence
from typing import Any

from app.providers.base import (
    Embeddings,
    Generation,
    ProviderError,
    UnsupportedOperationError,
    estimate_tokens,
)
from app.providers.http import HttpTransport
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
        messages = [{"role": "system", "content": system}] if system else []
        messages.append({"role": "user", "content": prompt})
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens

        body, latency_ms = await self._http.post_json("/chat/completions", payload, self._headers)
        try:
            text: str = body["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(self.name, "unexpected chat response shape") from exc
        usage = body.get("usage") or {}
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
