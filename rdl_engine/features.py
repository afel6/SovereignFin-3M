"""Point-in-time invoice features computed only from the snapshot passed in."""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from rdl_engine.data import PAYMENT_METHODS, SIZE_TIERS, VENDOR_CATEGORIES, Tables

APPROVAL_THRESHOLD = 10_000.0
NEAR_THRESHOLD_SHARE = 0.9
TRAIL_INVOICES = 12
SPLIT_WINDOW_DAYS = 3
NO_HISTORY_DAYS = 3650
P99 = 0.99
WEEKEND_FIRST_WEEKDAY = 5

FEATURE_COLUMNS = (
    "log_amount",
    "pair_median_ratio",
    "pair_prev_count",
    "days_since_prev_pair",
    "days_since_same_amount",
    "same_amount_prev_count",
    "pair_within_3d",
    "near_threshold_within_3d",
    "vendor_age_days",
    "vendor_prev_count",
    "company_p99_ratio",
    "invoice_weekday",
    "paid_is_weekend",
    "days_late",
    "payment_terms_days",
    "payment_method",
    "vendor_category",
    "size_tier",
)
CATEGORICAL_COLUMNS = ("payment_method", "vendor_category", "size_tier")


@dataclass(frozen=True)
class _History:
    """Rows of one group sorted by day; `lo:hi` are the strictly earlier rows."""

    order: np.ndarray
    lo: np.ndarray
    hi: np.ndarray
    sorted_day: np.ndarray

    @property
    def count(self) -> np.ndarray:
        return self.hi - self.lo

    def days_since_last(self, day: np.ndarray) -> np.ndarray:
        last = self.sorted_day[np.clip(self.hi - 1, 0, None)]
        return np.where(self.count > 0, day - last, NO_HISTORY_DAYS)


def _history(code: np.ndarray, day: np.ndarray, span: int) -> _History:
    key = code * span + day
    order = np.argsort(key, kind="stable")
    sorted_key = key[order]
    lo = np.searchsorted(sorted_key, code * span, side="left")
    hi = np.searchsorted(sorted_key, key, side="left")
    return _History(order, lo, hi, day[order])


def _window_counts(key: np.ndarray, member: np.ndarray | None = None) -> np.ndarray:
    """Other rows (optionally only `member` rows) within the split window of each row."""
    pool = np.sort(key if member is None else key[member])
    inside = np.searchsorted(pool, key + SPLIT_WINDOW_DAYS, side="right")
    inside = inside - np.searchsorted(pool, key - SPLIT_WINDOW_DAYS, side="left")
    own = 1 if member is None else member.astype(np.int64)
    return inside - own


def _trailing_median_ratio(history: _History, amount: np.ndarray) -> np.ndarray:
    sorted_amount = amount[history.order]
    steps = np.arange(1, TRAIL_INVOICES + 1)
    idx = history.hi[:, None] - steps[None, :]
    valid = idx >= history.lo[:, None]
    trail = np.where(valid, sorted_amount[np.clip(idx, 0, None)], np.nan)
    has_history = history.count > 0
    median = np.full(len(amount), np.nan)
    median[has_history] = np.nanmedian(trail[has_history], axis=1)
    usable = has_history & (median > 0)
    return np.where(usable, amount / np.where(usable, median, 1.0), 1.0)


def _company_p99_ratio(company: np.ndarray, amount: np.ndarray) -> np.ndarray:
    """amount / nearest-rank p99 of the company's amounts (same as method="inverted_cdf")."""
    order = np.lexsort((amount, company))
    sorted_amount = amount[order]
    sizes = np.bincount(company)
    starts = np.cumsum(sizes) - sizes
    rank = np.clip(np.ceil(sizes * P99 - 1), 0, None).astype(np.int64)
    p99 = sorted_amount[starts + rank][company]
    usable = p99 > 0
    return np.where(usable, amount / np.where(usable, p99, 1.0), 1.0)


def _codes(frame: pd.DataFrame, columns: list[str]) -> np.ndarray:
    return frame.groupby(columns, sort=False, dropna=False).ngroup().to_numpy(np.int64)


def _days(values: pd.Series) -> np.ndarray:
    return values.to_numpy().astype("datetime64[D]").astype(np.int64)


def _lookup(keys: pd.Series, table: pd.DataFrame, id_col: str, column: str) -> pd.Series:
    """Value of `column` for each key; None where the table has no such row."""
    unique = table.drop_duplicates(id_col)
    position = pd.Index(unique[id_col]).get_indexer(keys)
    values = unique[column].to_numpy(dtype=object)
    return pd.Series(np.where(position >= 0, values[np.clip(position, 0, None)], None))


def _category(values: pd.Series, vocabulary: tuple[str, ...]) -> np.ndarray:
    return pd.Index(vocabulary).get_indexer(values).astype(np.int64)


def _pair_features(tx: pd.DataFrame, day: np.ndarray, amount: np.ndarray) -> dict:
    pair = _codes(tx, ["company_id", "vendor_id"])
    same = _codes(tx.assign(amount=amount), ["company_id", "vendor_id", "amount"])
    vendor = _codes(tx, ["vendor_id"])
    pad = SPLIT_WINDOW_DAYS + 1
    off = day - day.min() + pad
    span = int(off.max()) + pad
    pair_hist = _history(pair, off, span)
    same_hist = _history(same, off, span)
    near = (amount >= NEAR_THRESHOLD_SHARE * APPROVAL_THRESHOLD) & (amount < APPROVAL_THRESHOLD)
    pair_key = pair * span + off
    return {
        "pair_median_ratio": _trailing_median_ratio(pair_hist, amount),
        "pair_prev_count": pair_hist.count,
        "days_since_prev_pair": pair_hist.days_since_last(off),
        "days_since_same_amount": same_hist.days_since_last(off),
        "same_amount_prev_count": same_hist.count,
        "pair_within_3d": _window_counts(pair_key),
        "near_threshold_within_3d": _window_counts(pair_key, near),
        "vendor_prev_count": _history(vendor, off, span).count,
    }


def _vendor_company_features(snap: Tables, day: np.ndarray) -> dict:
    tx = snap.transactions
    onboarded = _lookup(tx["vendor_id"], snap.vendors, "vendor_id", "onboarded_on")
    onboarded_day = _days(pd.to_datetime(onboarded))
    age = np.where(onboarded.notna(), day - onboarded_day, 0)
    terms = _lookup(tx["vendor_id"], snap.vendors, "vendor_id", "payment_terms_days")
    category = _lookup(tx["vendor_id"], snap.vendors, "vendor_id", "category")
    tier = _lookup(tx["company_id"], snap.companies, "company_id", "size_tier")
    return {
        "vendor_age_days": age,
        "payment_terms_days": terms.fillna(0).to_numpy(np.float64),
        "payment_method": _category(tx["payment_method"], PAYMENT_METHODS),
        "vendor_category": _category(category, VENDOR_CATEGORIES),
        "size_tier": _category(tier, SIZE_TIERS),
    }


def _payment_features(tx: pd.DataFrame) -> dict:
    paid = tx["paid_on"]
    late = (paid - tx["due_date"]).dt.days.fillna(0)
    weekend = paid.dt.day_of_week >= WEEKEND_FIRST_WEEKDAY
    return {
        "invoice_weekday": tx["invoice_date"].dt.day_of_week.to_numpy(),
        "paid_is_weekend": weekend.to_numpy(),
        "days_late": late.to_numpy(),
    }


def point_in_time_features(snap: Tables) -> pd.DataFrame:
    """One row per snapshot transaction (same order, indexed by txn_id)."""
    tx = snap.transactions
    day = _days(tx["invoice_date"])
    amount = tx["amount"].to_numpy(np.float64)
    if len(tx) == 0:
        columns = {name: np.empty(0) for name in FEATURE_COLUMNS}
        return _frame(columns, tx)
    columns = {"log_amount": np.log1p(amount)}
    columns |= _pair_features(tx, day, amount)
    columns |= _vendor_company_features(snap, day)
    columns |= _payment_features(tx)
    company = _codes(tx, ["company_id"])
    columns["company_p99_ratio"] = _company_p99_ratio(company, amount)
    return _frame(columns, tx)


def _frame(columns: dict, tx: pd.DataFrame) -> pd.DataFrame:
    index = pd.Index(tx["txn_id"].to_numpy(np.int64), name="txn_id")
    frame = pd.DataFrame(columns, index=index)[list(FEATURE_COLUMNS)]
    kinds = {c: np.int64 if c in CATEGORICAL_COLUMNS else np.float64 for c in FEATURE_COLUMNS}
    return frame.astype(kinds)
