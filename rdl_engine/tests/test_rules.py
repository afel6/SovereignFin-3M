"""Tests for rdl_engine/rules.py on hand-built feature rows."""

import math

import numpy as np
import pandas as pd
import pytest

from rdl_engine.rules import RULES, reasons, rule_hits, rule_score

QUIET = {
    "log_amount": math.log1p(100.0),
    "pair_prev_count": 5.0,
    "pair_median_ratio": 1.0,
    "days_since_same_amount": 3650.0,
    "near_threshold_within_3d": 0.0,
    "vendor_age_days": 1000.0,
    "company_p99_ratio": 0.5,
    "paid_is_weekend": 0.0,
}


def _frame(*overrides, index=None):
    rows = [QUIET | o for o in overrides]
    return pd.DataFrame(rows, index=index)


def _hit(rule, **override):
    return bool(rule_hits(_frame(override))[rule].iloc[0])


def test_rules_names():
    """Fails if a rule is renamed or reordered."""
    assert RULES == ("amount_spike", "duplicate_invoice", "weekend_payment", "new_vendor_large")


def test_hits_shape_dtype_and_index():
    """Fails if the hits are not one bool column per rule on the input index."""
    hits = rule_hits(_frame({}, {"paid_is_weekend": 1.0}, index=[10, 20]))
    assert list(hits.columns) == list(RULES)
    assert list(hits.index) == [10, 20]
    assert all(str(dtype) == "bool" for dtype in hits.dtypes)
    assert list(hits["weekend_payment"]) == [False, True]


@pytest.mark.parametrize(
    ("ratio", "prev", "expected"),
    [(10.0, 1.0, False), (10.01, 1.0, True), (15.0, 0.0, False), (15.0, 1.0, True),
     (9.9, 3.0, False)],
)  # fmt: skip
def test_amount_spike(ratio, prev, expected):
    """Fails if the ratio test is >= instead of >, or a spike needs no earlier invoice."""
    assert _hit("amount_spike", pair_median_ratio=ratio, pair_prev_count=prev) is expected


@pytest.mark.parametrize(
    ("days", "expected"),
    [(0.0, False), (1.0, True), (10.0, True), (30.0, True), (31.0, False), (3650.0, False)],
)
def test_duplicate_invoice(days, expected):
    """Fails if the 1..30 day window is shifted, open or closed on the wrong side."""
    assert _hit("duplicate_invoice", days_since_same_amount=days) is expected


@pytest.mark.parametrize(("flag", "expected"), [(1.0, True), (0.0, False)])
def test_weekend_payment(flag, expected):
    """Fails if the weekend flag is read inverted."""
    assert _hit("weekend_payment", paid_is_weekend=flag) is expected


@pytest.mark.parametrize(
    ("age", "ratio", "expected"),
    [(0.0, 1.0, True), (30.0, 1.0, True), (31.0, 1.0, False), (-1.0, 2.0, False),
     (10.0, 0.99, False), (10.0, 5.0, True)],
)  # fmt: skip
def test_new_vendor_large(age, ratio, expected):
    """Fails if age bounds are wrong, a negative age counts, or the p99 test is > not >=."""
    hit = _hit("new_vendor_large", vendor_age_days=age, company_p99_ratio=ratio)
    assert hit is expected


def test_rule_score_values():
    """Fails if the score is not the share of the four rules that hit."""
    frame = _frame(
        {},
        {"paid_is_weekend": 1.0},
        {"paid_is_weekend": 1.0, "days_since_same_amount": 5.0},
        {"paid_is_weekend": 1.0, "days_since_same_amount": 5.0, "pair_median_ratio": 20.0,
         "vendor_age_days": 3.0, "company_p99_ratio": 1.5},
    )  # fmt: skip
    score = rule_score(frame)
    assert score.dtype == np.float64
    assert list(score) == [0.0, 0.25, 0.5, 1.0]


def test_reasons_empty_when_nothing_applies():
    """Fails if a quiet row gets a reason."""
    assert reasons(_frame({}, {})) == [[], []]


@pytest.mark.parametrize(
    ("override", "text"),
    [
        ({"pair_median_ratio": 15.0},
         "Amount is 15.0x the median of recent invoices from this vendor"),
        ({"pair_median_ratio": 12.34},
         "Amount is 12.3x the median of recent invoices from this vendor"),
        ({"days_since_same_amount": 10.0},
         "Same amount as an invoice from this vendor 10 days earlier"),
        ({"paid_is_weekend": 1.0}, "Paid on a weekend"),
        ({"vendor_age_days": 19.0, "company_p99_ratio": 1.0},
         "New vendor (onboarded 19 days before the invoice) with an amount at or above "
         "the company's 99th percentile"),
        ({"near_threshold_within_3d": 2.0, "log_amount": math.log1p(9500.0)},
         "2 other invoices from this vendor within 3 days just under the 10,000 approval "
         "threshold"),
    ],
)  # fmt: skip
def test_reason_text(override, text):
    """Fails if a reason string differs from the specified wording or prints decimals."""
    assert reasons(_frame(override)) == [[text]]


@pytest.mark.parametrize(
    ("near", "amount"),
    [(1.0, 9500.0), (0.0, 9500.0), (2.0, 8000.0), (2.0, 10500.0)],
)
def test_near_threshold_reason_needs_two_neighbours_and_a_near_amount(near, amount):
    """Fails if one neighbour, or an amount outside 9,000..10,000, produces the reason."""
    frame = _frame({"near_threshold_within_3d": near, "log_amount": math.log1p(amount)})
    assert reasons(frame) == [[]]


def test_near_threshold_does_not_count_as_a_rule_hit():
    """Fails if the threshold pattern changes the rule score."""
    frame = _frame({"near_threshold_within_3d": 3.0, "log_amount": math.log1p(9700.0)})
    assert list(rule_score(frame)) == [0.0]
    assert len(reasons(frame)[0]) == 1


def test_reasons_order_and_alignment():
    """Fails if reasons are reordered, or rows are not kept as separate lists in input order."""
    loud = {
        "pair_median_ratio": 15.0, "days_since_same_amount": 10.0, "paid_is_weekend": 1.0,
        "vendor_age_days": 19.0, "company_p99_ratio": 2.0, "near_threshold_within_3d": 2.0,
        "log_amount": math.log1p(9500.0),
    }  # fmt: skip
    result = reasons(_frame({}, loud, {"paid_is_weekend": 1.0}))
    assert result[0] == []
    assert [r.split(" ")[0] for r in result[1]] == ["Amount", "Same", "Paid", "New", "2"]
    assert result[2] == ["Paid on a weekend"]
