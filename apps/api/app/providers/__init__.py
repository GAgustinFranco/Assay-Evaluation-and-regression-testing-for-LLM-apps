"""LLM provider layer: one `Provider` protocol with Ollama, Gemini, Groq and fake adapters."""

from app.providers.base import (
    Embeddings,
    Generation,
    Provider,
    ProviderError,
    StreamEvent,
    UnsupportedOperationError,
)
from app.providers.factory import build_provider, provider_for

__all__ = [
    "Embeddings",
    "Generation",
    "Provider",
    "ProviderError",
    "StreamEvent",
    "UnsupportedOperationError",
    "build_provider",
    "provider_for",
]
