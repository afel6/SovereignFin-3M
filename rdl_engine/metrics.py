"""Ranking metrics, per-month alert budgets and a paired bootstrap."""

import math
from dataclasses import dataclass

import numpy as np
from sklearn.metrics import roc_auc_score

ALERT_SHARE = 0.005
BOOTSTRAP_SAMPLES = 1000
CI_LEVEL = 0.95
PERCENT = 100.0
CEIL_TOLERANCE = 1e-9


def average_precision(y, scores) -> float:
    """Average precision with tied scores grouped into one threshold."""
    y = np.asarray(y)
    scores = np.asarray(scores, dtype=np.float64)
    positives = int(np.count_nonzero(y))
    if positives == 0:
        return 0.0
    order = np.argsort(-scores, kind="stable")
    sorted_scores = scores[order]
    true_pos = np.cumsum(y[order] > 0)
    ends = np.append(np.flatnonzero(sorted_scores[1:] != sorted_scores[:-1]), len(y) - 1)
    precision = true_pos[ends] / (ends + 1)
    recall = true_pos[ends] / positives
    return float(np.sum(np.diff(recall, prepend=0.0) * precision))


def roc_auc(y, scores) -> float:
    return float(roc_auc_score(y, scores))


def _slots(share: float, count: int) -> int:
    return math.ceil(share * count - CEIL_TOLERANCE)


def _month_weights(scores: np.ndarray, slots: int) -> np.ndarray:
    weights = np.zeros(len(scores), dtype=np.float64)
    if slots <= 0:
        return weights
    kth = np.sort(scores)[::-1][slots - 1]
    above = scores > kth
    tied = scores == kth
    weights[above] = 1.0
    weights[tied] = (slots - int(above.sum())) / int(tied.sum())
    return weights


def alert_weights(scores, months, share=ALERT_SHARE) -> np.ndarray:
    """Alert weight per item: top ceil(share * n) of each month, ties split."""
    scores = np.asarray(scores, dtype=np.float64)
    months = np.asarray(months)
    weights = np.zeros(len(scores), dtype=np.float64)
    for month in np.unique(months):
        mask = months == month
        weights[mask] = _month_weights(scores[mask], _slots(share, int(mask.sum())))
    return weights


def budget_recall(y, scores, months, share=ALERT_SHARE) -> float:
    y = np.asarray(y)
    positives = float(np.count_nonzero(y))
    if positives == 0:
        return 0.0
    weights = alert_weights(scores, months, share)
    return float(np.sum(weights * (y > 0)) / positives)


def budget_ceiling(y, months, share=ALERT_SHARE) -> float:
    y = np.asarray(y)
    months = np.asarray(months)
    positives = int(np.count_nonzero(y))
    if positives == 0:
        return 0.0
    total = 0
    for month in np.unique(months):
        mask = months == month
        total += min(_slots(share, int(mask.sum())), int(np.count_nonzero(y[mask])))
    return total / positives


@dataclass(frozen=True)
class Bootstrap:
    diff: float
    low: float
    high: float


def _mean_ap(y, score_list, idx) -> float:
    return float(np.mean([average_precision(y[idx], s[idx]) for s in score_list]))


def paired_bootstrap(
    y,
    scores_a: list[np.ndarray],
    scores_b: list[np.ndarray],
    samples=BOOTSTRAP_SAMPLES,
    seed=0,
    level=CI_LEVEL,
) -> Bootstrap:
    """Mean AP of b minus mean AP of a, with a percentile interval."""
    y = np.asarray(y)
    if not np.any(y > 0):
        raise ValueError("The paired bootstrap needs at least one positive item.")
    scores_a = [np.asarray(s, dtype=np.float64) for s in scores_a]
    scores_b = [np.asarray(s, dtype=np.float64) for s in scores_b]
    everything = np.arange(len(y))
    diff = _mean_ap(y, scores_b, everything) - _mean_ap(y, scores_a, everything)
    rng = np.random.default_rng(seed)
    diffs = np.empty(samples, dtype=np.float64)
    for i in range(samples):
        idx = rng.integers(0, len(y), size=len(y))
        while not np.any(y[idx] > 0):
            idx = rng.integers(0, len(y), size=len(y))
        diffs[i] = _mean_ap(y, scores_b, idx) - _mean_ap(y, scores_a, idx)
    tail = (1.0 - level) / 2.0 * PERCENT
    low, high = np.percentile(diffs, [tail, PERCENT - tail])
    return Bootstrap(diff=float(diff), low=float(low), high=float(high))


@dataclass(frozen=True)
class _Ranking:
    """Labels in descending-score order with the end position of each tied-score group."""

    labels: np.ndarray
    order: np.ndarray
    ends: np.ndarray


def _rank(y, scores) -> _Ranking:
    y = np.asarray(y)
    scores = np.asarray(scores, dtype=np.float64)
    order = np.argsort(-scores, kind="stable")
    sorted_scores = scores[order]
    ends = np.append(np.flatnonzero(sorted_scores[1:] != sorted_scores[:-1]), len(y) - 1)
    return _Ranking(labels=(y[order] > 0).astype(np.float64), order=order, ends=ends)


def _ap_of_counts(ranking: _Ranking, counts) -> float:
    weights = np.asarray(counts, dtype=np.float64)[ranking.order]
    seen = np.cumsum(weights)[ranking.ends]
    true_pos = np.cumsum(weights * ranking.labels)[ranking.ends]
    total = true_pos[-1]
    if total == 0:
        return 0.0
    precision = np.divide(true_pos, seen, out=np.zeros_like(true_pos), where=seen > 0)
    return float(np.sum(np.diff(true_pos / total, prepend=0.0) * precision))


def weighted_average_precision(y, scores, counts) -> float:
    """Average precision of the sample that repeats row i `counts[i]` times."""
    return _ap_of_counts(_rank(y, scores), counts)


def mean_ap(y, arrays) -> float:
    """Mean average precision over several score arrays."""
    return float(np.mean([average_precision(y, a) for a in arrays]))


@dataclass(frozen=True)
class Interval:
    point: float
    low: float
    high: float


def percentile_interval(values: np.ndarray, point: float, level=CI_LEVEL) -> Interval:
    """Percentile interval of resampled values around a point estimate."""
    tail = (1.0 - level) / 2.0 * PERCENT
    low, high = np.percentile(values, [tail, PERCENT - tail])
    return Interval(point=float(point), low=float(low), high=float(high))


def bootstrap_mean_aps(y, models, samples=BOOTSTRAP_SAMPLES, seed=0) -> np.ndarray:
    """Per model, the mean AP over its score arrays on each shared bootstrap resample."""
    y = np.asarray(y)
    if not np.any(y > 0):
        raise ValueError("The bootstrap needs at least one positive item.")
    rankings = [[_rank(y, a) for a in arrays] for arrays in models]
    rng = np.random.default_rng(seed)
    out = np.empty((len(rankings), samples), dtype=np.float64)
    for i in range(samples):
        idx = rng.integers(0, len(y), size=len(y))
        while not np.any(y[idx] > 0):
            idx = rng.integers(0, len(y), size=len(y))
        counts = np.bincount(idx, minlength=len(y))
        for m, ranks in enumerate(rankings):
            out[m, i] = float(np.mean([_ap_of_counts(r, counts) for r in ranks]))
    return out


def verdict(b: Bootstrap) -> str:
    if b.low > 0:
        return "above zero"
    if b.high < 0:
        return "below zero"
    return "includes zero"
