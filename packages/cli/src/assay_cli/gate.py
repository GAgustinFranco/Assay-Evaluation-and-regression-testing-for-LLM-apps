"""Pure gate logic: decide pass/fail from a run comparison and render the PR comment.

A metric regresses when it drops by more than `threshold` (absolute, on its 0..1 scale) and,
by default, the drop is statistically significant (the paired bootstrap CI lies below 0).
Requiring significance keeps noisy LLM outputs from failing builds on luck alone.
"""

import enum
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

# Quality metrics on a 0..1 scale where higher is better: the only ones the gate can enforce.
GATEABLE_METRICS = ("checks_pass_rate", "judge_score")
DEFAULT_THRESHOLD = 0.05


class Verdict(enum.StrEnum):
    PASSED = "passed"
    REGRESSED = "regressed"
    NO_BASELINE = "no_baseline"
    RUN_FAILED = "run_failed"


@dataclass(frozen=True)
class MetricResult:
    name: str
    n_cases: int
    baseline_mean: float
    candidate_mean: float
    difference: float  # candidate - baseline
    ci_low: float
    ci_high: float
    significant: bool
    gated: bool
    regressed: bool


@dataclass(frozen=True)
class GateOutcome:
    verdict: Verdict
    metrics: list[MetricResult]
    missing: list[str]  # gated metrics the runs did not measure (e.g. no rubric configured)


def evaluate(
    comparison_metrics: Iterable[Mapping[str, Any]],
    *,
    gated: Sequence[str] = GATEABLE_METRICS,
    threshold: float = DEFAULT_THRESHOLD,
    require_significance: bool = True,
) -> GateOutcome:
    """Turn the API's per-metric comparison into a verdict."""
    results = []
    for metric in comparison_metrics:
        is_gated = metric["name"] in gated
        drop = -float(metric["difference"])
        regressed = (
            is_gated
            and drop > threshold
            and (not require_significance or float(metric["ci_high"]) < 0)
        )
        results.append(
            MetricResult(
                name=str(metric["name"]),
                n_cases=int(metric["n_cases"]),
                baseline_mean=float(metric["baseline_mean"]),
                candidate_mean=float(metric["candidate_mean"]),
                difference=float(metric["difference"]),
                ci_low=float(metric["ci_low"]),
                ci_high=float(metric["ci_high"]),
                significant=bool(metric["significant"]),
                gated=is_gated,
                regressed=regressed,
            )
        )
    measured = {result.name for result in results}
    verdict = Verdict.REGRESSED if any(r.regressed for r in results) else Verdict.PASSED
    return GateOutcome(
        verdict=verdict, metrics=results, missing=[name for name in gated if name not in measured]
    )


def comment_marker(dataset_id: str) -> str:
    """Hidden HTML comment the Action searches for, to update its previous comment in place."""
    return f"<!-- assay-gate dataset={dataset_id} -->"


@dataclass(frozen=True)
class ReportContext:
    dataset_id: str
    candidate_run_id: str
    candidate_ref: str | None
    baseline_ref: str
    threshold: float
    require_significance: bool
    baseline_run_id: str | None = None
    web_url: str | None = None
    run_error: str | None = None


_HEADLINES = {
    Verdict.PASSED: "✅ **Assay regression gate passed**",
    Verdict.REGRESSED: "❌ **Assay regression gate failed**: quality dropped past the threshold",
    Verdict.NO_BASELINE: "⚠️ **Assay regression gate**: no baseline run of `{ref}` to compare with",
    Verdict.RUN_FAILED: "❌ **Assay regression gate**: the evaluation run did not complete",
}


def _fmt(value: float, name: str) -> str:
    if name == "latency_ms":
        return f"{value:.0f} ms"
    if name == "cost_usd":
        return f"${value:.4f}"
    return f"{value:.3f}"


def _signed(value: float, name: str) -> str:
    sign = "+" if value > 0 else ("-" if value < 0 else "±")
    return sign + _fmt(abs(value), name)


def _run_link(run_id: str, web_url: str | None) -> str:
    short = f"`{run_id[:8]}`"
    return f"[{short}]({web_url.rstrip('/')}/runs/{run_id})" if web_url else short


def render_markdown(outcome: GateOutcome | None, context: ReportContext, verdict: Verdict) -> str:
    """Markdown for the PR comment and the job summary. `outcome` is None without a comparison."""
    lines = [
        comment_marker(context.dataset_id),
        _HEADLINES[verdict].format(ref=context.baseline_ref),
        "",
    ]
    runs = f"Run {_run_link(context.candidate_run_id, context.web_url)}"
    if context.candidate_ref:
        runs += f" (`{context.candidate_ref}`)"
    if context.baseline_run_id:
        runs += (
            f" vs baseline {_run_link(context.baseline_run_id, context.web_url)}"
            f" (`{context.baseline_ref}`)"
        )
    lines += [runs, ""]
    if context.run_error:
        lines += [f"Error: `{context.run_error}`", ""]
    if outcome is not None and outcome.metrics:
        lines += [
            f"| Metric | {context.baseline_ref} | This change | Δ | 95% CI of Δ | Status |",
            "|---|---:|---:|---:|---|---|",
        ]
        for m in outcome.metrics:
            if m.regressed:
                status = "❌ regression"
            elif not m.gated:
                status = "info"
            elif -m.difference > context.threshold:
                status = "⚠️ drop not significant"
            elif m.significant and m.difference > 0:
                status = "✅ improved"
            else:
                status = "✅ ok"
            ci = f"[{_signed(m.ci_low, m.name)}, {_signed(m.ci_high, m.name)}]"
            lines.append(
                f"| `{m.name}` | {_fmt(m.baseline_mean, m.name)} | {_fmt(m.candidate_mean, m.name)}"
                f" | {_signed(m.difference, m.name)} | {ci} | {status} |"
            )
        lines.append("")
    if outcome is not None and outcome.missing:
        lines += [f"Not measured: {', '.join(f'`{n}`' for n in outcome.missing)}.", ""]
    rule = f"Fails when a gated metric drops by more than {context.threshold:g}"
    rule += " and the drop is significant (CI below 0)." if context.require_significance else "."
    lines.append(f"<sub>{rule} Paired bootstrap over shared cases.</sub>")
    return "\n".join(lines) + "\n"
