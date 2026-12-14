"""Builds the provider chosen by env vars (LLM_PROVIDER, JUDGE_PROVIDER, EMBEDDING_PROVIDER)."""

from typing import Literal

import httpx
from pydantic import SecretStr

from app.core.config import ProviderName, Settings
from app.providers.base import Provider
from app.providers.fake import FakeProvider
from app.providers.gemini import GeminiProvider
from app.providers.groq import GroqProvider
from app.providers.http import HttpTransport, RetryPolicy
from app.providers.ollama import OllamaProvider
from app.providers.rate_limit import RateLimiter

Role = Literal["llm", "judge", "embedding"]


def _require_key(name: str, key: SecretStr | None) -> str:
    if key is None or not key.get_secret_value():
        raise ValueError(f"{name.upper()}_API_KEY is required when using the {name} provider")
    return key.get_secret_value()


def build_provider(name: ProviderName, settings: Settings, *, model: str | None = None) -> Provider:
    """Creates one provider. `model` overrides the configured generation model (e.g. a judge)."""
    if name == "fake":
        return FakeProvider(model=model or "fake-model")

    rpm = {"ollama": settings.ollama_rpm, "gemini": settings.gemini_rpm, "groq": settings.groq_rpm}
    base_url = {
        "ollama": settings.ollama_base_url,
        "gemini": settings.gemini_base_url,
        "groq": settings.groq_base_url,
    }
    transport = HttpTransport(
        name,
        httpx.AsyncClient(base_url=base_url[name], timeout=settings.provider_timeout_s),
        policy=RetryPolicy(max_attempts=settings.provider_max_attempts),
        limiter=RateLimiter(rpm[name]) if rpm[name] > 0 else None,
    )
    if name == "ollama":
        return OllamaProvider(
            transport,
            model=model or settings.ollama_model,
            embed_model=settings.ollama_embed_model,
        )
    if name == "gemini":
        return GeminiProvider(
            transport,
            api_key=_require_key(name, settings.gemini_api_key),
            model=model or settings.gemini_model,
            embed_model=settings.gemini_embed_model,
            thinking_level=settings.gemini_thinking_level,
        )
    return GroqProvider(
        transport,
        api_key=_require_key(name, settings.groq_api_key),
        model=model or settings.groq_model,
    )


def default_model(name: ProviderName, settings: Settings) -> str:
    """The generation model `build_provider` uses when no override is given."""
    models: dict[ProviderName, str] = {
        "fake": "fake-model",
        "ollama": settings.ollama_model,
        "gemini": settings.gemini_model,
        "groq": settings.groq_model,
    }
    return models[name]


def default_judge_model(settings: Settings) -> str:
    """JUDGE_MODEL, else the judge provider's default model ("fake-judge" for fake, so the default
    offline setup already uses a judge distinct from the evaluated "fake-model")."""
    if settings.judge_model:
        return settings.judge_model
    if settings.judge_provider == "fake":
        return "fake-judge"
    return default_model(settings.judge_provider, settings)


def provider_for(role: Role, settings: Settings, *, model: str | None = None) -> Provider:
    """The provider configured for a role: the evaluated LLM, the judge, or embeddings."""
    names: dict[Role, ProviderName] = {
        "llm": settings.llm_provider,
        "judge": settings.judge_provider,
        "embedding": settings.embedding_provider,
    }
    return build_provider(names[role], settings, model=model)
