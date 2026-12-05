# Learning Log

One entry per task (max 6 lines): key Python/AI concepts used, one design trade-off, and one likely
interview question with a short answer.

## T00 — Scaffold
- Concepts: `uv` manages Python version, venv and a lockfile (`uv.lock`) like npm + nvm combined;
  `pyproject.toml` is Python's `package.json`; dependency groups keep dev tools out of production.
- Async tests: `pytest-asyncio` (auto mode) runs `async def` tests; `httpx.ASGITransport` calls the app in-process.
- Trade-off: no root JS workspace yet (web is standalone) — less tooling now, add workspaces when the CLI exists.
- Q: Why ruff + mypy strict? A: ruff = fast lint/format in one tool; mypy strict catches type errors
  before runtime, which matters in a dynamically typed language.
