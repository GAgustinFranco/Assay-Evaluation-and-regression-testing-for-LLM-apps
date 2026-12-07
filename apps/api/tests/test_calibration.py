"""Calibration stats against hand-computed values and an independent, label-list reference."""

import random

import pytest

from app.models.label import HumanLabelValue
from app.services.calibration import (
    CLASSES,
    agreement,
    cohen_kappa,
    confusion_matrix,
    judge_class,
    percent_agreement,
)

C, P, X = HumanLabelValue.CORRECT, HumanLabelValue.PARTIAL, HumanLabelValue.INCORRECT


def _pairs_from(matrix: list[list[int]]) -> list[tuple[HumanLabelValue, HumanLabelValue]]:
    return [
        (CLASSES[r], CLASSES[c])
        for r, row in enumerate(matrix)
        for c, count in enumerate(row)
        for _ in range(count)
    ]


def test_judge_scores_map_to_the_review_bands() -> None:
    assert [judge_class(s) for s in (0.0, 0.33, 1 / 3, 0.5, 2 / 3, 0.67, 1.0)] == [
        X,
        X,
        P,
        P,
        P,
        C,
        C,
    ]


def test_known_three_class_example() -> None:
    # Rows: human, columns: judge. p_o = 22/30; p_e = (12*13 + 10*8 + 8*9) / 900 = 308/900;
    # kappa = (660 - 308) / (900 - 308) = 352/592 = 22/37.
    matrix = [[10, 2, 0], [3, 5, 2], [0, 1, 7]]
    assert confusion_matrix(_pairs_from(matrix)) == matrix
    assert percent_agreement(matrix) == pytest.approx(22 / 30)
    assert cohen_kappa(matrix) == pytest.approx(22 / 37)


def test_classic_two_class_example() -> None:
    # The textbook yes/no example: 20 + 15 agreements out of 50, p_e = 0.5, kappa = 0.4.
    matrix = [[20, 5, 0], [10, 15, 0], [0, 0, 0]]
    assert percent_agreement(matrix) == pytest.approx(0.7)
    assert cohen_kappa(matrix) == pytest.approx(0.4)


def test_edge_cases() -> None:
    empty = agreement([])
    assert (empty.n, empty.percent, empty.kappa) == (0, None, None)
    assert cohen_kappa([[3, 0, 0], [0, 4, 0], [0, 0, 5]]) == pytest.approx(1.0)
    # Both raters always said "correct": chance agreement is 1, kappa is undefined.
    only_correct = agreement([(C, C)] * 4)
    assert (only_correct.percent, only_correct.kappa) == (1.0, None)
    # Systematic disagreement is worse than chance.
    assert (cohen_kappa([[0, 5, 0], [5, 0, 0], [0, 0, 0]]) or 0) < 0


def _reference_kappa(first: list[HumanLabelValue], second: list[HumanLabelValue]) -> float:
    """Kappa straight from the definition on two label lists (no confusion matrix)."""
    n = len(first)
    observed = sum(a == b for a, b in zip(first, second, strict=True)) / n
    expected = sum((first.count(k) / n) * (second.count(k) / n) for k in CLASSES)
    return (observed - expected) / (1 - expected)


def test_matches_a_reference_implementation_on_random_labels() -> None:
    rng = random.Random(16)
    for _ in range(20):
        pairs = [(rng.choice(CLASSES), rng.choice(CLASSES)) for _ in range(rng.randint(5, 60))]
        result = agreement(pairs)
        human = [h for h, _ in pairs]
        judge = [j for _, j in pairs]
        assert result.kappa == pytest.approx(_reference_kappa(human, judge))
        assert result.n == len(pairs)
