"""Tests for rdl_engine/graph.py, gnn.py and gbdt.py on the tiny fixture data."""

import dataclasses

import numpy as np
import pandas as pd
import pytest
import torch
from sklearn.ensemble import HistGradientBoostingClassifier

from rdl_engine.data import (
    COUNTRIES,
    PAYMENT_METHODS,
    SIZE_TIERS,
    VENDOR_CATEGORIES,
)
from rdl_engine.dataset import build_splits
from rdl_engine.features import CATEGORICAL_COLUMNS, FEATURE_COLUMNS
from rdl_engine.gbdt import fit_gbdt, predict_gbdt
from rdl_engine.gnn import GnnConfig, HeteroSage, fit_gnn, predict_gnn
from rdl_engine.graph import (
    COMPANY,
    EDGE_TYPES,
    TXN,
    VENDOR,
    build_graph,
    company_features,
    encode_transactions,
    fit_standardizer,
    vendor_features,
)

NUMERIC = [c for c in FEATURE_COLUMNS if c not in CATEGORICAL_COLUMNS]
ONE_HOT_WIDTH = len(PAYMENT_METHODS) + len(VENDOR_CATEGORIES) + len(SIZE_TIERS)
VENDOR_WIDTH = len(VENDOR_CATEGORIES) + len(COUNTRIES) + 1
CONFIG = GnnConfig(hidden=8, epochs=3, eval_every=1)
FORBIDDEN_KEY_PARTS = ("label", "txn", "id")


@pytest.fixture
def world(tables, labels):
    splits = build_splits(tables, labels)
    std = fit_standardizer(splits["train"].features)
    graphs = {
        name: build_graph(s.snapshot, encode_transactions(s.features, std))
        for name, s in splits.items()
    }
    return splits, std, graphs


def _flat(tensor):
    return tensor.numpy()


# ------------------------------------------------------------- feature widths


def test_company_features_one_hot_rows(tables):
    """Fails if size tiers or sorted sectors are one-hot encoded in another layout."""
    x = company_features(tables.companies)
    assert x.dtype == np.float32
    assert x.shape == (3, len(SIZE_TIERS) + 3)
    expected = {1: [0, 1, 0, 0, 1, 0], 2: [0, 0, 1, 0, 0, 1], 3: [1, 0, 0, 1, 0, 0]}
    for pos, company_id in enumerate(tables.companies["company_id"]):
        assert list(x[pos]) == expected[company_id]


def test_vendor_features_layout_and_fixed_width(tables):
    """Fails if width depends on the rows, one-hot order differs or terms are not /90."""
    x = vendor_features(tables.vendors)
    assert x.dtype == np.float32
    assert x.shape == (len(tables.vendors), VENDOR_WIDTH)
    assert vendor_features(tables.vendors.iloc[:1]).shape == (1, VENDOR_WIDTH)
    first = x[0]  # software, US, 30 days
    assert first[VENDOR_CATEGORIES.index("software")] == 1
    assert first[len(VENDOR_CATEGORIES) + COUNTRIES.index("US")] == 1
    assert first[-1] == pytest.approx(30 / 90)
    assert first.sum() == pytest.approx(2 + 30 / 90)
    third = x[2]  # logistics, DE
    assert third[VENDOR_CATEGORIES.index("logistics")] == 1
    assert third[len(VENDOR_CATEGORIES) + COUNTRIES.index("DE")] == 1


# --------------------------------------------------------------- standardizer


def test_standardizer_statistics(world):
    """Fails if the mean or std covers categorical columns, or a zero std is kept."""
    splits, std, _ = world
    numeric = splits["train"].features[NUMERIC]
    assert std.mean.shape == std.std.shape == (len(NUMERIC),)
    assert std.mean == pytest.approx(numeric.mean().to_numpy(), rel=1e-6)
    constant = NUMERIC.index("payment_terms_days")
    assert std.std[constant] == 1.0
    assert (std.std > 0).all()


def test_fit_standardizer_keeps_input():
    """Fails if fitting changes the feature frame."""
    frame = pd.DataFrame({c: np.arange(5.0) for c in FEATURE_COLUMNS})
    frame[list(CATEGORICAL_COLUMNS)] = 1
    before = frame.copy()
    fit_standardizer(frame)
    pd.testing.assert_frame_equal(frame, before)


def test_encode_width_and_standardised_values(world):
    """Fails if width is not numeric + one-hot, or numeric columns are not (x - mean) / std."""
    splits, std, _ = world
    features = splits["train"].features
    encoded = encode_transactions(features, std)
    assert encoded.dtype == np.float32
    assert encoded.shape == (len(features), len(NUMERIC) + ONE_HOT_WIDTH)
    numeric = encoded[:, : len(NUMERIC)]
    assert numeric == pytest.approx((features[NUMERIC].to_numpy() - std.mean) / std.std, abs=1e-4)
    varying = (features[NUMERIC].std() > 0).to_numpy()
    assert numeric.mean(axis=0) == pytest.approx(0.0, abs=1e-4)
    assert numeric[:, varying].std(axis=0) == pytest.approx(1.0, abs=0.02)


def test_encode_one_hot_blocks_and_unknown(world):
    """Fails if blocks are in another order, a code hits the wrong slot, or -1 sets a bit."""
    splits, std, _ = world
    features = splits["train"].features.iloc[:3].copy()
    features["payment_method"] = [2, 0, -1]
    features["vendor_category"] = [7, -1, 3]
    features["size_tier"] = [0, 2, -1]
    encoded = encode_transactions(features, std)[:, len(NUMERIC) :]
    pay, cat = len(PAYMENT_METHODS), len(VENDOR_CATEGORIES)
    blocks = [encoded[:, :pay], encoded[:, pay : pay + cat], encoded[:, pay + cat :]]
    assert [list(b[0]).index(1) for b in blocks] == [2, 7, 0]
    assert [b[1].sum() for b in blocks] == [1, 0, 1]
    assert [b[2].sum() for b in blocks] == [0, 1, 0]
    assert list(blocks[2][1]).index(1) == 2


# ---------------------------------------------------------------------- graph


def _edges(graph, edge_type):
    return _flat(graph[edge_type].edge_index)


def test_graph_node_counts_and_dtypes(world):
    """Fails if a node type has the wrong count or a feature matrix is not float32."""
    splits, _, graphs = world
    snap = splits["test"].snapshot
    graph = graphs["test"]
    counts = {TXN: snap.transactions, COMPANY: snap.companies, VENDOR: snap.vendors}
    for node_type, frame in counts.items():
        assert graph[node_type].x.shape[0] == len(frame)
        assert graph[node_type].x.dtype == torch.float32
    assert graph[COMPANY].x.shape[1] == len(SIZE_TIERS) + 3
    assert graph[VENDOR].x.shape[1] == VENDOR_WIDTH
    assert len(snap.vendors) == 7


def test_graph_transaction_features_follow_row_order(world):
    """Fails if transaction x is reordered or recomputed instead of taken from txn_x."""
    splits, std, graphs = world
    expected = encode_transactions(splits["test"].features, std)
    assert np.array_equal(_flat(graphs["test"][TXN].x), expected)


def test_graph_has_every_edge_type_with_one_edge_per_transaction(world):
    """Fails if an edge type is missing, has the wrong shape, dtype or misses a transaction."""
    splits, _, graphs = world
    n = len(splits["test"].snapshot.transactions)
    assert set(graphs["test"].edge_types) == set(EDGE_TYPES)
    for edge_type in EDGE_TYPES:
        edge_index = graphs["test"][edge_type].edge_index
        assert tuple(edge_index.shape) == (2, n)
        assert edge_index.dtype == torch.int64
        txn_side = 0 if edge_type[0] == TXN else 1
        assert np.array_equal(np.sort(_flat(edge_index)[txn_side]), np.arange(n))


@pytest.mark.parametrize(("forward", "reverse"), [(0, 1), (2, 3)])
def test_reverse_edges_are_exact_flips(world, forward, reverse):
    """Fails if a reverse edge set differs from the forward one flipped, in content or order."""
    graph = world[2]["test"]
    assert torch.equal(
        graph[EDGE_TYPES[reverse]].edge_index, graph[EDGE_TYPES[forward]].edge_index.flip(0)
    )


def _assert_endpoints(graph, snap):
    tx = snap.transactions
    company_edges = _edges(graph, EDGE_TYPES[0])
    vendor_edges = _edges(graph, EDGE_TYPES[2])
    company_ids = snap.companies["company_id"].to_numpy()
    vendor_ids = snap.vendors["vendor_id"].to_numpy()
    assert np.array_equal(
        company_ids[company_edges[1]], tx["company_id"].to_numpy()[company_edges[0]]
    )
    assert np.array_equal(vendor_ids[vendor_edges[1]], tx["vendor_id"].to_numpy()[vendor_edges[0]])


def test_edges_point_at_the_right_company_and_vendor(world):
    """Fails if an edge ends at a node of another company or vendor."""
    splits, _, graphs = world
    _assert_endpoints(graphs["test"], splits["test"].snapshot)


def test_edges_use_row_positions_not_ids(world):
    """Fails if node index is the id minus one instead of the row position."""
    splits, std, _ = world
    split = splits["test"]
    snap = dataclasses.replace(
        split.snapshot,
        companies=split.snapshot.companies.iloc[::-1].reset_index(drop=True),
        vendors=split.snapshot.vendors.iloc[::-1].reset_index(drop=True),
    )
    graph = build_graph(snap, encode_transactions(split.features, std))
    _assert_endpoints(graph, snap)


def test_graph_holds_no_ids_or_labels(world):
    """Fails if a transaction id, label or target is stored on any node or edge store."""
    graph = world[2]["train"]
    keys = {k for store in graph.stores for k in store.keys()}
    assert keys >= {"x", "edge_index"}
    for key in keys:
        assert key != "y"
        assert not any(part in key for part in FORBIDDEN_KEY_PARTS)


# ------------------------------------------------------------------------ gnn


def _fit(world, seed):
    splits, _, graphs = world
    train, val = splits["train"], splits["val"]
    return fit_gnn(
        graphs["train"], train.target_pos, train.y,
        graphs["val"], val.target_pos, val.y, CONFIG, seed,
    )  # fmt: skip


def test_gnn_predictions_in_range(world):
    """Fails if scores are not one probability per transaction node, float64 in [0, 1]."""
    model = _fit(world, 0)
    scores = predict_gnn(model, world[2]["test"])
    assert isinstance(model, HeteroSage)
    assert scores.dtype == np.float64
    assert scores.shape == (len(world[0]["test"].snapshot.transactions),)
    assert np.isfinite(scores).all()
    assert scores.min() >= 0.0 and scores.max() <= 1.0


def test_gnn_same_seed_same_predictions(world):
    """Fails if training depends on anything but the seed."""
    first = predict_gnn(_fit(world, 3), world[2]["test"])
    second = predict_gnn(_fit(world, 3), world[2]["test"])
    assert np.array_equal(first, second)


def test_gnn_different_seed_different_predictions(world):
    """Fails if the seed is ignored."""
    first = predict_gnn(_fit(world, 1), world[2]["test"])
    second = predict_gnn(_fit(world, 2), world[2]["test"])
    assert not np.array_equal(first, second)


# ------------------------------------------------------------------------ gbdt


def _gbdt(world, seed=0):
    train = world[0]["train"]
    return fit_gbdt(train.features.iloc[train.target_pos], train.y, seed)


def test_gbdt_predictions_shape_and_range(world):
    """Fails if the model is not a HistGradientBoostingClassifier or scores leave [0, 1]."""
    val = world[0]["val"]
    model = _gbdt(world)
    scores = predict_gbdt(model, val.features)
    assert isinstance(model, HistGradientBoostingClassifier)
    assert scores.dtype == np.float64
    assert scores.shape == (len(val.features),)
    assert scores.min() >= 0.0 and scores.max() <= 1.0


def test_gbdt_same_seed_is_reproducible_and_keeps_input(world):
    """Fails if two fits with one seed differ, or fitting changes the feature frame."""
    train = world[0]["train"]
    features = train.features.iloc[train.target_pos]
    before = features.copy()
    a = predict_gbdt(fit_gbdt(features, train.y, 5), world[0]["val"].features)
    b = predict_gbdt(fit_gbdt(features, train.y, 5), world[0]["val"].features)
    assert np.array_equal(a, b)
    pd.testing.assert_frame_equal(features, before)


# ------------------------------------------------- columns, categorical, edge types


def _frame(n=200):
    rng = np.random.default_rng(0)
    frame = pd.DataFrame({"u": rng.random(n), "v": rng.random(n), "w": rng.random(n)})
    return frame, (frame["u"] > 0.7).astype(int).to_numpy()


def test_gbdt_fits_exactly_the_given_columns_without_categoricals():
    """Fails if FEATURE_COLUMNS are still required, or a categorical is set."""
    frame, y = _frame()
    model = fit_gbdt(frame, y, 0, columns=["u", "v"], categorical=())
    assert list(model.feature_names_in_) == ["u", "v"]
    assert model.is_categorical_ is None or not model.is_categorical_.any()
    scores = predict_gbdt(model, frame, columns=["u", "v"])
    assert scores.shape == (len(frame),)
    changed = frame.assign(w=frame["w"] + 5.0)
    assert np.array_equal(scores, predict_gbdt(model, changed, columns=["u", "v"]))


def test_gbdt_defaults_use_the_feature_and_categorical_columns(world):
    """Fails if the defaults differ from FEATURE_COLUMNS and CATEGORICAL_COLUMNS."""
    model = _gbdt(world)
    assert list(model.feature_names_in_) == list(FEATURE_COLUMNS)
    flagged = [c for c, f in zip(FEATURE_COLUMNS, model.is_categorical_, strict=True) if f]
    assert flagged == list(CATEGORICAL_COLUMNS)


def test_hetero_sage_builds_one_conv_per_given_edge_type():
    """Fails if the edge types are fixed to EDGE_TYPES or the default is not EDGE_TYPES."""
    extra = (TXN, "follows", TXN)
    default = HeteroSage({TXN: 2}, 4, 0.0)
    assert len(default.convs[0].convs) == len(EDGE_TYPES)
    custom = HeteroSage({TXN: 2}, 4, 0.0, edge_types=(*EDGE_TYPES, extra))
    assert len(custom.convs[0].convs) == len(EDGE_TYPES) + 1


def test_built_graph_has_the_edge_types_in_order(world):
    """Fails if build_graph adds, drops or reorders edge types."""
    assert tuple(world[2]["train"].edge_types) == EDGE_TYPES


def test_fit_gnn_trains_and_predicts_on_a_graph_with_an_extra_edge_type(world):
    """Fails if the model is built from EDGE_TYPES, so the extra edges are unused or crash."""
    splits, _, graphs = world
    extra = (TXN, "follows", TXN)

    def add_edges(graph):
        n = graph[TXN].x.shape[0]
        graph[extra].edge_index = torch.tensor(np.array([np.arange(n - 1), np.arange(1, n)]))
        return graph

    train, val = splits["train"], splits["val"]
    model = fit_gnn(
        add_edges(graphs["train"].clone()), train.target_pos, train.y,
        add_edges(graphs["val"].clone()), val.target_pos, val.y, CONFIG, 0,
    )  # fmt: skip
    assert len(model.convs[0].convs) == len(EDGE_TYPES) + 1
    scores = predict_gnn(model, add_edges(graphs["test"].clone()))
    assert scores.shape == (len(splits["test"].snapshot.transactions),)
    assert np.isfinite(scores).all()
