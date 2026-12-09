"""The provider contract: one protocol, two result types and the provider errors."""

import math
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class Generation:
    """One completed text generation, with the metrics every eval result stores."""

    text: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    cost_usd: float


@dataclass(frozen=True, slots=True)
class Embeddings:
    """Vectors for a batch of texts, in input order."""

    vectors: list[list[float]]
    provider: str
    model: str
    input_tokens: int
    latency_ms: float
    cost_usd: float


# What `Provider.stream` yields: text deltas (`str`) as they arrive, then exactly one final
# `Generation` with the full text, token counts, latency and cost (same accounting as generate).
type StreamEvent = str | Generation


class Provider(Protocol):
    """Anything with these members is a provider (structural typing: no base class needed)."""

    @property
    def name(self) -> str: ...

    @property
    def model(self) -> str: ...

    async def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> Generation: ...

    # Declared with plain `def`: calling an `async def` that contains `yield` (an async generator)
    # returns an AsyncIterator right away, without awaiting.
    def stream(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> AsyncIterator[StreamEvent]: ...

    async def embed(self, texts: Sequence[str]) -> Embeddings: ...

    async def aclose(self) -> None: ...


class ProviderError(Exception):
    """A provider call failed. `retryable` tells callers whether trying later may succeed."""

    def __init__(
        self,
        provider: str,
        message: str,
        *,
        status_code: int | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(f"{provider}: {message}")
        self.provider = provider
        self.status_code = status_code
        self.retryable = retryable


class UnsupportedOperationError(ProviderError):
    """The provider does not offer this operation (e.g. Groq has no embeddings endpoint)."""


def estimate_tokens(text: str) -> int:
    """Rough token count (~4 chars/token) for providers that do not report usage."""
    return max(1, math.ceil(len(text) / 4)) if text else 0
