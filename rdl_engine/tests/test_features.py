"""Tests for rdl_engine/features.py: point-in-time features on the fixture and hand-built rows."""

import dataclasses
import inspect
import math

import numpy as np
import pandas as pd
import pytest

from rdl_engine.data import WINDOWS, Tables, snapshot
from rdl_engine.dataset import build_split, build_splits
from rdl_engine.features import (
    CATEGORICAL_COLUMNS,
    FEATURE_COLUMNS,
    NO_HISTORY_DAYS,
    point_in_time_features,
)
from rdl_engine.tests.fixture_data import (
    DUPLICATE_GAP_DAYS,
    LATE_DAYS,
    SPIKE_MULTIPLE,
)

SPEC_COLUMNS = [
    "log_amount", "pair_median_ratio", "pair_prev_count", "days_since_prev_pair",
    "days_since_same_amount", "same_amount_prev_count", "pair_within_3d",
    "near_threshold_within_3d", "vendor_age_days", "vendor_prev_count", "company_p99_ratio",
    "invoice_weekday", "paid_is_weekend", "days_late", "payment_terms_days", "payment_method",
    "vendor_category", "size_tier",
]  # fmt: skip
TERMS = 30


@pytest.fixture
def splits(tables, labels):
    return build_splits(tables, labels)


def _tiny(rows, *, onboarded="2020-01-01", method="ach", category="software", size="M"):
    """One company, one vendor; rows are (txn_id, invoice 'YYYY-MM-DD', amount[, paid])."""
    companies = pd.DataFrame(
        {"company_id": [1], "ticker": ["AAA"], "company_name": ["Alpha"],
         "sector": ["Industrials"], "size_tier": [size]}
    )  # fmt: skip
    vendors = pd.DataFrame(
        {"vendor_id": [1], "vendor_name": ["V"], "country": ["US"], "category": [category],
         "onboarded_on": pd.to_datetime([onboarded]), "payment_terms_days": [TERMS]}
    )  # fmt: skip
    invoice = pd.to_datetime([r[1] for r in rows])
    transactions = pd.DataFrame(
        {
            "txn_id": np.array([r[0] for r in rows], dtype="int64"),
            "company_id": np.ones(len(rows), dtype="int64"),
            "vendor_id": np.ones(len(rows), dtype="int64"),
            "invoice_number": [f"INV-{r[0]}" for r in rows],
            "invoice_date": invoice,
            "due_date": invoice + pd.Timedelta(days=TERMS),
            "paid_on": pd.to_datetime([r[3] if len(r) > 3 else None for r in rows]),
            "amount": np.array([r[2] for r in rows], dtype="float64"),
            "payment_method": method,
        }
    )
    return Tables(companies=companies, vendors=vendors, transactions=transactions)


def _approx_row(row, expected):
    for name, value in expected.items():
        assert row[name] == pytest.approx(value), name


# ------------------------------------------------------------ frame contract


def test_feature_columns_exact_order():
    """Fails if a feature is renamed, dropped, added or reordered."""
    assert list(FEATURE_COLUMNS) == SPEC_COLUMNS
    assert tuple(CATEGORICAL_COLUMNS) == ("payment_method", "vendor_category", "size_tier")


def test_frame_layout(splits):
    """Fails if txn_id is a column, the index differs from the snapshot order, a NaN
    remains or a dtype is wrong."""
    split = splits["val"]
    features = split.features
    assert list(features.columns) == SPEC_COLUMNS
    assert "txn_id" not in features.columns
    assert list(features.index) == list(split.snapshot.transactions["txn_id"])
    assert not features.isna().any().any()
    for name in SPEC_COLUMNS:
        assert features[name].dtype == ("int64" if name in CATEGORICAL_COLUMNS else "float64")


def test_row_order_follows_the_snapshot(tables):
    """Fails if the output is sorted by pair or date instead of following the snapshot rows."""
    cut = WINDOWS[2].end
    sorted_snap = snapshot(tables, cut)
    shuffled = dataclasses.replace(
        sorted_snap,
        transactions=sorted_snap.transactions.iloc[::-1].reset_index(drop=True),
    )
    a = point_in_time_features(sorted_snap)
    b = point_in_time_features(shuffled)
    assert list(b.index) == list(a.index[::-1])
    pd.testing.assert_frame_equal(b.loc[a.index], a)


def test_features_do_not_mutate_the_snapshot(tables):
    """Fails if computing features changes the snapshot frames."""
    snap = snapshot(tables, WINDOWS[1].end)
    before = [f.copy(deep=True) for f in dataclasses.astuple(snap)]
    point_in_time_features(snap)
    for original, frame in zip(before, dataclasses.astuple(snap), strict=True):
        pd.testing.assert_frame_equal(original, frame)


# --------------------------------------------------------- hand-built values


def test_hand_checked_values_on_three_rows():
    """Fails if any feature uses same-day invoices as earlier history, or a formula is off."""
    rows = [(1, "2023-01-10", 100.0), (2, "2023-02-10", 300.0), (3, "2023-02-10", 100.0)]
    f = point_in_time_features(_tiny(rows, onboarded="2022-12-31"))
    base = {"payment_terms_days": TERMS, "near_threshold_within_3d": 0, "paid_is_weekend": 0,
            "days_late": 0}  # fmt: skip
    _approx_row(f.loc[1], base | {
        "log_amount": math.log1p(100), "pair_median_ratio": 1.0, "pair_prev_count": 0,
        "days_since_prev_pair": NO_HISTORY_DAYS, "days_since_same_amount": NO_HISTORY_DAYS,
        "same_amount_prev_count": 0, "pair_within_3d": 0, "vendor_age_days": 10,
        "vendor_prev_count": 0, "company_p99_ratio": 100 / 300, "invoice_weekday": 1,
    })  # fmt: skip
    _approx_row(f.loc[2], base | {
        "pair_median_ratio": 3.0, "pair_prev_count": 1, "days_since_prev_pair": 31,
        "days_since_same_amount": NO_HISTORY_DAYS, "same_amount_prev_count": 0,
        "pair_within_3d": 1, "vendor_age_days": 41, "vendor_prev_count": 1,
        "company_p99_ratio": 1.0, "invoice_weekday": 4,
    })  # fmt: skip
    _approx_row(f.loc[3], base | {
        "pair_median_ratio": 1.0, "pair_prev_count": 1, "days_since_prev_pair": 31,
        "days_since_same_amount": 31, "same_amount_prev_count": 1, "pair_within_3d": 1,
        "vendor_prev_count": 1, "company_p99_ratio": 100 / 300,
    })  # fmt: skip


def test_median_uses_only_the_last_twelve_earlier_invoices():
    """Fails if the median covers more than the 12 most recent earlier pair invoices."""
    dates = pd.date_range("2021-01-01", periods=26, freq="MS").strftime("%Y-%m-%d")
    amounts = [1000.0] * 13 + [100.0] * 13
    rows = [(i + 1, d, a) for i, (d, a) in enumerate(zip(dates, amounts, strict=True))]
    f = point_in_time_features(_tiny(rows))
    assert f.loc[26, "pair_median_ratio"] == pytest.approx(1.0)
    assert f.loc[26, "pair_prev_count"] == 25


def test_unpaid_row_has_no_payment_features():
    """Fails if an unpaid row gets a weekend flag or days_late from a missing date."""
    f = point_in_time_features(_tiny([(1, "2023-01-10", 100.0)]))
    assert f.loc[1, "paid_is_weekend"] == 0
    assert f.loc[1, "days_late"] == 0


def test_paid_row_payment_features():
    """Fails if days_late is not paid - due, or Sunday is not a weekend."""
    # invoice 2023-01-10 -> due 2023-02-09; paid Sunday 2023-02-12 = 3 days late
    f = point_in_time_features(_tiny([(1, "2023-01-10", 100.0, "2023-02-12")]))
    assert f.loc[1, "days_late"] == 3
    assert f.loc[1, "paid_is_weekend"] == 1


@pytest.mark.parametrize(
    ("method", "category", "size", "codes"),
    [("ach", "software", "S", (0, 0, 0)), ("wire", "hardware", "M", (1, 1, 1)),
     ("card", "travel", "L", (3, 7, 2)), ("crypto", "gadgets", "XL", (-1, -1, -1))],
)  # fmt: skip
def test_categorical_codes(method, category, size, codes):
    """Fails if a code is not the index in the vocabulary or unknown is not -1."""
    f = point_in_time_features(
        _tiny([(1, "2023-01-10", 100.0)], method=method, category=category, size=size)
    )
    assert tuple(f.loc[1, list(CATEGORICAL_COLUMNS)]) == codes


# ------------------------------------------------------ crafted fixture rows


def _crafted(splits, fx, kind):
    for name in ("train", "val", "test"):
        yield name, splits[name].features.loc[fx.ids[f"{kind}/{name}"]]


def test_spike_rows_have_a_large_median_ratio(splits, fx):
    """Fails if the spike is not measured against the pair's earlier invoices."""
    for _, row in _crafted(splits, fx, "spike"):
        assert row["pair_median_ratio"] == pytest.approx(SPIKE_MULTIPLE, rel=0.05)
        assert row["pair_prev_count"] >= 1


def test_duplicate_rows_find_the_same_amount_ten_days_earlier(splits, fx):
    """Fails if the earlier identical-amount invoice is not found or counted."""
    for _, row in _crafted(splits, fx, "duplicate"):
        assert row["days_since_same_amount"] == DUPLICATE_GAP_DAYS
        assert row["same_amount_prev_count"] >= 1


@pytest.mark.parametrize("part", [0, 1, 2])
def test_split_rows_count_two_near_threshold_neighbours(splits, fx, part):
    """Fails if neighbours within 3 days just under 10,000 are miscounted."""
    for _, row in _crafted(splits, fx, f"split{part}"):
        assert row["near_threshold_within_3d"] == 2
        assert row["pair_within_3d"] == 2


def test_weekend_rows_flag_weekend_payment(splits, fx):
    """Fails if a Saturday payment is not flagged, or a weekday one is."""
    for _, row in _crafted(splits, fx, "weekend"):
        assert row["paid_is_weekend"] == 1
    for _, row in _crafted(splits, fx, "spike"):
        assert row["paid_is_weekend"] == 0


def test_new_vendor_rows(splits, fx):
    """Fails if vendor age is not counted in days from onboarding or p99 ratio is below 1."""
    ages = {"train": 19, "val": 10, "test": 10}
    for name, row in _crafted(splits, fx, "new_vendor"):
        assert row["vendor_age_days"] == ages[name]
        assert row["company_p99_ratio"] >= 1


def test_late_row_days_late(splits, fx):
    """Fails if days_late is not paid_on minus due_date."""
    assert splits["train"].features.loc[fx.ids["late"], "days_late"] == LATE_DAYS


def test_unpaid_rows_in_fixture(splits, fx):
    """Fails if unpaid invoices get payment-based values."""
    features = splits["test"].features
    for txn_id in fx.unpaid:
        assert features.loc[txn_id, "paid_is_weekend"] == 0
        assert features.loc[txn_id, "days_late"] == 0


def test_payment_after_the_cut_is_unseen(tables, splits):
    """Fails if a July payment on a June invoice still shows in the train features."""
    cut = pd.Timestamp(WINDOWS[0].end)
    tx = tables.transactions
    crossing = tx.loc[(tx["invoice_date"] <= cut) & (tx["paid_on"] > cut), "txn_id"]
    assert len(crossing) > 0
    rows = splits["train"].features.loc[crossing]
    assert (rows["days_late"] == 0).all()
    assert (rows["paid_is_weekend"] == 0).all()


# ----------------------------------------------------------- no leakage


def test_features_take_no_labels():
    """Fails if the feature function accepts a labels argument."""
    assert list(inspect.signature(point_in_time_features).parameters) == ["snap"]


def test_empty_labels_give_identical_features(tables, labels):
    """Fails if labels influence any feature value."""
    empty = pd.DataFrame(
        {"txn_id": np.array([], dtype="int64"), "anomaly_type": pd.Series([], dtype="object")}
    )
    for window in WINDOWS:
        real = build_split(tables, labels, window).features
        none = build_split(tables, empty, window).features
        pd.testing.assert_frame_equal(real, none)


def test_editing_rows_after_the_cut_changes_nothing_before(tables, labels):
    """Fails if later amounts, later invoices or later payments leak into earlier features."""
    cut = pd.Timestamp(WINDOWS[0].end)
    tx = tables.transactions.copy()
    tx.loc[tx["invoice_date"] > cut, "amount"] *= 7
    tx.loc[tx["paid_on"] > cut, "paid_on"] += pd.Timedelta(days=5)
    edited = dataclasses.replace(tables, transactions=tx)
    before = build_split(tables, labels, WINDOWS[0]).features
    after = build_split(edited, labels, WINDOWS[0]).features
    pd.testing.assert_frame_equal(before, after)
