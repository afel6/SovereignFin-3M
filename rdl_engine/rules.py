"""Rule-based baseline: transparent checks over the point-in-time features."""

import numpy as np
import pandas as pd

from rdl_engine.features import APPROVAL_THRESHOLD, NEAR_THRESHOLD_SHARE, SPLIT_WINDOW_DAYS

SPIKE_FACTOR = 10.0
DUPLICATE_MIN_DAYS = 1
DUPLICATE_MAX_DAYS = 30
NEW_VENDOR_DAYS = 30
MIN_SPLIT_NEIGHBOURS = 2
RULES = ("amount_spike", "duplicate_invoice", "weekend_payment", "new_vendor_large")


def rule_hits(features: pd.DataFrame) -> pd.DataFrame:
    """One boolean column per rule, same index as the features."""
    days = features["days_since_same_amount"]
    age = features["vendor_age_days"]
    hits = {
        "amount_spike": (features["pair_prev_count"] >= 1)
        & (features["pair_median_ratio"] > SPIKE_FACTOR),
        "duplicate_invoice": (days >= DUPLICATE_MIN_DAYS) & (days <= DUPLICATE_MAX_DAYS),
        "weekend_payment": features["paid_is_weekend"] == 1,
        "new_vendor_large": (age >= 0)
        & (age <= NEW_VENDOR_DAYS)
        & (features["company_p99_ratio"] >= 1),
    }
    return pd.DataFrame(hits, index=features.index)[list(RULES)]


def rule_score(features: pd.DataFrame) -> np.ndarray:
    """Share of rules that fire, in [0, 1]."""
    return rule_hits(features).to_numpy().sum(axis=1) / len(RULES)


def _near_threshold(features: pd.DataFrame) -> np.ndarray:
    amount = np.expm1(features["log_amount"].to_numpy())
    just_under = (amount >= NEAR_THRESHOLD_SHARE * APPROVAL_THRESHOLD) & (
        amount < APPROVAL_THRESHOLD
    )
    return just_under & (features["near_threshold_within_3d"].to_numpy() >= MIN_SPLIT_NEIGHBOURS)


def reasons(features: pd.DataFrame) -> list[list[str]]:
    """Human-readable reasons per row, in rule order, only those that apply."""
    hits = rule_hits(features)
    ratio = features["pair_median_ratio"].to_numpy()
    gap = features["days_since_same_amount"].to_numpy()
    age = features["vendor_age_days"].to_numpy()
    near_count = features["near_threshold_within_3d"].to_numpy()
    threshold = f"{APPROVAL_THRESHOLD:,.0f}"
    checks = (
        (
            hits["amount_spike"].to_numpy(),
            lambda i: f"Amount is {ratio[i]:.1f}x the median of recent invoices from this vendor",
        ),
        (
            hits["duplicate_invoice"].to_numpy(),
            lambda i: f"Same amount as an invoice from this vendor {int(gap[i])} days earlier",
        ),
        (hits["weekend_payment"].to_numpy(), lambda i: "Paid on a weekend"),
        (
            hits["new_vendor_large"].to_numpy(),
            lambda i: (
                f"New vendor (onboarded {int(age[i])} days before the invoice) with an amount "
                "at or above the company's 99th percentile"
            ),
        ),
        (
            _near_threshold(features),
            lambda i: (
                f"{int(near_count[i])} other invoices from this vendor within "
                f"{SPLIT_WINDOW_DAYS} days just under the {threshold} approval threshold"
            ),
        ),
    )
    out: list[list[str]] = [[] for _ in range(len(features))]
    for mask, message in checks:
        for i in np.flatnonzero(mask):
            out[i].append(message(i))
    return out
