"""Leak check: can the invoice-number format and the id alone find the anomalies?"""

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score
from sklearn.model_selection import GroupKFold
from sklearn.tree import DecisionTreeClassifier

from rdl_engine.data import T1_TYPES
from rdl_engine.dataset import MONTH_FORMAT

CV_FOLDS = 5
MIN_FOLDS = 2
MIN_CLASSES = 2
LEAK_MIN_LEAF = 100
LEAK_MAX_DEPTH = 10
MAX_LEAK_RATIO = 1.5
UNION = "union"


def format_features(invoice_numbers: pd.Series, txn_ids: pd.Series) -> pd.DataFrame:
    """Format-only features of the invoice number, plus the id."""
    shape = invoice_numbers.str.replace(r"[A-Za-z]", "A", regex=True)
    shape = shape.str.replace(r"\d", "9", regex=True)
    return pd.DataFrame(
        {
            "txn_id": txn_ids.to_numpy(),
            "length": invoice_numbers.str.len().to_numpy(),
            "digits": invoice_numbers.str.count(r"\d").to_numpy(),
            "letters": invoice_numbers.str.count(r"[A-Za-z]").to_numpy(),
            "others": invoice_numbers.str.count(r"[^A-Za-z0-9]").to_numpy(),
            "ends_letter": invoice_numbers.str[-1]
            .str.fullmatch(r"[A-Za-z]")
            .astype(int)
            .to_numpy(),
            "shape": pd.factorize(shape)[0],
        }
    )


def out_of_fold_auprc(
    features: pd.DataFrame, target: np.ndarray, groups: pd.Series
) -> float | None:
    """AUPRC of a decision tree scored on folds grouped by invoice month.

    None when a fold's training part holds only one class: that tree learns nothing.
    """
    scores = np.zeros(len(target))
    folds = min(CV_FOLDS, int(groups.nunique()))
    for train, test in GroupKFold(folds).split(features, target, groups):
        if len(np.unique(target[train])) < MIN_CLASSES:
            return None
        model = DecisionTreeClassifier(
            min_samples_leaf=LEAK_MIN_LEAF, max_depth=LEAK_MAX_DEPTH, random_state=0
        ).fit(features.iloc[train], target[train])
        scores[test] = model.predict_proba(features.iloc[test])[:, 1]
    return float(average_precision_score(target, scores))


def leak_ratios(
    transactions: pd.DataFrame, labels: pd.DataFrame
) -> dict[str, tuple[float, float] | None]:
    """Out-of-fold AUPRC and base rate per T1 type and for the union of the T1 types.

    An entry is None (not checked) when no fold can be formed or a fold trains on one class
    (for example a type with no labelled row).
    """
    features = format_features(transactions["invoice_number"], transactions["txn_id"])
    groups = transactions["invoice_date"].dt.strftime(MONTH_FORMAT)
    t1_labels = labels[labels["anomaly_type"].isin(T1_TYPES)]
    by_type = {
        kind: set(t1_labels.loc[t1_labels["anomaly_type"] == kind, "txn_id"]) for kind in T1_TYPES
    }
    by_type[UNION] = set(t1_labels["txn_id"])
    can_fold = groups.nunique() >= MIN_FOLDS
    result = {}
    for kind, ids in by_type.items():
        target = transactions["txn_id"].isin(ids).to_numpy().astype(int)
        auprc = out_of_fold_auprc(features, target, groups) if can_fold else None
        result[kind] = None if auprc is None else (auprc, float(target.mean()))
    return result
