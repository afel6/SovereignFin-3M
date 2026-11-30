"""Ranking metrics for passage retrieval: recall and reciprocal rank at a cutoff."""

from collections.abc import Collection, Sequence


def _check(relevant: Collection[str], k: int) -> None:
    if k < 1:
        raise ValueError("k must be at least 1")
    if not relevant:
        raise ValueError("the relevant set must not be empty")


def recall_at_k(ranked: Sequence[str], relevant: Collection[str], k: int) -> float:
    """Share of the relevant ids found in the first k ranked ids (repeats count once)."""
    _check(relevant, k)
    wanted = set(relevant)
    return len(set(ranked[:k]) & wanted) / len(wanted)


def mrr_at_k(ranked: Sequence[str], relevant: Collection[str], k: int) -> float:
    """Reciprocal of the 1-based position of the first relevant id within the first k, else 0."""
    _check(relevant, k)
    wanted = set(relevant)
    for position, context_id in enumerate(ranked[:k], start=1):
        if context_id in wanted:
            return 1 / position
    return 0.0
