"""Ollama (local models) adapter: POST /api/chat and /api/embed."""

from collections.abc import Sequence
from typing import Any

from app.providers.base import Embeddings, Generation, ProviderError, estimate_tokens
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
        messages = [{"role": "system", "content": system}] if system else []
        messages.append({"role": "user", "content": prompt})
        options: dict[str, Any] = {"temperature": temperature}
        if max_tokens is not None:
            options["num_predict"] = max_tokens
        payload = {"model": self.model, "messages": messages, "stream": False, "options": options}

        body, latency_ms = await self._http.post_json("/api/chat", payload)
        try:
            text: str = body["message"]["content"]
        except (KeyError, TypeError) as exc:
            raise ProviderError(self.name, "unexpected chat response shape") from exc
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
