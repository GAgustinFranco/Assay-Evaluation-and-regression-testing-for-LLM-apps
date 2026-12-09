"""A provider wrapper that also exports each successful call to Langfuse.

Decorator pattern: `TracedProvider` satisfies the same `Provider` protocol as what it wraps, so
callers cannot tell the difference. It is only used when Langfuse is enabled; otherwise the
plain provider is used and no export code runs at all.
"""

from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime

from app.observability.langfuse import LangfuseExporter
from app.providers.base import Embeddings, Generation, Provider, StreamEvent


class TracedProvider:
    def __init__(self, inner: Provider, exporter: LangfuseExporter) -> None:
        self._inner = inner
        self._exporter = exporter

    @property
    def name(self) -> str:
        return self._inner.name

    @property
    def model(self) -> str:
        return self._inner.model

    async def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> Generation:
        started_at = datetime.now(UTC)
        generation = await self._inner.generate(
            prompt, system=system, temperature=temperature, max_tokens=max_tokens
        )
        await self._exporter.generation(
            generation,
            name=f"{generation.provider}:{generation.model}",
            prompt=prompt,
            system=system,
            started_at=started_at,
        )
        return generation

    async def stream(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """Passes deltas through untouched; exports the final generation once it arrives."""
        started_at = datetime.now(UTC)
        async for event in self._inner.stream(
            prompt, system=system, temperature=temperature, max_tokens=max_tokens
        ):
            if isinstance(event, Generation):
                await self._exporter.generation(
                    event,
                    name=f"{event.provider}:{event.model}",
                    prompt=prompt,
                    system=system,
                    started_at=started_at,
                )
            yield event

    async def embed(self, texts: Sequence[str]) -> Embeddings:
        started_at = datetime.now(UTC)
        embeddings = await self._inner.embed(texts)
        # Exported as a generation without output text: Langfuse still shows tokens and cost.
        await self._exporter.generation(
            Generation(
                text="",
                provider=embeddings.provider,
                model=embeddings.model,
                input_tokens=embeddings.input_tokens,
                output_tokens=0,
                latency_ms=embeddings.latency_ms,
                cost_usd=embeddings.cost_usd,
            ),
            name=f"embed:{embeddings.provider}:{embeddings.model}",
            prompt=list(texts),
            started_at=started_at,
        )
        return embeddings

    async def aclose(self) -> None:
        await self._inner.aclose()
