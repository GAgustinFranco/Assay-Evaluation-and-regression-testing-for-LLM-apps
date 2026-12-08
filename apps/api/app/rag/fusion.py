"""Reciprocal Rank Fusion (Cormack et al., 2009): merge ranked lists using ranks only.

Vector distances and full-text scores live on incomparable scales; RRF ignores the scores and
gives each item sum(1 / (k + rank)) over the lists it appears in. k=60 is the paper's default:
it damps the advantage of being first in a single list.
"""

from collections.abc import Hashable, Sequence

DEFAULT_RRF_K = 60


def reciprocal_rank_fusion[T: Hashable](
    rankings: Sequence[Sequence[T]], *, k: int = DEFAULT_RRF_K
) -> list[tuple[T, float]]:
    """(item, fused score), best first. Ties keep first-seen order (Python's sort is stable)."""
    scores: dict[T, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda pair: pair[1], reverse=True)
