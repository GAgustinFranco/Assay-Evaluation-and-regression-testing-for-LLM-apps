"""Google Gemini (free tier) adapter over the REST API: generateContent and batchEmbedContents."""

from collections.abc import Sequence
from typing import Any

from app.providers.base import Embeddings, Generation, ProviderError, estimate_tokens
from app.providers.http import HttpTransport
from app.providers.pricing import estimate_cost


class GeminiProvider:
    name = "gemini"

    def __init__(
        self, transport: HttpTransport, *, api_key: str, model: str, embed_model: str
    ) -> None:
        self._http = transport
        # Sent as a header, never in the URL, so it cannot leak into logs or error messages.
        self._headers = {"x-goog-api-key": api_key}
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
        config: dict[str, Any] = {"temperature": temperature}
        if max_tokens is not None:
            config["maxOutputTokens"] = max_tokens
        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": config,
        }
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}

        body, latency_ms = await self._http.post_json(
            f"/models/{self.model}:generateContent", payload, self._headers
        )
        try:
            parts = body["candidates"][0]["content"]["parts"]
            text = "".join(part.get("text", "") for part in parts)
        except (KeyError, IndexError, TypeError) as exc:
            # No candidates usually means the prompt was blocked by safety filters.
            raise ProviderError(self.name, "response has no candidate text") from exc
        usage = body.get("usageMetadata") or {}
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
