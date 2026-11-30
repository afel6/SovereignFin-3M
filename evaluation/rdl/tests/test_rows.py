"""Tests for the column layout and reserved names of evaluation/rdl/rows.py."""

import numpy as np
import pytest

from evaluation.rdl.rows import build_test_rows

IDS = [10, 11, 12]
LABELS = [0, 1, 0]
SEEDS = [3, 7]


def _scores(offset):
    return np.array([0.1, 0.25, 0.5]) + offset


def _build(extra=None):
    return build_test_rows(
        IDS,
        LABELS,
        [_scores(0)],
        [_scores(1), _scores(2)],
        [_scores(3), _scores(4)],
        SEEDS,
        extra,
    )


def test_without_extra_the_columns_are_the_original_ones_in_order():
    """Fails if extra=None adds a column or the b0, b1, b2 order changes."""
    rows = _build()
    assert list(rows.scores) == [
        "b0_rules",
        "b1_gbdt_seed3",
        "b1_gbdt_seed7",
        "b2_gnn_seed3",
        "b2_gnn_seed7",
    ]
    assert rows.transaction_ids == (10, 11, 12)
    assert rows.labels == (0, 1, 0)


def test_extra_columns_follow_b2_in_mapping_order_as_floats():
    """Fails if extras come before b2, are sorted by name, or are not floats."""
    extra = {"zz_blind": np.array([1, 2, 3]), "aa_raw": _scores(9)}
    rows = _build(extra)
    assert list(rows.scores)[-2:] == ["zz_blind", "aa_raw"]
    assert list(rows.scores)[:5] == list(_build().scores)
    assert rows.scores["zz_blind"] == (1.0, 2.0, 3.0)
    assert all(isinstance(v, float) for v in rows.scores["aa_raw"])


@pytest.mark.parametrize(
    "name",
    [
        "b0_rules",
        "b1_gbdt_seed3",
        "b0_rules_fair",
        "b1_gbdt_seed99",
        "b2_gnn_seed_raw",
        "b2_gnn_seed1",
    ],
)
def test_extra_name_that_is_taken_or_reserved_is_refused(name):
    """Fails if an extra equal to a column or starting with a headline prefix is accepted."""
    with pytest.raises(ValueError):
        _build({name: _scores(0)})


def test_extra_names_close_to_the_prefixes_are_accepted():
    """Fails if the reservation is a substring or looser match instead of a prefix."""
    rows = _build({"x_b0_rules": _scores(0), "b2_gnn": _scores(0), "b1_gbdt": _scores(0)})
    assert list(rows.scores)[-3:] == ["x_b0_rules", "b2_gnn", "b1_gbdt"]
