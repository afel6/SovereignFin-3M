"""Tests for the raw-field inputs and extra graph structure in evaluation/rdl/raw_graph.py."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from evaluation.rdl import raw_graph as rg
from rdl_engine import graph
from rdl_engine.data import (
    COMPANY_COLUMNS,
    PAYMENT_METHODS,
    TRANSACTION_COLUMNS,
    VENDOR_COLUMNS,
    Tables,
    load_tables,
    snapshot,
)
from rdl_engine.tests.fixture_data import write_fixture

CUT = date(2023, 12, 31)
DAY = pd.Timedelta(days=1)
NUMERIC_WIDTH = 5
WEEKDAYS = 7
INPUT_WIDTH = NUMERIC_WIDTH + len(PAYMENT_METHODS) + 2 * WEEKDAYS
VENDOR_TERMS_DAYS = 45


def _ts(text):
    return pd.Timestamp(text)


def _tx(txn_id, company, vendor, invoice, amount=100.0, paid=None, terms=30, method="ach"):
    invoice = _ts(invoice)
    return {
        "txn_id": txn_id,
        "company_id": company,
        "vendor_id": vendor,
        "invoice_number": f"INV-{txn_id}",
        "invoice_date": invoice,
        "due_date": invoice + terms * DAY,
        "paid_on": _ts(paid) if paid else pd.NaT,
        "amount": amount,
        "payment_method": method,
    }


def _tables(txs, vendor_ids=(1, 2, 3), company_ids=(1, 2)):
    companies = pd.DataFrame(
        [(c, f"T{c}", f"Co{c}", "Industrials", "M") for c in company_ids],
        columns=list(COMPANY_COLUMNS),
    )
    vendors = pd.DataFrame(
        [(v, f"V{v}", "US", "software", _ts("2020-01-01"), VENDOR_TERMS_DAYS) for v in vendor_ids],
        columns=list(VENDOR_COLUMNS),
    )
    transactions = pd.DataFrame(txs, columns=list(TRANSACTION_COLUMNS))
    return Tables(companies, vendors, transactions)


def _edge_set(edges):
    return set(zip(edges[0].tolist(), edges[1].tolist(), strict=True))


def _txn_edges(frame, edges):
    """Edges as (source txn_id, target txn_id) pairs."""
    ids = frame["txn_id"].to_numpy()
    return {(int(ids[a]), int(ids[b])) for a, b in zip(*edges, strict=True)}


@pytest.fixture
def fixture_tables(tmp_path):
    write_fixture(tmp_path)
    return load_tables(tmp_path)


# ------------------------------------------------------------------ inputs


def test_paid_row_inputs_follow_the_row_own_fields():
    """Fails on a wrong unit, a wrong weekday encoding or a wrong column order."""
    snap = _tables([_tx(7, 1, 1, "2023-03-06", 100.0, paid="2023-03-10", method="wire")])
    age = (CUT - date(2023, 3, 6)).days / 365.0
    expected = np.zeros(INPUT_WIDTH)
    expected[:NUMERIC_WIDTH] = [np.log1p(100.0), age, 30, 4, 0]
    expected[NUMERIC_WIDTH + PAYMENT_METHODS.index("wire")] = 1
    invoice_start = NUMERIC_WIDTH + len(PAYMENT_METHODS)
    expected[invoice_start + 0] = 1  # invoice on a Monday
    expected[invoice_start + WEEKDAYS + 4] = 1  # paid on a Friday
    got = rg.transaction_inputs(snap, CUT)
    assert got.shape == (1, INPUT_WIDTH)
    np.testing.assert_allclose(got[0], expected, rtol=1e-5)


def test_unpaid_row_has_zero_paid_days_flag_and_no_paid_weekday():
    """Fails if an unpaid row gets NaN, a paid weekday or a missing unpaid flag."""
    snap = _tables([_tx(7, 1, 1, "2023-03-06")])
    got = rg.transaction_inputs(snap, CUT)[0]
    assert not np.isnan(got).any()
    assert got[3] == 0.0 and got[4] == 1.0
    assert got[-WEEKDAYS:].sum() == 0.0


def test_inputs_ignore_other_rows_ids_and_invoice_numbers():
    """Fails on a pair aggregate, a txn_id input or an invoice_number input."""
    own = _tx(7, 1, 1, "2023-03-06", 100.0, paid="2023-03-10")
    alone = rg.transaction_inputs(_tables([own]), CUT)[0]
    others = [
        _tx(1, 1, 1, "2023-03-01", 100.0, paid="2023-03-03"),
        _tx(2, 1, 1, "2023-03-02", 9e6, paid="2023-12-01", terms=90, method="card"),
    ]
    crowded = rg.transaction_inputs(_tables([*others, own]), CUT)[2]
    np.testing.assert_array_equal(alone, crowded)
    renamed = {**own, "txn_id": 99_999, "invoice_number": "OTHER-1"}
    np.testing.assert_array_equal(alone, rg.transaction_inputs(_tables([renamed]), CUT)[0])


# -------------------------------------------------------- vendor / company


def test_vendor_inputs_append_onboarding_age_in_years():
    """Fails if the age is missing, in days, or placed before the vendor features."""
    snap = _tables([_tx(1, 1, 1, "2023-03-06")])
    age = (CUT - date(2020, 1, 1)).days / 365.0
    got = rg.vendor_inputs(snap, CUT)
    base = graph.vendor_features(snap.vendors)
    assert got.shape == (3, base.shape[1] + 1)
    np.testing.assert_array_equal(got[:, :-1], base)
    np.testing.assert_allclose(got[:, -1], age, rtol=1e-5)


def test_company_inputs_equal_star_graph_company_features():
    snap = _tables([_tx(1, 1, 1, "2023-03-06")])
    np.testing.assert_array_equal(rg.company_inputs(snap), graph.company_features(snap.companies))


# ------------------------------------------------------------------ scaler


def _scale_tables():
    return _tables(
        [
            _tx(1, 1, 1, "2023-01-02", 100.0, paid="2023-01-05"),
            _tx(2, 1, 1, "2023-02-02", 1000.0, paid="2023-02-20", method="card"),
            _tx(3, 1, 1, "2023-03-02", 10.0, method="wire"),
        ]
    )


def test_scaled_numeric_columns_have_zero_mean_unit_deviation():
    """Fails if the scaler is not fitted on the snapshot it is given."""
    snap = _scale_tables()
    scaled = rg.scaled_transactions(snap, CUT, rg.fit_raw_scaler(snap, CUT))
    varying = [0, 1, 3, 4]
    np.testing.assert_allclose(scaled[:, varying].mean(axis=0), 0, atol=1e-5)
    np.testing.assert_allclose(scaled[:, varying].std(axis=0), 1, rtol=1e-4)


def test_constant_column_gets_deviation_one_and_stays_finite():
    """Fails if a zero deviation divides by zero instead of becoming 1."""
    snap = _scale_tables()
    scaler = rg.fit_raw_scaler(snap, CUT)
    assert scaler.std[2] == 1.0  # every row has terms of 30 days
    scaled = rg.scaled_transactions(snap, CUT, scaler)
    assert np.isfinite(scaled).all()
    np.testing.assert_allclose(scaled[:, 2], 0.0, atol=1e-6)


def test_scaler_uses_statistics_of_its_own_snapshot_and_keeps_one_hots():
    """Fails if the scaler refits on the scored snapshot or rescales the one-hot columns."""
    fit_snap = _scale_tables()
    other = _tables([_tx(9, 1, 1, "2023-05-01", 55.0, paid="2023-05-09", method="check")])
    scaler = rg.fit_raw_scaler(fit_snap, CUT)
    raw_fit = rg.transaction_inputs(fit_snap, CUT)[:, :NUMERIC_WIDTH].astype(np.float64)
    raw_other = rg.transaction_inputs(other, CUT)
    std = np.where(raw_fit.std(axis=0) == 0, 1.0, raw_fit.std(axis=0))
    expected = (raw_other[:, :NUMERIC_WIDTH] - raw_fit.mean(axis=0)) / std
    scaled = rg.scaled_transactions(other, CUT, scaler)
    np.testing.assert_allclose(scaled[:, :NUMERIC_WIDTH], expected, rtol=1e-4, atol=1e-5)
    np.testing.assert_array_equal(scaled[:, NUMERIC_WIDTH:], raw_other[:, NUMERIC_WIDTH:])


# ------------------------------------------------------------------ tabular


def test_tabular_inputs_join_own_vendor_and_company_by_id():
    """Fails if the join is by position or leaks another row's vendor or company."""
    snap = _tables(
        [
            _tx(30, 2, 3, "2023-03-06", paid="2023-03-10"),
            _tx(10, 1, 1, "2023-03-07"),
        ],
        vendor_ids=(3, 1),
        company_ids=(2, 1),
    )
    snap.vendors.loc[snap.vendors["vendor_id"] == 3, "payment_terms_days"] = 90
    snap.companies.loc[snap.companies["company_id"] == 1, "size_tier"] = "L"
    out = rg.tabular_inputs(snap, CUT)
    assert out.index.name == "txn_id"
    assert out.index.tolist() == [30, 10]
    assert list(out.columns[: len(rg.TRANSACTION_COLUMNS)]) == list(rg.TRANSACTION_COLUMNS)
    assert out.loc[30, "vendor_terms"] == pytest.approx(1.0)  # 90 days / 90
    assert out.loc[10, "vendor_terms"] == pytest.approx(VENDOR_TERMS_DAYS / 90)
    assert (out.loc[30, "size_tier_M"], out.loc[30, "size_tier_L"]) == (1.0, 0.0)
    assert (out.loc[10, "size_tier_M"], out.loc[10, "size_tier_L"]) == (0.0, 1.0)
    assert not out.isna().any().any()


def test_tabular_inputs_are_zero_where_vendor_or_company_is_not_in_the_snapshot():
    """Fails if an unknown vendor or company gives NaN or another row's values."""
    snap = _tables([_tx(1, 1, 1, "2023-03-06"), _tx(2, 99, 98, "2023-03-07")])
    out = rg.tabular_inputs(snap, CUT)
    start = len(rg.TRANSACTION_COLUMNS)
    assert (out.iloc[1, start:] == 0).all()
    assert out.iloc[0, start:].abs().sum() > 0
    assert not out.isna().any().any()


def test_tabular_inputs_on_fixture_have_expected_shape_and_no_nan(fixture_tables):
    cut = date(2023, 6, 30)
    snap = snapshot(fixture_tables, cut)
    out = rg.tabular_inputs(snap, cut)
    width = len(rg.TRANSACTION_COLUMNS) + len(rg.VENDOR_COLUMNS) + len(rg.company_columns(snap))
    assert out.shape == (len(snap.transactions), width)
    assert out.index.tolist() == snap.transactions["txn_id"].tolist()
    assert not out.isna().any().any()
    assert len(set(out.columns)) == width
    assert not {"txn_id", "invoice_number"} & set(out.columns)


# ------------------------------------------------------------ pair history


def _pair_frame():
    rows = [_tx(100 + i, 1, 1, f"2023-01-{i + 1:02d}") for i in range(8)]
    rows += [_tx(200, 1, 2, "2023-01-05"), _tx(201, 2, 1, "2023-01-05")]
    return pd.DataFrame(rows)


def test_each_row_links_from_at_most_five_previous_same_pair_rows():
    """Fails if it links more than 5 back, fewer than 5, across pairs or later to earlier."""
    frame = _pair_frame().sample(frac=1, random_state=3).reset_index(drop=True)
    got = _txn_edges(frame, rg.pair_history_edges(frame))
    expected = {(100 + j, 100 + k) for k in range(8) for j in range(max(0, k - 5), k)}
    assert got == expected
    assert len(got) == 1 + 2 + 3 + 4 + 5 + 5 + 5


def test_pair_edges_have_no_duplicates_or_self_loops():
    edges = rg.pair_history_edges(_pair_frame())
    assert edges.shape[0] == 2
    assert len(_edge_set(edges)) == edges.shape[1]
    assert (edges[0] != edges[1]).all()


def test_same_day_rows_order_by_txn_id():
    """Fails if same-day invoices are ordered by frame position or linked both ways."""
    rows = [_tx(5, 1, 1, "2023-02-01"), _tx(3, 1, 1, "2023-02-01"), _tx(4, 1, 1, "2023-02-01")]
    frame = pd.DataFrame(rows)
    assert _txn_edges(frame, rg.pair_history_edges(frame)) == {(3, 4), (3, 5), (4, 5)}


def test_invoice_date_decides_before_txn_id():
    """Fails if rows are ordered by txn_id alone."""
    frame = pd.DataFrame([_tx(10, 1, 1, "2023-01-01"), _tx(5, 1, 1, "2023-02-01")])
    assert _txn_edges(frame, rg.pair_history_edges(frame)) == {(10, 5)}


def test_pairs_with_one_row_have_no_edges():
    frame = pd.DataFrame([_tx(1, 1, 1, "2023-01-01"), _tx(2, 1, 2, "2023-01-02")])
    edges = rg.pair_history_edges(frame)
    assert edges.shape == (2, 0)
    assert edges.dtype == np.int64


# ----------------------------------------------------------- vendor links


def _link_snap(txs):
    return _tables(txs, vendor_ids=(10, 20, 30, 40, 50), company_ids=(1, 2, 3, 4))


def test_vendors_sharing_a_company_link_both_ways_once():
    """Fails on a self loop, a duplicate from a second shared company or a missing direction."""
    snap = _link_snap(
        [
            _tx(1, 1, 10, "2023-01-01"),
            _tx(2, 1, 10, "2023-01-02"),
            _tx(3, 1, 20, "2023-01-03"),
            _tx(4, 1, 30, "2023-01-04"),
            _tx(5, 2, 20, "2023-01-05"),
            _tx(6, 2, 30, "2023-01-06"),
            _tx(7, 3, 40, "2023-01-07"),
        ]
    )
    edges = rg.vendor_link_edges(snap)
    assert edges.shape == (2, 6)
    assert _edge_set(edges) == {(a, b) for a in (0, 1, 2) for b in (0, 1, 2) if a != b}


def test_vendors_without_a_common_company_do_not_link():
    """Fails if vendors are linked by country, category or merely both existing."""
    snap = _link_snap([_tx(1, 1, 10, "2023-01-01"), _tx(2, 2, 20, "2023-01-02")])
    assert rg.vendor_link_edges(snap).shape == (2, 0)


# ------------------------------------------------------------- build graph


def _build(snap, kind):
    return rg.build_raw_graph(snap, CUT, rg.fit_raw_scaler(snap, CUT), kind)


def _small_snap():
    return _tables(
        [
            _tx(1, 1, 1, "2023-03-01", paid="2023-03-05"),
            _tx(2, 1, 1, "2023-03-09"),
            _tx(3, 1, 2, "2023-03-10"),
            _tx(4, 2, 2, "2023-03-11"),
        ]
    )


def test_unknown_graph_kind_raises_value_error():
    with pytest.raises(ValueError):
        _build(_small_snap(), "bogus")


def test_star_graph_has_only_the_four_base_edge_types():
    data = _build(_small_snap(), rg.STAR)
    assert set(data.edge_types) == set(graph.EDGE_TYPES)


def test_pair_graph_adds_follows_earlier_to_later_and_reverse_precedes():
    """Fails if FOLLOWS points later to earlier or PRECEDES is not its exact flip."""
    data = _build(_small_snap(), rg.PAIR)
    assert set(data.edge_types) == {*graph.EDGE_TYPES, rg.FOLLOWS, rg.PRECEDES}
    forward = data[rg.FOLLOWS].edge_index.numpy()
    assert _edge_set(forward) == {(0, 1)}  # transaction 1 -> transaction 2, same pair
    np.testing.assert_array_equal(data[rg.PRECEDES].edge_index.numpy(), forward[::-1])


def test_vendor_links_graph_adds_shares_company_and_uses_vendor_inputs():
    snap = _small_snap()
    data = _build(snap, rg.VENDOR_LINKS)
    assert set(data.edge_types) == {*graph.EDGE_TYPES, rg.SHARES_COMPANY}
    assert _edge_set(data[rg.SHARES_COMPANY].edge_index.numpy()) == {(0, 1), (1, 0)}
    np.testing.assert_array_equal(data[graph.VENDOR].x.numpy(), rg.vendor_inputs(snap, CUT))


def test_graph_transaction_features_are_the_scaled_raw_inputs(fixture_tables):
    cut = date(2023, 6, 30)
    snap = snapshot(fixture_tables, cut)
    scaler = rg.fit_raw_scaler(snap, cut)
    data = rg.build_raw_graph(snap, cut, scaler, rg.PAIR)
    np.testing.assert_array_equal(
        data[graph.TXN].x.numpy(), rg.scaled_transactions(snap, cut, scaler)
    )
    assert data[graph.TXN].x.shape == (len(snap.transactions), INPUT_WIDTH)
