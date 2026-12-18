"""Statistics over run results: per-metric summaries and paired comparisons between runs.

Pure functions (no database). The unit of resampling is the *case*, not the single result:
repetitions of one case are correlated (same input), so each case is first reduced to the mean
of its repetitions and the bootstrap resamples those per-case means.
"""

from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass

import numpy as np

DEFAULT_RESAMPLES = 10_000
DEFAULT_CONFIDENCE = 0.95


def bootstrap_ci(
    values: Sequence[float],
    *,
    n_resamples: int = DEFAULT_RESAMPLES,
    confidence: float = DEFAULT_CONFIDENCE,
    seed: int | None = None,
) -> tuple[float, float]:
    """Percentile bootstrap confidence interval for the mean of `values`.

    Algorithm:
      1. Draw `n_resamples` samples of size len(values) from `values` *with replacement*.
      2. Compute the mean of each sample (the bootstrap distribution of the mean).
      3. Return the (1 - confidence) / 2 and 1 - (1 - confidence) / 2 percentiles of those means;
         with confidence=0.95 that is the 2.5th and 97.5th percentiles.

    Args:
        values: observations (here: one mean score per case). Must not be empty.
        n_resamples: how many bootstrap samples to draw (more = more stable bounds, slower).
        confidence: interval level, strictly between 0 and 1.
        seed: seed for the random generator; the same seed and inputs must give the same result.

    Returns:
        (low, high) as plain Python floats, with low <= high.

    Raises:
        ValueError: if `values` is empty, `n_resamples` < 1 or `confidence` is not in (0, 1).

    """
    if len(values) == 0:
        raise ValueError("bootstrap_ci needs at least one value")
    if n_resamples < 1:
        raise ValueError("n_resamples must be at least 1")
    if not 0.0 < confidence < 1.0:
        raise ValueError("confidence must be strictly between 0 and 1")

    rng = np.random.default_rng(seed)  # seeded generator: same seed -> same samples
    data = np.asarray(values, dtype=float)
    # One row per bootstrap sample, all drawn at once (vectorized: no Python loop).
    samples = rng.choice(data, size=(n_resamples, len(data)), replace=True)
    means = samples.mean(axis=1)
    tail = (1.0 - confidence) / 2.0 * 100.0  # 2.5 for a 95% interval
    low, high = np.percentile(means, [tail, 100.0 - tail])
    return float(low), float(high)  # plain floats, JSON-serializable


@dataclass(frozen=True)
class MetricSummary:
    n_cases: int
    n_values: int  # results that had this metric (cases x repetitions, minus missing ones)
    mean: float  # mean of the per-case means
    std: float  # sample std (ddof=1) of the per-case means: spread across cases
    within_case_std: float  # mean std across repetitions of a case: model non-determinism
    ci_low: float
    ci_high: float


@dataclass(frozen=True)
class Comparison:
    n_cases: int  # cases present in both runs (the comparison is paired)
    baseline_mean: float
    candidate_mean: float
    difference: float  # candidate - baseline
    ci_low: float
    ci_high: float

    @property
    def significant(self) -> bool:
        """False when the CI of the difference contains 0 (no evidence of a real change)."""
        return not (self.ci_low <= 0.0 <= self.ci_high)


def _std(values: Sequence[float]) -> float:
    return float(np.std(values, ddof=1)) if len(values) > 1 else 0.0


def case_means[K: Hashable](per_case: Mapping[K, Sequence[float]]) -> dict[K, float]:
    """Reduce each case's repetitions to their mean, dropping cases with no values."""
    return {key: float(np.mean(vals)) for key, vals in per_case.items() if len(vals) > 0}


def summarize[K: Hashable](
    per_case: Mapping[K, Sequence[float]],
    *,
    seed: int | None = 0,
    n_resamples: int = DEFAULT_RESAMPLES,
) -> MetricSummary | None:
    """Mean, spread and bootstrap CI of one metric. None if no case has a value."""
    means = list(case_means(per_case).values())
    if not means:
        return None
    low, high = bootstrap_ci(means, n_resamples=n_resamples, seed=seed)
    repeated = [vals for vals in per_case.values() if len(vals) > 0]
    return MetricSummary(
        n_cases=len(means),
        n_values=sum(len(vals) for vals in repeated),
        mean=float(np.mean(means)),
        std=_std(means),
        within_case_std=float(np.mean([_std(vals) for vals in repeated])),
        ci_low=low,
        ci_high=high,
    )


def compare[K: Hashable](
    baseline: Mapping[K, Sequence[float]],
    candidate: Mapping[K, Sequence[float]],
    *,
    seed: int | None = 0,
    n_resamples: int = DEFAULT_RESAMPLES,
) -> Comparison | None:
    """Paired comparison: bootstrap the per-case differences (candidate - baseline).

    Pairing removes the variance due to cases being easy or hard, so it detects smaller changes
    than comparing two independent means. None if the runs share no case with this metric.
    """
    base, cand = case_means(baseline), case_means(candidate)
    shared = [key for key in base if key in cand]
    if not shared:
        return None
    diffs = [cand[key] - base[key] for key in shared]
    low, high = bootstrap_ci(diffs, n_resamples=n_resamples, seed=seed)
    return Comparison(
        n_cases=len(shared),
        baseline_mean=float(np.mean([base[key] for key in shared])),
        candidate_mean=float(np.mean([cand[key] for key in shared])),
        difference=float(np.mean(diffs)),
        ci_low=low,
        ci_high=high,
    )


@dataclass(frozen=True)
class EarlyStop:
    """When a run may stop adding repetitions (T27: cost-aware sampling).

    Checked after each full round (every case has one more repetition). Stop when either:
    - "ci_tight": the 95% CI half-width of `metric` is at most `max_half_width`; or
    - "noise_negligible": the part of the uncertainty that repetitions *can* reduce is at most
      `max_noise_se`. The bootstrap resamples cases, so its width is mostly between-case spread:
      only more cases shrink that. Repetitions shrink only the model's own noise, whose standard
      error on the mean is sqrt(mean within-case variance / repetitions / cases). Once that is
      tiny (e.g. a model that answers the same way every time), more repetitions buy nothing.
    """

    metric: str = "judge_score"
    max_half_width: float = 0.05
    max_noise_se: float = 0.01
    min_repetitions: int = 2

    def __post_init__(self) -> None:
        if self.min_repetitions < 1:
            raise ValueError("min_repetitions must be at least 1")
        if self.max_half_width < 0 or self.max_noise_se < 0:
            raise ValueError("tolerances must not be negative")


def repetition_noise_se[K: Hashable](per_case: Mapping[K, Sequence[float]]) -> float:
    """Standard error that within-case noise adds to the mean of the per-case means.

    Each case mean averages r_i noisy repetitions, so its noise variance is s_i^2 / r_i; the mean
    of n case means has noise variance sum(s_i^2 / r_i) / n^2. Cases with one repetition give
    no variance estimate and are skipped (call this after at least two rounds)."""
    terms = [float(np.var(vals, ddof=1)) / len(vals) for vals in per_case.values() if len(vals) > 1]
    if not terms:
        return float("inf")  # unknown noise: never a reason to stop
    return float(np.sqrt(np.mean(terms) / len(terms)))


def stop_reason[K: Hashable](
    per_case: Mapping[K, Sequence[float]],
    rule: EarlyStop,
    *,
    rounds_done: int,
    seed: int | None = 0,
    n_resamples: int = DEFAULT_RESAMPLES,
) -> str | None:
    """Why the run can stop after `rounds_done` rounds ("ci_tight" / "noise_negligible"), or None
    to keep sampling. Never stops before `rule.min_repetitions` or without any value."""
    if rounds_done < rule.min_repetitions:
        return None
    summary = summarize(per_case, seed=seed, n_resamples=n_resamples)
    if summary is None:
        return None
    if (summary.ci_high - summary.ci_low) / 2.0 <= rule.max_half_width:
        return "ci_tight"
    if repetition_noise_se(per_case) <= rule.max_noise_se:
        return "noise_negligible"
    return None
