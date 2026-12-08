"""Retrieval metrics over a labeled set: recall@k and reciprocal rank (for MRR)."""

from collections.abc import Collection, Hashable, Sequence


def dedupe[T: Hashable](items: Sequence[T]) -> list[T]:
    """Keep the first occurrence of each item (e.g. chunk hits -> distinct documents)."""
    return list(dict.fromkeys(items))  # dicts preserve insertion order


def recall_at_k[T: Hashable](retrieved: Sequence[T], relevant: Collection[T], k: int) -> float:
    """Share of the relevant items found in the top k retrieved ones."""
    if not relevant:
        raise ValueError("a labeled case needs at least one relevant item")
    return len(set(retrieved[:k]) & set(relevant)) / len(set(relevant))


def reciprocal_rank[T: Hashable](retrieved: Sequence[T], relevant: Collection[T]) -> float:
    """1 / rank of the first relevant item; 0 when none is retrieved."""
    for rank, item in enumerate(retrieved, start=1):
        if item in relevant:
            return 1.0 / rank
    return 0.0
