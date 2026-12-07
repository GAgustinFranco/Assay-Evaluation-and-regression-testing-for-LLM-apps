"""Pure gate decisions and the markdown report."""

from assay_cli.gate import ReportContext, Verdict, comment_marker, evaluate, render_markdown
from tests.fake_api import metric


def test_significant_drop_past_threshold_regresses() -> None:
    outcome = evaluate([metric("judge_score", 0.8, 0.6, (-0.3, -0.1))], threshold=0.05)
    assert outcome.verdict is Verdict.REGRESSED
    assert outcome.metrics[0].regressed


def test_drop_within_threshold_or_not_significant_passes() -> None:
    small = metric("judge_score", 0.80, 0.78, (-0.04, -0.01))
    noisy = metric("checks_pass_rate", 0.8, 0.6, (-0.5, 0.1))
    assert evaluate([small, noisy], threshold=0.05).verdict is Verdict.PASSED
    # Without the significance requirement the noisy drop fails the gate.
    strict = evaluate([small, noisy], threshold=0.05, require_significance=False)
    assert strict.verdict is Verdict.REGRESSED
    assert [m.name for m in strict.metrics if m.regressed] == ["checks_pass_rate"]


def test_only_gated_metrics_can_fail_and_missing_ones_are_reported() -> None:
    worse = metric("judge_score", 0.9, 0.1, (-0.9, -0.7))
    latency = metric("latency_ms", 100, 900, (700, 900))
    outcome = evaluate([worse, latency], gated=["checks_pass_rate"])
    assert outcome.verdict is Verdict.PASSED
    assert outcome.missing == ["checks_pass_rate"]
    assert not any(m.gated for m in outcome.metrics)


def test_report_has_marker_table_and_links() -> None:
    outcome = evaluate(
        [
            metric("judge_score", 0.8, 0.6, (-0.3, -0.1)),
            metric("checks_pass_rate", 0.5, 0.9, (0.2, 0.6)),
            metric("latency_ms", 120.0, 100.0, (-30.0, -10.0)),
        ]
    )
    context = ReportContext(
        dataset_id="ds1",
        candidate_run_id="cand-run-0001",
        candidate_ref="feat/x",
        baseline_ref="main",
        baseline_run_id="base-run-0001",
        threshold=0.05,
        require_significance=True,
        web_url="https://assay.example/",
    )
    report = render_markdown(outcome, context, outcome.verdict)
    assert report.startswith(comment_marker("ds1"))
    assert "gate failed" in report
    assert "[`cand-run`](https://assay.example/runs/cand-run-0001) (`feat/x`)" in report
    assert "| `judge_score` | 0.800 | 0.600 | -0.200 | [-0.300, -0.100] | ❌ regression |" in report
    assert "✅ improved" in report
    assert "| `latency_ms` | 120 ms | 100 ms | -20 ms |" in report
    assert "| info |" in report


def test_report_without_comparison_explains_why() -> None:
    context = ReportContext(
        dataset_id="ds1",
        candidate_run_id="cand-run-0001",
        candidate_ref=None,
        baseline_ref="main",
        threshold=0.05,
        require_significance=False,
        run_error="provider exploded",
    )
    failed = render_markdown(None, context, Verdict.RUN_FAILED)
    assert "did not complete" in failed and "provider exploded" in failed
    assert "| Metric |" not in failed
    assert "no baseline run of `main`" in render_markdown(None, context, Verdict.NO_BASELINE)
