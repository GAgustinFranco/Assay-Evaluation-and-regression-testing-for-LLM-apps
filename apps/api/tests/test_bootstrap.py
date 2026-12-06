"""Seeded tests for `bootstrap_ci` (the owner's implementation, T09).

They check properties any correct percentile bootstrap must have, not exact numbers, so they
pass for any valid implementation. Until it exists, they fail with NotImplementedError.
"""

from typing import Any

import numpy as np
import pytest

from app.services.stats import bootstrap_ci


def _normal_sample(n: int, seed: int = 42) -> list[float]:
    return [float(x) for x in np.random.default_rng(seed).normal(loc=0.7, scale=0.2, size=n)]


def test_same_seed_gives_same_interval_as_plain_floats() -> None:
    values = _normal_sample(30)
    first = bootstrap_ci(values, seed=7)
    assert first == bootstrap_ci(values, seed=7)
    assert all(type(bound) is float for bound in first)
    assert bootstrap_ci(values, seed=8) != first  # a different seed draws different samples


def test_interval_is_ordered_and_contains_the_sample_mean() -> None:
    values = _normal_sample(30)
    low, high = bootstrap_ci(values, seed=0)
    assert low < float(np.mean(values)) < high


def test_constant_and_single_values_give_a_zero_width_interval() -> None:
    assert bootstrap_ci([0.5] * 10, seed=0) == pytest.approx((0.5, 0.5))
    assert bootstrap_ci([3.0], seed=0) == pytest.approx((3.0, 3.0))


def test_binary_scores_stay_within_their_range() -> None:
    low, high = bootstrap_ci([0.0, 1.0, 1.0, 0.0, 1.0, 1.0], seed=0)
    assert 0.0 <= low <= high <= 1.0


def test_matches_the_normal_approximation_for_a_large_sample() -> None:
    values = _normal_sample(400)
    mean, sem = float(np.mean(values)), float(np.std(values, ddof=1)) / len(values) ** 0.5
    low, high = bootstrap_ci(values, seed=0)
    # The 95% interval of a mean is about mean +/- 1.96 standard errors.
    assert low == pytest.approx(mean - 1.96 * sem, abs=0.2 * 1.96 * sem)
    assert high == pytest.approx(mean + 1.96 * sem, abs=0.2 * 1.96 * sem)


def test_higher_confidence_and_less_data_widen_the_interval() -> None:
    values = _normal_sample(50)
    low80, high80 = bootstrap_ci(values, confidence=0.80, seed=0)
    low99, high99 = bootstrap_ci(values, confidence=0.99, seed=0)
    assert high99 - low99 > high80 - low80
    low_small, high_small = bootstrap_ci(values[:10], seed=0)
    low_big, high_big = bootstrap_ci(_normal_sample(500), seed=0)
    assert high_small - low_small > high_big - low_big


@pytest.mark.parametrize(
    ("values", "kwargs"),
    [
        ([], {}),
        ([1.0, 2.0], {"confidence": 0.0}),
        ([1.0, 2.0], {"confidence": 1.0}),
        ([1.0, 2.0], {"confidence": 1.5}),
        ([1.0, 2.0], {"n_resamples": 0}),
    ],
)
def test_invalid_arguments_raise_value_error(values: list[float], kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        bootstrap_ci(values, seed=0, **kwargs)
