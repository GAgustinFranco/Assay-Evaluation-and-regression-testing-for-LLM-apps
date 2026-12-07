# ADR 0001 — Regression-gate CLI in Python

- Status: accepted (T17)
- Date: 2026-12-07

## Context

The regression gate needs a CLI that CI calls with a project API key: start a run, poll it,
find the `main` baseline, compare, render a markdown PR comment and set the exit code. It ships
as a reusable composite GitHub Action. Candidates: Python (like the API) or TypeScript (like the
web app, and the usual language for JavaScript GitHub Actions).

## Decision

Python 3.12, managed with uv, depending only on `httpx`; argparse from the standard library.
It is a separate uv project in `packages/cli` that talks to the API over HTTP only (it never
imports `apps/api`), so it can be installed and versioned on its own.

## Reasons

- One backend toolchain: same uv, ruff, mypy-strict and pytest setup as `apps/api`; CI caches
  and conventions are shared, and the owner learns one language deeply instead of two halfway.
- `httpx.MockTransport` makes the HTTP layer trivially testable offline (same pattern as the
  provider tests), with no extra mocking library.
- The statistics stay in the API (single source of truth); the CLI only applies the threshold,
  so there is no numeric code to duplicate in another language.
- `astral-sh/setup-uv` + `uv run --project <action path>` start a composite action in seconds.

## Consequences

- A JavaScript action would start slightly faster (Node is preinstalled on runners) and could
  use `@actions/core` and the GitHub API client directly; we instead post comments with the
  preinstalled `gh` CLI from a bash step.
- Python must be available on the runner (uv downloads it when missing).
- If the CLI is published to PyPI later, `pipx run assay-cli` / `uvx` work with no changes.
