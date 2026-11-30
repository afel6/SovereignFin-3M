"""Tests for evaluation/rdl/ablation.py: the feature-rule table and the rule-blind features."""

import numpy as np
import pandas as pd
import pytest

from evaluation.rdl import ablation
from rdl_engine import gbdt
from rdl_engine.data import T1_TYPES, load_labels, load_tables
from rdl_engine.dataset import build_splits
from rdl_engine.features import FEATURE_COLUMNS
from rdl_engine.tests.fixture_data import write_fixture

DIRECT = (
    "pair_median_ratio",
    "days_since_same_amount",
    "same_amount_prev_count",
    "pair_within_3d",
    "near_threshold_within_3d",
    "vendor_age_days",
    "company_p99_ratio",
    "paid_is_weekend",
)
PARTIAL = (
    "log_amount",
    "pair_prev_count",
    "days_since_prev_pair",
    "vendor_prev_count",
    "days_late",
    "payment_terms_days",
)
NONE = ("invoice_weekday", "payment_method", "vendor_category", "size_tier")
SHIFT = 7.0


@pytest.fixture(scope="module")
def splits(tmp_path_factory):
    data_dir = tmp_path_factory.mktemp("ablation_data")
    write_fixture(data_dir)
    return build_splits(load_tables(data_dir), load_labels(data_dir))


def _relation_of(feature):
    return next(r.relation for r in ablation.FEATURE_RELATIONS if r.feature == feature)


def _shifted(features):
    """The features with every directly mirroring column changed."""
    changed = features.copy()
    for column in DIRECT:
        changed[column] = changed[column] + SHIFT
    return changed


def test_one_relation_per_feature_in_feature_order():
    """Fails if a feature has no entry, has two, or the table is reordered."""
    assert [r.feature for r in ablation.FEATURE_RELATIONS] == list(FEATURE_COLUMNS)


def test_relation_values_and_types_are_consistent():
    """Fails on an unknown relation, an unknown type name, or none paired with types."""
    for r in ablation.FEATURE_RELATIONS:
        assert r.relation in {"direct", "partial", "none"}
        assert set(r.types) <= set(T1_TYPES)
        assert (r.relation == "none") == (len(r.types) == 0)


@pytest.mark.parametrize(
    ("relation", "features"), [("direct", DIRECT), ("partial", PARTIAL), ("none", NONE)]
)
def test_features_have_the_specified_relation(relation, features):
    """Fails if a feature is moved to another relation class."""
    got = {r.feature for r in ablation.FEATURE_RELATIONS if r.relation == relation}
    assert got == set(features)


def test_every_type_has_a_direct_feature():
    """Fails if an injection rule is restated by no direct feature."""
    for kind in T1_TYPES:
        direct = [
            r for r in ablation.FEATURE_RELATIONS if r.relation == "direct" and kind in r.types
        ]
        assert direct, kind


def test_blind_features_zeroes_dropped_and_keeps_the_rest(splits):
    """Fails if a kept column changes, a dropped one is not 0.0, or the input is changed."""
    original = splits["test"].features
    before = original.copy(deep=True)
    blind = ablation.blind_features(original)
    assert blind is not original
    pd.testing.assert_frame_equal(original, before)
    assert blind.index.equals(original.index)
    assert list(blind.columns) == list(original.columns)
    assert blind.dtypes.equals(original.dtypes)
    for column in DIRECT:
        assert (blind[column] == 0.0).all()
    for column in PARTIAL + NONE:
        assert blind[column].equals(original[column])


def test_model_fitted_on_blinded_features_ignores_a_dropped_column(splits):
    """Fails if blinding leaves any trace of a dropped column that a tree could split on."""
    train, test = splits["train"], splits["test"]
    assert not _shifted(train.features)[list(DIRECT)].equals(train.features[list(DIRECT)])

    def predictions(fit_features, predict_features):
        rows = ablation.blind_features(fit_features).iloc[train.target_pos]
        model = gbdt.fit_gbdt(rows, train.y, seed=0)
        return gbdt.predict_gbdt(model, ablation.blind_features(predict_features))

    base = predictions(train.features, test.features)
    changed = predictions(_shifted(train.features), _shifted(test.features))
    np.testing.assert_array_equal(base, changed)
