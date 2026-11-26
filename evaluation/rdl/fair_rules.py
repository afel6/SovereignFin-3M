"""A stronger transparent rules baseline over the point-in-time features.

The five rules use the generator's own constants (approval threshold, weekend, 99th
percentile), so this is an informed rules baseline; the duplicate window is chosen on the
train window.
"""

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from rdl_engine import metrics, rules
from rdl_engine.dataset import Split
from rdl_engine.features import APPROVAL_THRESHOLD, NEAR_THRESHOLD_SHARE
from rdl_engine.train import FittedModel, TrainConfig

FAIR_RULES = (
    "amount_spike",
    "duplicate_invoice",
    "split_payment",
    "weekend_payment",
    "new_vendor_large",
)
DUPLICATE = "duplicate_invoice"
LOGISTIC_MAX_ITER = 1000
RULES_FAIR = "rules_fair"
RULES_WEIGHTED = "rules_weighted"


@dataclass(frozen=True)
class DuplicateWindow:
    """The chosen duplicate window and its train-target scores, with the 1-30 day window's."""

    max_days: int
    precision: float
    recall: float
    f1: float
    wide_precision: float
    wide_recall: float


def _duplicate_hit(features: pd.DataFrame, max_days: int) -> np.ndarray:
    days = features["days_since_same_amount"].to_numpy()
    return (days >= rules.DUPLICATE_MIN_DAYS) & (days <= max_days)


def _split_hit(features: pd.DataFrame) -> np.ndarray:
    amount = np.expm1(features["log_amount"].to_numpy())
    just_under = (amount >= NEAR_THRESHOLD_SHARE * APPROVAL_THRESHOLD) & (
        amount < APPROVAL_THRESHOLD
    )
    near = features["near_threshold_within_3d"].to_numpy()
    return just_under & (near >= rules.MIN_SPLIT_NEIGHBOURS)


def fair_hits(features: pd.DataFrame, max_days: int) -> pd.DataFrame:
    """One boolean column per fair rule, same index as the features."""
    base = rules.rule_hits(features)
    hits = {
        "amount_spike": base["amount_spike"].to_numpy(),
        "duplicate_invoice": _duplicate_hit(features, max_days),
        "split_payment": _split_hit(features),
        "weekend_payment": base["weekend_payment"].to_numpy(),
        "new_vendor_large": base["new_vendor_large"].to_numpy(),
    }
    return pd.DataFrame(hits, index=features.index)[list(FAIR_RULES)]


def _scores(hit: np.ndarray, label: np.ndarray) -> tuple[float, float, float]:
    """Precision, recall and F1 of a hit mask; 0 where a ratio has no denominator."""
    true_pos = float(np.sum(hit & label))
    precision = true_pos / hit.sum() if hit.any() else 0.0
    recall = true_pos / label.sum() if label.any() else 0.0
    total = precision + recall
    return precision, recall, (2 * precision * recall / total if total > 0 else 0.0)


def choose_duplicate_window(train: Split) -> DuplicateWindow:
    """The duplicate window 1..30 days with the best train-target F1; ties keep the shorter."""
    features = train.features.iloc[train.target_pos]
    label = train.types[DUPLICATE].to_numpy().astype(bool)
    by_days = {
        days: _scores(_duplicate_hit(features, days), label)
        for days in range(rules.DUPLICATE_MIN_DAYS, rules.DUPLICATE_MAX_DAYS + 1)
    }
    best = max(by_days, key=lambda days: (by_days[days][2], -days))
    wide_precision, wide_recall, _ = by_days[rules.DUPLICATE_MAX_DAYS]
    precision, recall, f1 = by_days[best]
    return DuplicateWindow(best, precision, recall, f1, wide_precision, wide_recall)


def _fitted(name: str, val: Split, predict: Callable[[Split], np.ndarray]) -> FittedModel:
    val_ap = metrics.average_precision(val.y, predict(val)[val.target_pos])
    return FittedModel(name, val_ap, predict)


def fit_rule_count(train: Split, val: Split, config: TrainConfig) -> FittedModel:
    """Share of the five fair rules that fire; `config` is unused."""
    max_days = choose_duplicate_window(train).max_days

    def predict(split: Split) -> np.ndarray:
        hits = fair_hits(split.features, max_days).to_numpy()
        return hits.sum(axis=1) / len(FAIR_RULES)

    return _fitted(RULES_FAIR, val, predict)


def fit_rule_weights(train: Split, val: Split, config: TrainConfig) -> FittedModel:
    """Logistic regression over the fair rule hits; `config` is unused."""
    max_days = choose_duplicate_window(train).max_days
    hits = fair_hits(train.features.iloc[train.target_pos], max_days).to_numpy(dtype=float)
    model = LogisticRegression(max_iter=LOGISTIC_MAX_ITER).fit(hits, train.y)

    def predict(split: Split) -> np.ndarray:
        rows = fair_hits(split.features, max_days).to_numpy(dtype=float)
        return model.predict_proba(rows)[:, 1]

    return _fitted(RULES_WEIGHTED, val, predict)
