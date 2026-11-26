"""Tests for evaluation/rdl/fair_rules.py: the five fair rules and the two rules baselines."""

import dataclasses
import math
import warnings

import numpy as np
import pandas as pd
import pytest
from sklearn.metrics import average_precision_score

from evaluation.rdl import fair_rules
from rdl_engine import rules
from rdl_engine.data import T1_TYPES, load_labels, load_tables
from rdl_engine.dataset import build_splits
from rdl_engine.tests.fixture_data import write_fixture
from rdl_engine.tests.test_rules import _frame
from rdl_engine.train import TrainConfig

QUIET_DAYS = 3650.0
LOUD = {
    "pair_median_ratio": 15.0,
    "days_since_same_amount": 10.0,
    "paid_is_weekend": 1.0,
    "vendor_age_days": 19.0,
    "company_p99_ratio": 2.0,
    "near_threshold_within_3d": 2.0,
    "log_amount": math.log1p(9500.0),
}
CONFIG = TrainConfig()


@pytest.fixture(scope="module")
def splits(tmp_path_factory):
    data_dir = tmp_path_factory.mktemp("fair_rules_data")
    write_fixture(data_dir)
    return build_splits(load_tables(data_dir), load_labels(data_dir))


def _hit(rule, max_days=30, **override):
    return bool(fair_rules.fair_hits(_frame(override), max_days)[rule].iloc[0])


def _duplicate_split(train, days, is_duplicate, target_pos=None):
    """A train split whose duplicate feature and label come straight from the lists."""
    pos = np.arange(len(is_duplicate)) if target_pos is None else np.asarray(target_pos)
    types = pd.DataFrame({kind: np.zeros(len(pos), dtype=np.int8) for kind in T1_TYPES})
    types["duplicate_invoice"] = np.asarray(is_duplicate, dtype=np.int8)
    return dataclasses.replace(
        train,
        features=pd.DataFrame({"days_since_same_amount": np.asarray(days, dtype=float)}),
        target_pos=pos,
        types=types,
        y=types.to_numpy().any(axis=1).astype(np.int8),
    )


def test_fair_rule_names():
    """Fails if a rule is renamed, dropped or reordered."""
    assert fair_rules.FAIR_RULES == (
        "amount_spike",
        "duplicate_invoice",
        "split_payment",
        "weekend_payment",
        "new_vendor_large",
    )


def test_fair_hits_columns_index_dtype_and_input_untouched():
    """Fails if columns are out of order, the index is reset, or the input frame changes."""
    frame = _frame({}, LOUD, index=[10, 20])
    before = frame.copy(deep=True)
    hits = fair_rules.fair_hits(frame, 30)
    assert list(hits.columns) == list(fair_rules.FAIR_RULES)
    assert list(hits.index) == [10, 20]
    assert all(str(dtype) == "bool" for dtype in hits.dtypes)
    assert hits.iloc[1].all()
    assert not hits.iloc[0].any()
    pd.testing.assert_frame_equal(frame, before)


def test_shared_rules_equal_rule_hits():
    """Fails if spike, weekend or new-vendor logic is re-implemented with other bounds."""
    cases = [
        {},
        LOUD,
        {"pair_median_ratio": 10.0, "pair_prev_count": 1.0},
        {"pair_median_ratio": 10.01, "pair_prev_count": 0.0},
        {"pair_median_ratio": 10.01, "pair_prev_count": 1.0},
        {"paid_is_weekend": 1.0},
        {"vendor_age_days": 30.0, "company_p99_ratio": 1.0},
        {"vendor_age_days": 31.0, "company_p99_ratio": 1.0},
        {"vendor_age_days": -1.0, "company_p99_ratio": 2.0},
        {"vendor_age_days": 5.0, "company_p99_ratio": 0.99},
    ]
    frame = _frame(*cases)
    ours = fair_rules.fair_hits(frame, 30)
    theirs = rules.rule_hits(frame)
    for rule in ("amount_spike", "weekend_payment", "new_vendor_large"):
        assert list(ours[rule]) == list(theirs[rule])
    assert ours["amount_spike"].sum() == 2
    assert ours["new_vendor_large"].sum() == 2


@pytest.mark.parametrize(
    ("days", "max_days", "expected"),
    [(0.0, 10, False), (1.0, 10, True), (10.0, 10, True), (11.0, 10, False),
     (30.0, 30, True), (QUIET_DAYS, 30, False), (5.0, 3, False)],
)  # fmt: skip
def test_duplicate_hit_is_between_one_and_max_days(days, max_days, expected):
    """Fails if the window ignores max_days, or is open on the wrong side."""
    assert _hit("duplicate_invoice", max_days, days_since_same_amount=days) is expected


@pytest.mark.parametrize(
    ("amount", "near", "expected"),
    [(9000.0, 2.0, True), (9500.0, 3.0, True), (9999.0, 2.0, True),
     (10000.0, 2.0, False), (8999.0, 2.0, False), (9500.0, 1.0, False),
     (9500.0, 0.0, False)],
)  # fmt: skip
def test_split_hit_needs_amount_in_band_and_two_neighbours(amount, near, expected):
    """Fails if the band is closed at 10,000, starts above 9,000, or one neighbour suffices."""
    override = {"log_amount": math.log1p(amount), "near_threshold_within_3d": near}
    assert _hit("split_payment", **override) is expected


def test_duplicate_window_picks_the_shortest_best_f1_on_target_rows_only(splits):
    """Fails if it scans all rows, uses the target rows unaligned, or breaks ties to longer."""
    days = [20.0, 10.0, 5.0, QUIET_DAYS, 15.0]  # the last row is no target
    split = _duplicate_split(splits["train"], days, [1, 1, 0, 0], target_pos=[2, 1, 0, 3])
    window = fair_rules.choose_duplicate_window(split)
    assert window.max_days == 10
    assert (window.precision, window.recall, window.f1) == (1.0, 1.0, 1.0)
    assert window.wide_precision == pytest.approx(2 / 3)
    assert window.wide_recall == 1.0


def test_duplicate_window_follows_f1_not_precision_or_recall(splits):
    """Fails if the choice maximises precision alone (5 days) or takes the first window."""
    split = _duplicate_split(splits["train"], [5.0, 10.0, 25.0, QUIET_DAYS], [1, 0, 1, 0])
    window = fair_rules.choose_duplicate_window(split)
    assert window.max_days == 25
    assert window.precision == pytest.approx(2 / 3)
    assert window.recall == 1.0
    assert window.f1 == pytest.approx(0.8)


def test_duplicate_window_without_hits_has_no_warning_and_takes_the_shortest(splits):
    """Fails on a division warning or error, or if the empty case does not keep 1 day."""
    for is_duplicate in ([1, 0, 0], [0, 0, 0]):
        split = _duplicate_split(splits["train"], [QUIET_DAYS] * 3, is_duplicate)
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            window = fair_rules.choose_duplicate_window(split)
        assert window == fair_rules.DuplicateWindow(1, 0.0, 0.0, 0.0, 0.0, 0.0)


def test_duplicate_window_on_the_fixture_train_split(splits):
    """Fails if the crafted duplicate (10 days after its original) is not found exactly."""
    window = fair_rules.choose_duplicate_window(splits["train"])
    assert window.max_days == 10
    assert (window.precision, window.recall) == (1.0, 1.0)
    assert (window.wide_precision, window.wide_recall) == (1.0, 1.0)


def test_rule_count_scores_every_snapshot_row_as_share_of_fired_rules(splits):
    """Fails if it scores only targets, divides by 4, or val_ap is not the AUPRC on val targets."""
    train, val, test = splits["train"], splits["val"], splits["test"]
    model = fair_rules.fit_rule_count(train, val, CONFIG)
    scores = model.predict(test)
    assert len(scores) == len(test.features)
    expected_scores = fair_rules.fair_hits(test.features, 10).sum(axis=1) / 5
    np.testing.assert_array_equal(scores, expected_scores.to_numpy())
    assert scores.max() > 0
    expected_ap = average_precision_score(val.y, model.predict(val)[val.target_pos])
    assert model.val_ap == pytest.approx(expected_ap)


def test_rule_count_is_one_fifth_for_a_single_fired_rule(splits):
    """Fails if the share is taken over a number of rules other than five."""
    train, val = splits["train"], splits["val"]
    frame = _frame({"paid_is_weekend": 1.0}, {}, {"paid_is_weekend": 1.0, "pair_median_ratio": 20.0,
                                                  "pair_prev_count": 2.0})  # fmt: skip
    got = fair_rules.fit_rule_count(train, val, CONFIG).predict(
        dataclasses.replace(val, features=frame)
    )
    assert list(got) == [0.2, 0.0, 0.4]


def test_rule_weights_score_every_row_and_rank_a_positive_weight_flag_higher(splits):
    """Fails if it scores only targets, uses the negative class, or ignores the flags."""
    train, val, test = splits["train"], splits["val"], splits["test"]
    model = fair_rules.fit_rule_weights(train, val, CONFIG)
    scores = model.predict(test)
    assert len(scores) == len(test.features)
    assert ((scores > 0) & (scores < 1)).all()
    flags = fair_rules.fair_hits(test.features, 10)
    quiet = scores[~flags.any(axis=1).to_numpy()]
    for rule in ("weekend_payment", "amount_spike", "new_vendor_large"):
        assert scores[flags[rule].to_numpy()].min() > quiet.max(), rule
    expected_ap = average_precision_score(val.y, model.predict(val)[val.target_pos])
    assert model.val_ap == pytest.approx(expected_ap)


def test_rule_weights_more_fired_rules_score_higher(splits):
    """Fails if an extra firing rule does not raise the score."""
    train, val = splits["train"], splits["val"]
    model = fair_rules.fit_rule_weights(train, val, CONFIG)
    frame = _frame({}, {"paid_is_weekend": 1.0}, {"paid_is_weekend": 1.0, "pair_prev_count": 3.0,
                                                  "pair_median_ratio": 20.0})  # fmt: skip
    got = model.predict(dataclasses.replace(val, features=frame))
    assert got[0] < got[1] < got[2]


def test_rule_weights_depend_on_train_labels_only(splits):
    """Fails if val or test labels leak into the fit, or train labels are ignored."""
    train, val, test = splits["train"], splits["val"], splits["test"]
    base = fair_rules.fit_rule_weights(train, val, CONFIG).predict(test)
    other_val = dataclasses.replace(val, y=1 - val.y)
    other_test = dataclasses.replace(test, y=1 - test.y)
    same = fair_rules.fit_rule_weights(train, other_val, CONFIG).predict(other_test)
    np.testing.assert_array_equal(base, same)
    flipped = dataclasses.replace(train, y=1 - train.y)
    changed = fair_rules.fit_rule_weights(flipped, val, CONFIG).predict(test)
    assert not np.array_equal(base, changed)
