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


# --- Early stopping (T27). With the min/max stand-in, the CI half-width is (max - min) / 2. ---


def test_early_stop_never_stops_before_min_repetitions() -> None:
    tight = {"a": [0.8], "b": [0.8]}
    rule = stats.EarlyStop(min_repetitions=2)
    assert stats.stop_reason(tight, rule, rounds_done=1) is None
    assert stats.stop_reason({}, rule, rounds_done=5) is None  # no values: keep sampling


def test_early_stop_when_the_ci_is_tight() -> None:
    per_case = {"a": [0.8, 0.7], "b": [0.85, 0.85]}  # case means 0.75, 0.85: half-width 0.05
    rule = stats.EarlyStop(max_half_width=0.05, max_noise_se=0.0)
    assert stats.stop_reason(per_case, rule, rounds_done=2) == "ci_tight"


def test_early_stop_when_repetitions_cannot_shrink_the_ci() -> None:
    # Wide CI (one easy and one hard case), but each case answers the same way every time:
    # only more cases would narrow it, so more repetitions are wasted quota.
    per_case = {"easy": [1.0, 1.0], "hard": [0.0, 0.0]}
    assert stats.stop_reason(per_case, stats.EarlyStop(), rounds_done=2) == "noise_negligible"


def test_early_stop_keeps_sampling_a_wide_and_noisy_metric() -> None:
    per_case = {"a": [0.0, 1.0], "b": [1.0, 1.0], "c": [0.0, 0.0]}
    # Noise SE: variances [0.5, 0, 0] / 2 repetitions -> mean 0.0833 over 3 cases -> sqrt = 0.167.
    assert stats.repetition_noise_se(per_case) == pytest.approx(0.1667, abs=1e-3)
    assert stats.stop_reason(per_case, stats.EarlyStop(), rounds_done=2) is None


def test_repetition_noise_is_unknown_with_one_repetition() -> None:
    assert stats.repetition_noise_se({"a": [1.0], "b": [0.0]}) == float("inf")


def test_early_stop_rejects_invalid_settings() -> None:
    with pytest.raises(ValueError):
        stats.EarlyStop(min_repetitions=0)
    with pytest.raises(ValueError):
        stats.EarlyStop(max_half_width=-0.1)
