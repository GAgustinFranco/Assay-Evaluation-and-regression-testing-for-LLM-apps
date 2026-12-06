"""Metric summaries and paired comparisons. `bootstrap_ci` is replaced by a deterministic stand-in
(min, max of the values) so these tests check our logic independently of the bootstrap itself."""

from collections.abc import Sequence
from typing import Any

import pytest

from app.services import stats
from app.services.stats import Comparison, compare, summarize


def _min_max(values: Sequence[float], **_: Any) -> tuple[float, float]:
    return float(min(values)), float(max(values))


@pytest.fixture(autouse=True)
def fake_bootstrap(monkeypatch: pytest.MonkeyPatch) -> list[list[float]]:
    calls: list[list[float]] = []

    def recording(values: Sequence[float], **kwargs: Any) -> tuple[float, float]:
        calls.append(list(values))
        return _min_max(values)

    monkeypatch.setattr(stats, "bootstrap_ci", recording)
    return calls


def test_summary_resamples_case_means_not_single_repetitions(
    fake_bootstrap: list[list[float]],
) -> None:
    per_case = {"a": [1.0, 0.0], "b": [1.0, 1.0], "c": [0.0, 0.0], "empty": []}
    summary = summarize(per_case)
    assert summary is not None
    assert fake_bootstrap == [[0.5, 1.0, 0.0]]  # one mean per case; empty cases dropped
    assert (summary.n_cases, summary.n_values) == (3, 6)
    assert summary.mean == pytest.approx(0.5)
    assert summary.std == pytest.approx(0.5)  # sample std of [0.5, 1, 0]
    # Only case "a" varies across repetitions: std([1, 0], ddof=1) = 0.707, averaged over 3 cases.
    assert summary.within_case_std == pytest.approx(0.7071 / 3, abs=1e-3)
    assert (summary.ci_low, summary.ci_high) == (0.0, 1.0)


def test_summary_edge_cases() -> None:
    assert summarize({}) is None
    assert summarize({"a": []}) is None
    single = summarize({"a": [0.25]})
    assert single is not None and (single.std, single.within_case_std) == (0.0, 0.0)


def test_comparison_is_paired_on_shared_cases(fake_bootstrap: list[list[float]]) -> None:
    baseline = {"a": [0.5, 0.5], "b": [0.2], "only_baseline": [1.0]}
    candidate = {"a": [0.8, 0.6], "b": [0.1], "only_candidate": [0.0]}
    result = compare(baseline, candidate)
    assert result is not None
    assert fake_bootstrap == [[pytest.approx(0.2), pytest.approx(-0.1)]]
    assert result.n_cases == 2
    assert result.baseline_mean == pytest.approx(0.35)
    assert result.candidate_mean == pytest.approx(0.4)
    assert result.difference == pytest.approx(0.05)
    assert not result.significant  # (-0.1, 0.2) crosses 0
    assert compare({"a": [1.0]}, {"b": [1.0]}) is None


@pytest.mark.parametrize(
    ("low", "high", "significant"),
    [
        (0.1, 0.3, True),
        (-0.3, -0.1, True),
        (-0.1, 0.2, False),
        (0.0, 0.2, False),
        (0.0, 0.0, False),
    ],
)
def test_significance_means_the_interval_excludes_zero(
    low: float, high: float, significant: bool
) -> None:
    result = Comparison(2, 0.5, 0.6, 0.1, low, high)
    assert result.significant is significant
