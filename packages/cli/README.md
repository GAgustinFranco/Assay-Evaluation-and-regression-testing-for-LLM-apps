# assay-cli — regression gate

`assay-gate` runs an Assay dataset in CI, compares the run with the latest completed run of
`main` (same dataset version and prompt) using Assay's paired bootstrap comparison, writes a
markdown report and exits non-zero when quality drops past a threshold.

Why Python and not TypeScript: see [ADR 0001](../../docs/adr/0001-cli-language.md).

## Usage

```bash
export ASSAY_API_URL=https://assay.example.com
export ASSAY_API_KEY=assay_...        # project API key; env only, never a flag
uv run --project packages/cli assay-gate whoami
uv run --project packages/cli assay-gate run --dataset <id> --prompt <id> \
  --git-ref my-branch --threshold 0.05 --report report.md
```

- Gated metrics (`--metrics`): `checks_pass_rate`, `judge_score` (0..1, higher is better).
  Latency and cost are reported for information only.
- A metric regresses when it drops by more than `--threshold` (absolute) **and** the drop is
  significant (95% CI below 0). `--no-require-significance` gates on the point estimate.
- No baseline yet (first run of a dataset) passes with a warning; `--require-baseline` fails.
- Exit codes: `0` passed, `1` regression, `2` error (config, API, run failed, timeout).
- In GitHub Actions the report is appended to the job summary and `verdict`, `run_id`,
  `baseline_run_id` are written to `$GITHUB_OUTPUT`.

## GitHub Action

Run it on pushes to `main` (this records the baselines) and on pull requests (gate + comment):

```yaml
name: Assay gate
on:
  push:
    branches: [main]
  pull_request:
permissions:
  contents: read
  pull-requests: write # to comment
jobs:
  gate:
    runs-on: ubuntu-latest
    steps:
      - uses: GAgustinFranco/Assay-Evaluation-and-regression-testing-for-LLM-apps/packages/cli@main
        with:
          api-url: ${{ vars.ASSAY_API_URL }}
          api-key: ${{ secrets.ASSAY_API_KEY }}
          dataset-id: ${{ vars.ASSAY_DATASET_ID }}
          prompt-id: ${{ vars.ASSAY_PROMPT_ID }}
          threshold: "0.05"
          repetitions: "3"
```

The PR comment carries a hidden `<!-- assay-gate dataset=<id> -->` marker, so each push updates
the same comment instead of adding a new one.

## Development

```bash
cd packages/cli
uv sync
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
```

Tests use an in-memory API behind `httpx.MockTransport`: no network, no LLM calls.
