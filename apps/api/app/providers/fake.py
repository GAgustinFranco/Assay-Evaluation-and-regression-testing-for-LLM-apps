"""Deterministic, offline provider for tests and CI: same input -> same output, no network."""

import hashlib
import math
from collections.abc import Mapping, Sequence

from app.providers.base import Embeddings, Generation, estimate_tokens


def _digest(text: str) -> bytes:
    return hashlib.sha256(text.encode("utf-8")).digest()


class FakeProvider:
    name = "fake"

    def __init__(
        self,
        *,
        model: str = "fake-model",
        responses: Mapping[str, str] | None = None,
        dimensions: int = 64,
    ) -> None:
        """`responses` maps an exact prompt to a canned reply (e.g. a judge's JSON in tests)."""
        self.model = model
        self._responses = dict(responses or {})
        self.dimensions = dimensions

    async def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> Generation:
        if prompt in self._responses:
            text = self._responses[prompt]
        else:
            seed = _digest(f"{self.model}\n{system or ''}\n{prompt}").hex()[:8]
            text = f"Fake answer {seed}: {prompt[:80]}"
        if max_tokens is not None:
            text = text[: max_tokens * 4]  # mimic truncation at ~4 chars/token
        input_tokens = estimate_tokens((system or "") + prompt)
        output_tokens = estimate_tokens(text)
        return Generation(
            text=text,
            provider=self.name,
            model=self.model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_ms=float(input_tokens + output_tokens),  # deterministic stand-in
            cost_usd=0.0,
        )

    async def embed(self, texts: Sequence[str]) -> Embeddings:
        vectors = [self._vector(text) for text in texts]
        tokens = sum(estimate_tokens(t) for t in texts)
        return Embeddings(
            vectors=vectors,
            provider=self.name,
            model=self.model,
            input_tokens=tokens,
            latency_ms=float(tokens),
            cost_usd=0.0,
        )

    def _vector(self, text: str) -> list[float]:
        """Unit-length vector from repeated hashing, so cosine similarity is well defined."""
        raw: list[float] = []
        counter = 0
        while len(raw) < self.dimensions:
            block = _digest(f"{counter}:{text}")
            raw.extend((byte / 127.5) - 1.0 for byte in block)  # bytes 0..255 -> [-1, 1]
            counter += 1
        raw = raw[: self.dimensions]
        norm = math.sqrt(sum(x * x for x in raw)) or 1.0
        return [x / norm for x in raw]

    async def aclose(self) -> None:
        return None
