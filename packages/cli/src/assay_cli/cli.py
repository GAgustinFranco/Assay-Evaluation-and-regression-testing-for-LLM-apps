"""`assay-gate` command line: run a dataset, compare with the baseline ref, exit non-zero on drops.

Exit codes: 0 passed (or no baseline yet), 1 regression (or missing baseline with
`--require-baseline`), 2 error (bad config, API error, run failed or timed out).

The API key is read only from the ASSAY_API_KEY environment variable, never from a flag,
so it does not leak into shell history or process listings.
"""

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import httpx

from assay_cli.client import ApiError, AssayClient, Json, RunTimeoutError
from assay_cli.gate import (
    DEFAULT_THRESHOLD,
    GATEABLE_METRICS,
    GateOutcome,
    ReportContext,
    Verdict,
    evaluate,
    render_markdown,
)

EXIT_OK, EXIT_REGRESSION, EXIT_ERROR = 0, 1, 2


def _metrics(value: str) -> list[str]:
    names = [name.strip() for name in value.split(",") if name.strip()]
    unknown = [name for name in names if name not in GATEABLE_METRICS]
    if not names or unknown:
        raise argparse.ArgumentTypeError(
            f"choose from {', '.join(GATEABLE_METRICS)} (got {value!r})"
        )
    return names


def build_parser(env: Mapping[str, str]) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="assay-gate", description="Assay regression gate for CI")
    parser.add_argument(
        "--api-url", default=env.get("ASSAY_API_URL"), help="Default: $ASSAY_API_URL"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("whoami", help="Check the API key and show its project")

    run = commands.add_parser("run", help="Run a dataset and gate on the comparison")
    run.add_argument("--dataset", required=True, help="Dataset id")
    run.add_argument("--dataset-version", type=int, help="Default: latest")
    run.add_argument("--prompt", required=True, help="Prompt id")
    run.add_argument("--prompt-version", type=int, help="Default: latest")
    run.add_argument("--rubric", help="Rubric id (enables the LLM judge)")
    run.add_argument("--rubric-version", type=int)
    run.add_argument("--model")
    run.add_argument("--judge-model")
    run.add_argument("--temperature", type=float, default=0.0)
    run.add_argument("--repetitions", type=int, default=1)
    # GITHUB_HEAD_REF is the PR branch; GITHUB_REF_NAME the branch of a push.
    run.add_argument(
        "--git-ref",
        default=env.get("GITHUB_HEAD_REF") or env.get("GITHUB_REF_NAME") or None,
        help="Ref stored on the run. Default: the GitHub Actions branch",
    )
    run.add_argument("--baseline-ref", default="main")
    run.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    run.add_argument(
        "--metrics",
        type=_metrics,
        default=list(GATEABLE_METRICS),
        help=f"Comma-separated gated metrics. Default: {','.join(GATEABLE_METRICS)}",
    )
    # BooleanOptionalAction adds both --require-significance and --no-require-significance.
    run.add_argument("--require-significance", action=argparse.BooleanOptionalAction, default=True)
    run.add_argument("--require-baseline", action="store_true", help="Fail when none exists")
    run.add_argument("--poll-interval", type=float, default=5.0)
    run.add_argument("--timeout", type=float, default=1800.0, help="Seconds to wait for the run")
    run.add_argument("--report", type=Path, help="Write the markdown report here")
    run.add_argument("--web-url", default=env.get("ASSAY_WEB_URL"), help="Links runs in the report")
    return parser


def _run_body(args: argparse.Namespace) -> Json:
    body: Json = {
        "dataset_id": args.dataset,
        "dataset_version": args.dataset_version,
        "prompt_id": args.prompt,
        "prompt_version": args.prompt_version,
        "rubric_id": args.rubric,
        "rubric_version": args.rubric_version,
        "model": args.model,
        "judge_model": args.judge_model,
        "temperature": args.temperature,
        "repetitions": args.repetitions,
        "git_ref": args.git_ref,
    }
    return {key: value for key, value in body.items() if value is not None}


def _write_github_files(env: Mapping[str, str], report: str, outputs: Mapping[str, str]) -> None:
    """Expose results to later workflow steps ($GITHUB_OUTPUT) and the job page summary."""
    if summary := env.get("GITHUB_STEP_SUMMARY"):  # `:=` assigns inside the condition
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(report)
    if output := env.get("GITHUB_OUTPUT"):
        with open(output, "a", encoding="utf-8") as handle:
            handle.writelines(f"{key}={value}\n" for key, value in outputs.items())


def gate(client: AssayClient, args: argparse.Namespace, env: Mapping[str, str]) -> int:
    run = client.start_run(_run_body(args))
    run_id = str(run["id"])
    print(f"Started run {run_id} on ref {args.git_ref or '-'}; waiting...")

    def progress(state: Json) -> None:
        total = state["total_cases"] * state["repetitions"]
        print(f"  {state['status']}: {state['done_cases']}/{total} results")

    run = client.wait(
        run_id, poll_interval=args.poll_interval, timeout=args.timeout, on_progress=progress
    )
    context: dict[str, Any] = {
        "dataset_id": args.dataset,
        "candidate_run_id": run_id,
        "candidate_ref": args.git_ref,
        "baseline_ref": args.baseline_ref,
        "threshold": args.threshold,
        "require_significance": args.require_significance,
        "web_url": args.web_url,
    }
    outcome: GateOutcome | None = None
    if run["status"] != "completed":
        verdict = Verdict.RUN_FAILED
        context["run_error"] = run.get("error") or run["status"]
    elif (baseline := client.find_baseline(run_id, args.baseline_ref)) is None:
        verdict = Verdict.NO_BASELINE
    else:
        context["baseline_run_id"] = str(baseline["id"])
        comparison = client.compare(run_id, str(baseline["id"]))
        outcome = evaluate(
            comparison["metrics"],
            gated=args.metrics,
            threshold=args.threshold,
            require_significance=args.require_significance,
        )
        verdict = outcome.verdict

    report = render_markdown(outcome, ReportContext(**context), verdict)
    if args.report is not None:
        args.report.write_text(report, encoding="utf-8")
    _write_github_files(
        env,
        report,
        {
            "verdict": verdict.value,
            "run_id": run_id,
            "baseline_run_id": context.get("baseline_run_id", ""),
        },
    )
    print(f"Verdict: {verdict.value}")
    if verdict is Verdict.RUN_FAILED:
        return EXIT_ERROR
    if verdict is Verdict.REGRESSED or (verdict is Verdict.NO_BASELINE and args.require_baseline):
        return EXIT_REGRESSION
    return EXIT_OK


def main(
    argv: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
    transport: httpx.BaseTransport | None = None,
) -> int:
    """Entry point. Tests inject `env` and an `httpx.MockTransport` instead of the network."""
    env = os.environ if env is None else env
    args = build_parser(env).parse_args(argv)
    api_key = env.get("ASSAY_API_KEY")
    if not args.api_url or not api_key:
        print("error: set ASSAY_API_URL (or --api-url) and ASSAY_API_KEY", file=sys.stderr)
        return EXIT_ERROR
    try:
        with AssayClient(args.api_url, api_key, transport=transport) as client:
            if args.command == "whoami":
                info = client.whoami()
                print(f"Project {info['project_name']} ({info['project_id']})")
                return EXIT_OK
            return gate(client, args, env)
    except (ApiError, RunTimeoutError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
