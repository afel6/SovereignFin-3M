"""Which features mirror which injected anomaly rule, and the rule-blind feature set.

The rule-blind evaluation drops every feature that directly mirrors an injection rule. The
partial features it keeps still carry part of some rules: for a paid invoice, the kept
invoice_weekday + payment_terms_days + days_late give the payment weekday exactly (mod 7).
"""

import dataclasses
from dataclasses import dataclass

import pandas as pd

from rdl_engine.dataset import Split

DIRECT = "direct"
PARTIAL = "partial"
NONE = "none"
# Constant stand-in for a dropped column: no tree can split on it and a standardized network
# input is 0, so it has the same effect as removing the column.
BLIND_VALUE = 0.0

_SPLIT = "split_payment"
_SPIKE = "amount_spike"
_DUP = "duplicate_invoice"
_NEW = "new_vendor_large"
_WEEKEND = "weekend_payment"


@dataclass(frozen=True)
class FeatureRelation:
    """How one feature relates to the injection rules of the listed anomaly types."""

    feature: str
    types: tuple[str, ...]
    relation: str
    note: str


FEATURE_RELATIONS: tuple[FeatureRelation, ...] = (
    FeatureRelation(
        "log_amount",
        (_SPLIT, _SPIKE, _NEW),
        PARTIAL,
        "The raw amount. Split members are drawn at 90-99.9% of the 10,000 approval threshold, "
        "so a model can learn that band from it; spikes and new-vendor first invoices are large.",
    ),
    FeatureRelation(
        "pair_median_ratio",
        (_SPIKE,),
        DIRECT,
        "Amount over the median of the pair's last 12 invoices; a spike is drawn as 8-25 times "
        "the median of the pair's earlier invoices.",
    ),
    FeatureRelation(
        "pair_prev_count",
        (_SPIKE,),
        PARTIAL,
        "Earlier invoices of the pair; a spike needs at least 3.",
    ),
    FeatureRelation(
        "days_since_prev_pair",
        (_SPLIT, _DUP),
        PARTIAL,
        "Days since the pair's previous invoice; split members fall within 3 days of each other "
        "and a duplicate 1-30 days after its original.",
    ),
    FeatureRelation(
        "days_since_same_amount",
        (_DUP,),
        DIRECT,
        "Days since an earlier invoice of the pair with the same amount; a duplicate copies an "
        "invoice 1-30 days later.",
    ),
    FeatureRelation(
        "same_amount_prev_count",
        (_DUP,),
        DIRECT,
        "Earlier invoices of the pair with the same amount; a duplicate always has its original.",
    ),
    FeatureRelation(
        "pair_within_3d",
        (_SPLIT,),
        DIRECT,
        "Other invoices of the pair within 3 days; the window equals the 3-day span of a split "
        "event.",
    ),
    FeatureRelation(
        "near_threshold_within_3d",
        (_SPLIT,),
        DIRECT,
        "Other invoices of the pair within 3 days at 90-100% of the 10,000 approval threshold: "
        "the split injection itself.",
    ),
    FeatureRelation(
        "vendor_age_days",
        (_NEW,),
        DIRECT,
        "Days from vendor onboarding to the invoice; an injected vendor's large first invoice "
        "comes 0-10 days after onboarding.",
    ),
    FeatureRelation(
        "vendor_prev_count",
        (_NEW,),
        PARTIAL,
        "Earlier invoices of the vendor; the large invoice is an injected vendor's first.",
    ),
    FeatureRelation(
        "company_p99_ratio",
        (_NEW,),
        DIRECT,
        "Amount over the company's nearest-rank 99th percentile in the snapshot; the injected "
        "first invoice is drawn at or above the company's whole-period 99th percentile of the "
        "invoices before it was added, which the snapshot's percentile can differ from.",
    ),
    FeatureRelation(
        "invoice_weekday", (), NONE, "Weekday of the invoice date; no injection sets it."
    ),
    FeatureRelation(
        "paid_is_weekend",
        (_WEEKEND,),
        DIRECT,
        "Payment on a Saturday or Sunday; ordinary payments are moved to the next business day, "
        "so only injected payments fall on a weekend.",
    ),
    FeatureRelation(
        "days_late",
        (_NEW, _WEEKEND),
        PARTIAL,
        "Payment date minus due date; an injected first invoice is paid 5-15 days after the "
        "invoice (then moved to a business day), well before its 30-day due date, and a weekend "
        "move delays a payment by 1-6 days. With invoice_weekday and payment_terms_days it gives "
        "the payment weekday exactly. It also defines late_payment, which is not a T1 type.",
    ),
    FeatureRelation(
        "payment_terms_days",
        (_NEW,),
        PARTIAL,
        "Vendor payment terms; every injected vendor has 30-day terms.",
    ),
    FeatureRelation("payment_method", (), NONE, "Payment method; no injection sets it."),
    FeatureRelation("vendor_category", (), NONE, "Vendor category; no injection sets it."),
    FeatureRelation("size_tier", (), NONE, "Company size tier; no injection sets it."),
)

DROPPED_COLUMNS: tuple[str, ...] = tuple(
    r.feature for r in FEATURE_RELATIONS if r.relation == DIRECT
)
KEPT_COLUMNS: tuple[str, ...] = tuple(r.feature for r in FEATURE_RELATIONS if r.relation != DIRECT)


def blind_features(features: pd.DataFrame) -> pd.DataFrame:
    """A new frame with every directly mirroring column set to BLIND_VALUE."""
    blind = features.copy()
    for column in DROPPED_COLUMNS:
        blind[column] = blind[column].dtype.type(BLIND_VALUE)
    return blind


def blind_split(split: Split) -> Split:
    """The split with its features made rule-blind."""
    return dataclasses.replace(split, features=blind_features(split.features))
