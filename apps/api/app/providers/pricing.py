"""Estimated cost per call. We only use free tiers/local models, so real spend is zero; the
estimate uses approximate public paid-tier list prices so runs can be compared on cost."""

# USD per 1M tokens: (input, output). Unknown models and local/fake providers cost 0.
_PRICES_PER_MILLION: dict[tuple[str, str], tuple[float, float]] = {
    ("gemini", "gemini-2.5-flash"): (0.30, 2.50),
    ("gemini", "gemini-2.5-flash-lite"): (0.10, 0.40),
    ("gemini", "gemini-embedding-001"): (0.15, 0.0),
    ("groq", "llama-3.1-8b-instant"): (0.05, 0.08),
    ("groq", "llama-3.3-70b-versatile"): (0.59, 0.79),
}


def estimate_cost(provider: str, model: str, input_tokens: int, output_tokens: int = 0) -> float:
    """Estimated USD cost of one call."""
    price_in, price_out = _PRICES_PER_MILLION.get((provider, model), (0.0, 0.0))
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000
