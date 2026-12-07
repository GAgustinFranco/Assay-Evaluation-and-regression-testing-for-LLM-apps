"""Calibration statistics: how well two raters agree on the same items, with three classes
(correct / partial / incorrect).

Used for judge vs human (is the LLM judge a good stand-in for people?) and for human test-retest
(does the same person give the same label twice?). Pure functions, no database or LLM code.

- Percent agreement: share of items where both raters chose the same class.
- Cohen's kappa: agreement corrected for chance, (p_o - p_e) / (1 - p_e), where p_e is the
  agreement expected if both raters labelled at random with their own class frequencies.
  1 = perfect, 0 = no better than chance, < 0 = worse than chance.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from app.models.label import HumanLabelValue

# Row/column order of every confusion matrix.
CLASSES: tuple[HumanLabelValue, ...] = (
    HumanLabelValue.CORRECT,
    HumanLabelValue.PARTIAL,
    HumanLabelValue.INCORRECT,
)

# Same bands as the web review queue's `isBorderline`: judge scores in [1/3, 2/3] read as partial.
PARTIAL_LOW = 1 / 3
PARTIAL_HIGH = 2 / 3

Pair = tuple[HumanLabelValue, HumanLabelValue]


def judge_class(score: float) -> HumanLabelValue:
    """Map a 0..1 judge score to the human label scale."""
    if score > PARTIAL_HIGH:
        return HumanLabelValue.CORRECT
    if score < PARTIAL_LOW:
        return HumanLabelValue.INCORRECT
    return HumanLabelValue.PARTIAL


def confusion_matrix(pairs: Iterable[Pair]) -> list[list[int]]:
    """Counts of (row rater, column rater) classes, both in `CLASSES` order."""
    index = {label: position for position, label in enumerate(CLASSES)}
    matrix = [[0] * len(CLASSES) for _ in CLASSES]
    for row, column in pairs:
        matrix[index[row]][index[column]] += 1
    return matrix


def percent_agreement(matrix: Sequence[Sequence[int]]) -> float | None:
    """Observed agreement p_o (0..1): the diagonal over the total. None without items."""
    total = sum(map(sum, matrix))
    if total == 0:
        return None
    return sum(matrix[i][i] for i in range(len(matrix))) / total


def cohen_kappa(matrix: Sequence[Sequence[int]]) -> float | None:
    """Cohen's kappa from a square confusion matrix.

    None when undefined: no items, or chance agreement is already 1 (both raters always used
    the same single class, so there is nothing to correct for).
    """
    total = sum(map(sum, matrix))
    observed = percent_agreement(matrix)
    if observed is None:
        return None
    size = len(matrix)
    row_totals = [sum(row) for row in matrix]
    column_totals = [sum(matrix[r][c] for r in range(size)) for c in range(size)]
    expected = sum(r * c for r, c in zip(row_totals, column_totals, strict=True)) / total**2
    if expected == 1:
        return None
    return (observed - expected) / (1 - expected)


@dataclass(frozen=True)
class Agreement:
    n: int
    percent: float | None
    kappa: float | None
    matrix: list[list[int]]


def agreement(pairs: Iterable[Pair]) -> Agreement:
    matrix = confusion_matrix(pairs)
    return Agreement(
        n=sum(map(sum, matrix)),
        percent=percent_agreement(matrix),
        kappa=cohen_kappa(matrix),
        matrix=matrix,
    )
