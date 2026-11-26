"""Bootstrap intervals of the test AUPRC per model and target, and paired differences."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from rdl_engine import metrics
from rdl_engine.data import T1_TYPES
from rdl_engine.dataset import Split
from rdl_engine.metrics import Interval

TARGET_ALL = "all"
TARGETS = (TARGET_ALL, *T1_TYPES)


@dataclass(frozen=True)
class Comparison:
    base: str
    other: str
    diff: float
    low: float
    high: float
    verdict: str
    seeds_agree: bool


@dataclass(frozen=True)
class Intervals:
    by_model: dict[str, dict[str, Interval | None]]
    comparisons: tuple[Comparison, ...]
    samples: int


def _target_rows(test: Split, target: str) -> tuple[np.ndarray, np.ndarray]:
    """Row mask and labels of one target; a type keeps its positives and all normal rows."""
    if target == TARGET_ALL:
        return np.ones(len(test.y), dtype=bool), np.asarray(test.y)
    column = test.types[target].to_numpy()
    rows = (column == 1) | (np.asarray(test.y) == 0)
    return rows, column[rows]


def _seeds_agree(y: np.ndarray, base: list[np.ndarray], other: list[np.ndarray]) -> bool:
    """True when every seed of `other` is on the same side of every seed of `base`."""
    base_aps = [metrics.average_precision(y, a) for a in base]
    gaps = [metrics.average_precision(y, a) - b for a in other for b in base_aps]
    return all(g > 0 for g in gaps) or all(g < 0 for g in gaps)


def _comparisons(
    comparisons: Sequence[tuple[str, str]],
    labels: list[str],
    y: np.ndarray,
    scores: dict[str, list[np.ndarray]],
    resamples: np.ndarray,
) -> tuple[Comparison, ...]:
    out = []
    for base, other in comparisons:
        values = resamples[labels.index(other)] - resamples[labels.index(base)]
        diff = metrics.mean_ap(y, scores[other]) - metrics.mean_ap(y, scores[base])
        interval = metrics.percentile_interval(values, diff)
        boot = metrics.Bootstrap(diff, interval.low, interval.high)
        agree = _seeds_agree(y, scores[base], scores[other])
        verdict = metrics.verdict(boot)
        out.append(Comparison(base, other, diff, interval.low, interval.high, verdict, agree))
    return tuple(out)


def compute_intervals(
    test: Split,
    scores: dict[str, list[np.ndarray]],
    comparisons: Sequence[tuple[str, str]],
    samples: int,
    seed: int = 0,
) -> Intervals:
    """Intervals per model and target on shared resamples; comparisons use the all-target ones."""
    labels = list(scores)
    by_model: dict[str, dict[str, Interval | None]] = {m: {} for m in labels}
    pairs: tuple[Comparison, ...] = ()
    for target in TARGETS:
        rows, y = _target_rows(test, target)
        if not np.any(y > 0):
            for m in labels:
                by_model[m][target] = None
            continue
        arrays = {m: [np.asarray(a)[rows] for a in scores[m]] for m in labels}
        resamples = metrics.bootstrap_mean_aps(y, [arrays[m] for m in labels], samples, seed)
        for i, m in enumerate(labels):
            point = metrics.mean_ap(y, arrays[m])
            by_model[m][target] = metrics.percentile_interval(resamples[i], point)
        if target == TARGET_ALL:
            pairs = _comparisons(comparisons, labels, y, arrays, resamples)
    return Intervals(by_model, pairs, samples)
