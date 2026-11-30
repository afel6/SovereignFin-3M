"""Tests for rdl_engine/data.py and rdl_engine/dataset.py on the tiny fixture data."""

import dataclasses
import re
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from rdl_engine.data import (
    T1_TYPES,
    WINDOWS,
    DataFilesError,
    event_time,
    load_data_snapshot,
    load_labels,
    load_tables,
    snapshot,
    type_matrix,
)
from rdl_engine.dataset import build_split, build_splits, check_splits
from rdl_engine.tests.fixture_data import DATA_SNAPSHOT, LATE_DAYS, TERMS_DAYS

MISSING = (
    "Synthetic data files are missing; run `uv run python -m data_pipeline.synth --out-dir data`."
)
BAD_FORMAT = "The synthetic data files are not in the expected format."
VAL_CUT = date(2023, 9, 30)
TEST_CUT = date(2023, 12, 31)
LATE_INVOICE = date(2023, 2, 14)  # the fixture's "late" row
MONTH_PATTERN = re.compile(r"^\d{4}-\d{2}$")
TIME_COLUMNS = ("invoice_date", "due_date", "paid_on")


def _rewrite(path, edit):
    lines = path.read_text(encoding="utf-8").split("\n")
    path.write_text("\n".join(edit(lines)), encoding="utf-8", newline="\n")


def _expected_ids(tables, window):
    tx = tables.transactions
    event = tx["paid_on"].fillna(tx["invoice_date"])
    mask = event <= pd.Timestamp(window.end)
    if window.start is not None:
        mask &= event >= pd.Timestamp(window.start)
    return set(tx.loc[mask, "txn_id"])


def _target_ids(split):
    return split.snapshot.transactions["txn_id"].to_numpy()[split.target_pos]


def _one_line_without_path(message, tmp_path):
    return "\n" not in message and str(tmp_path) not in message


# ---------------------------------------------------------------- load_tables


def test_load_tables_dtypes(tables):
    """Fails if dates stay strings, amount is not float64 or ids are not int64."""
    tx = tables.transactions
    for column in TIME_COLUMNS:
        assert pd.api.types.is_datetime64_any_dtype(tx[column])
    assert pd.api.types.is_datetime64_any_dtype(tables.vendors["onboarded_on"])
    assert tx["amount"].dtype == "float64"
    for column in ("txn_id", "company_id", "vendor_id"):
        assert tx[column].dtype == "int64"
    assert tables.companies["company_id"].dtype == "int64"
    assert tables.vendors["vendor_id"].dtype == "int64"


def test_load_tables_sorts_transactions_by_txn_id(fx):
    """Fails if rows come back in file order instead of txn_id order."""
    path = fx.data_dir / "transactions.csv"
    _rewrite(path, lambda lines: [lines[0], *reversed([x for x in lines[1:] if x])] + [""])
    ids = load_tables(fx.data_dir).transactions["txn_id"]
    assert ids.is_monotonic_increasing
    assert len(ids) == fx.n_transactions


def test_load_tables_unpaid_is_nat(tables, fx):
    """Fails if an empty paid_on is not NaT, or a paid row loses its date."""
    tx = tables.transactions
    assert set(tx.loc[tx["paid_on"].isna(), "txn_id"]) == set(fx.unpaid)


@pytest.mark.parametrize("name", ["companies.csv", "vendors.csv", "transactions.csv"])
def test_load_tables_missing_file(fx, tmp_path, name):
    """Fails if a missing file gives another message, a path or a raw OS error."""
    (fx.data_dir / name).unlink()
    with pytest.raises(DataFilesError) as caught:
        load_tables(fx.data_dir)
    assert str(caught.value) == MISSING
    assert _one_line_without_path(str(caught.value), tmp_path)


@pytest.mark.parametrize(
    ("name", "column"),
    [
        ("transactions.csv", "amount"),
        ("vendors.csv", "onboarded_on"),
        ("companies.csv", "size_tier"),
    ],
)
def test_load_tables_missing_column(fx, tmp_path, name, column):
    """Fails if a missing column raises KeyError or leaks a path."""
    _rewrite(
        fx.data_dir / name, lambda lines: [lines[0].replace(column, column + "_x"), *lines[1:]]
    )
    with pytest.raises(DataFilesError) as caught:
        load_tables(fx.data_dir)
    assert str(caught.value) == BAD_FORMAT
    assert _one_line_without_path(str(caught.value), tmp_path)


@pytest.mark.parametrize(("index", "bad"), [(4, "2023-13-45"), (7, "abc")])
def test_load_tables_unparsable_value(fx, index, bad):
    """Fails if an unparsable date or amount is accepted or raises a raw error."""

    def edit(lines):
        cells = lines[1].split(",")
        cells[index] = bad
        return [lines[0], ",".join(cells), *lines[2:]]

    _rewrite(fx.data_dir / "transactions.csv", edit)
    with pytest.raises(DataFilesError, match=re.escape(BAD_FORMAT)):
        load_tables(fx.data_dir)


# ------------------------------------------------- load_labels, data_snapshot


def test_load_labels_columns_and_rows(labels, fx):
    """Fails if columns, dtypes or the one-row-per-(txn, type) shape are wrong."""
    assert list(labels.columns) == ["txn_id", "anomaly_type"]
    assert labels["txn_id"].dtype == "int64"
    assert len(labels) == len(fx.ids)
    assert "late_payment" in set(labels["anomaly_type"])


def test_load_data_snapshot_reads_manifest(fx):
    """Fails if the manifest value is not returned as the integer data_snapshot."""
    assert load_data_snapshot(fx.data_dir) == DATA_SNAPSHOT


@pytest.mark.parametrize("text", ["not json", '{"seed": 0}', "[1]"])
def test_load_data_snapshot_bad_manifest(fx, tmp_path, text):
    """Fails if a broken manifest raises a raw JSON, Key or Type error."""
    (fx.data_dir / "manifest.json").write_text(text, encoding="utf-8")
    with pytest.raises(DataFilesError) as caught:
        load_data_snapshot(fx.data_dir)
    assert _one_line_without_path(str(caught.value), tmp_path)


def test_load_data_snapshot_missing_manifest(fx):
    """Fails if a missing manifest raises FileNotFoundError."""
    (fx.data_dir / "manifest.json").unlink()
    with pytest.raises(DataFilesError):
        load_data_snapshot(fx.data_dir)


@pytest.mark.parametrize("name", ["companies.csv", "manifest.json"])
def test_data_file_that_is_a_folder_is_named(fx, name):
    """Fails if a folder in place of a data file gives another message or a path."""
    path = fx.data_dir / name
    path.unlink()
    path.mkdir()
    load = load_data_snapshot if name == "manifest.json" else load_tables
    with pytest.raises(DataFilesError) as caught:
        load(fx.data_dir)
    assert str(caught.value) == f"{name} is a folder, not a data file."


def test_data_dir_that_is_a_file_is_one_friendly_line(fx, tmp_path):
    """Fails if a data folder path that is a file shows several lines or an absolute path."""
    not_a_folder = tmp_path / "plain.txt"
    not_a_folder.write_text("x", encoding="utf-8")
    for load in (load_tables, load_labels, load_data_snapshot):
        with pytest.raises(DataFilesError) as caught:
            load(not_a_folder)
        assert _one_line_without_path(str(caught.value), tmp_path)


def test_check_splits_names_a_window_without_positives(fx, tables):
    """Fails if a window with no labelled anomaly passes, or the message misses its name."""
    test_ids = {str(v) for k, v in fx.ids.items() if k.endswith("/test")}
    _rewrite(
        fx.data_dir / "labels" / "transaction_labels.csv",
        lambda lines: [ln for ln in lines if ln.split(",")[0] not in test_ids],
    )
    splits = build_splits(tables, load_labels(fx.data_dir))
    with pytest.raises(DataFilesError, match="The test window holds no labelled anomaly"):
        check_splits(splits)


def test_check_splits_names_a_window_without_negatives(tables, labels):
    """Fails if a window of only anomalies passes."""
    splits = build_splits(tables, labels)
    only_positive = dataclasses.replace(splits["val"], y=np.ones_like(splits["val"].y))
    with pytest.raises(DataFilesError, match="The val window holds only labelled anomalies"):
        check_splits({**splits, "val": only_positive})


def test_check_splits_accepts_the_fixture(tables, labels):
    """Fails if the fixture's windows, which hold both classes, are rejected."""
    check_splits(build_splits(tables, labels))


# ----------------------------------------------------------------- event_time


def test_event_time_paid_else_invoice():
    """Fails if an unpaid invoice does not fall back to invoice_date."""
    tx = pd.DataFrame(
        {
            "invoice_date": pd.to_datetime(["2023-01-01", "2023-02-01"]),
            "paid_on": pd.to_datetime([None, "2023-03-05"]),
        },
        index=[10, 20],
    )
    result = event_time(tx)
    assert list(result) == [pd.Timestamp("2023-01-01"), pd.Timestamp("2023-03-05")]
    assert list(result.index) == [10, 20]
    assert tx["paid_on"].isna().sum() == 1


# ------------------------------------------------------------------- snapshot


def test_snapshot_excludes_invoices_after_cut(tables):
    """Fails if an invoice dated after the cut stays in the snapshot."""
    tx = tables.transactions
    expected = set(tx.loc[tx["invoice_date"] <= pd.Timestamp(VAL_CUT), "txn_id"])
    snap = snapshot(tables, VAL_CUT)
    assert set(snap.transactions["txn_id"]) == expected
    assert len(expected) < len(tx)


def test_snapshot_hides_later_payment_but_keeps_row(tables):
    """Fails if a payment after the cut stays visible, or its row is dropped."""
    cut = pd.Timestamp(date(2023, 6, 30))
    tx = tables.transactions
    hidden = tx.loc[(tx["invoice_date"] <= cut) & (tx["paid_on"] > cut), "txn_id"]
    assert len(hidden) > 0
    snap_tx = snapshot(tables, date(2023, 6, 30)).transactions.set_index("txn_id")
    assert snap_tx.loc[hidden, "paid_on"].isna().all()
    assert not (snap_tx["paid_on"] > cut).any()
    visible = tx[tx["paid_on"] <= cut].set_index("txn_id")["paid_on"]
    pd.testing.assert_series_equal(snap_tx.loc[visible.index, "paid_on"], visible)


def test_snapshot_cut_day_is_inclusive(tables):
    """Fails if invoice or payment exactly on the cut day is treated as after the cut."""
    cut = pd.Timestamp(VAL_CUT)
    tx = tables.transactions.copy()
    tx.loc[0, ["invoice_date", "paid_on"]] = [cut, cut]
    tx.loc[1, ["invoice_date", "paid_on"]] = [cut - timedelta(days=1), cut + timedelta(days=1)]
    tx.loc[2, ["invoice_date", "paid_on"]] = [cut + timedelta(days=1), cut + timedelta(days=1)]
    snap_tx = snapshot(dataclasses.replace(tables, transactions=tx), VAL_CUT).transactions
    by_id = snap_tx.set_index("txn_id")
    first, second, third = tx.loc[0, "txn_id"], tx.loc[1, "txn_id"], tx.loc[2, "txn_id"]
    assert by_id.loc[first, "paid_on"] == cut
    assert pd.isna(by_id.loc[second, "paid_on"])
    assert third not in by_id.index


def test_snapshot_drops_vendors_onboarded_after_cut(tables):
    """Fails if a vendor onboarded after the cut stays, or an earlier one is dropped."""
    val_vendors = set(snapshot(tables, VAL_CUT).vendors["vendor_id"])
    test_vendors = set(snapshot(tables, TEST_CUT).vendors["vendor_id"])
    assert val_vendors == {1, 2, 3, 4, 5, 6}
    assert test_vendors == {1, 2, 3, 4, 5, 6, 7}


def test_snapshot_keeps_companies(tables):
    """Fails if companies are filtered or changed."""
    pd.testing.assert_frame_equal(snapshot(tables, VAL_CUT).companies, tables.companies)


def test_snapshot_returns_new_frames_and_keeps_input(tables):
    """Fails if the input frames are mutated or the snapshot shares them."""
    before = [f.copy(deep=True) for f in dataclasses.astuple(tables)]
    snap = snapshot(tables, VAL_CUT)
    for original, frame in zip(before, dataclasses.astuple(tables), strict=True):
        pd.testing.assert_frame_equal(original, frame)
    assert snap.companies is not tables.companies
    snap.companies.iloc[0, 1] = "ZZZ"
    assert tables.companies.iloc[0, 1] != "ZZZ"


# ---------------------------------------------------------------- type_matrix


def test_type_matrix_order_columns_dtype(labels, fx):
    """Fails if rows follow label order, columns are reordered, dtype is not int8 or a
    late_payment column appears."""
    ids = np.array([fx.ids["weekend/val"], fx.ids["spike/train"], fx.ids["late"]], dtype="int64")
    matrix = type_matrix(labels, ids)
    assert list(matrix.index) == list(ids)
    assert list(matrix.columns) == list(T1_TYPES)
    assert all(dtype == np.int8 for dtype in matrix.dtypes)
    assert matrix.loc[fx.ids["weekend/val"]].to_dict() == {
        t: int(t == "weekend_payment") for t in T1_TYPES
    }
    assert matrix.loc[fx.ids["spike/train"], "amount_spike"] == 1
    assert matrix.loc[fx.ids["late"]].sum() == 0


def test_type_matrix_multiple_types_and_unknown_ids():
    """Fails if a transaction with two labels shows one, or an unlabelled id breaks."""
    frame = pd.DataFrame(
        {"txn_id": [5, 5], "anomaly_type": ["amount_spike", "weekend_payment"]}
    ).astype({"txn_id": "int64"})
    matrix = type_matrix(frame, np.array([5, 999], dtype="int64"))
    assert matrix.loc[5].sum() == 2
    assert matrix.loc[999].sum() == 0


# ------------------------------------------------------------ build_split


def test_build_split_targets_use_full_event_time(tables, labels):
    """Fails if targets are chosen from the masked snapshot instead of the full data."""
    for window in WINDOWS:
        ids = set(_target_ids(build_split(tables, labels, window)))
        assert ids == _expected_ids(tables, window)
        assert ids


def test_payment_after_cut_is_a_later_target_and_hidden_in_snapshot(tables, labels):
    """Fails if an invoice from June paid in July is a train target or visible in train."""
    cut = pd.Timestamp(date(2023, 6, 30))
    tx = tables.transactions
    crossing = tx.loc[(tx["invoice_date"] <= cut) & (tx["paid_on"] > cut), "txn_id"]
    train = build_split(tables, labels, WINDOWS[0])
    val = build_split(tables, labels, WINDOWS[1])
    snap_tx = train.snapshot.transactions.set_index("txn_id")
    for txn_id in crossing:
        assert txn_id not in _target_ids(train)
        assert txn_id in _target_ids(val)
        assert pd.isna(snap_tx.loc[txn_id, "paid_on"])


def test_build_split_shapes_and_union_label(tables, labels):
    """Fails if y is not the int8 union of the T1 types or arrays differ in length."""
    for window in WINDOWS:
        split = build_split(tables, labels, window)
        assert (split.name, split.cut) == (window.name, window.end)
        assert split.target_pos.dtype == "int64"
        assert split.y.dtype == np.int8
        assert list(split.types.columns) == list(T1_TYPES)
        assert list(split.types.index) == list(_target_ids(split))
        assert np.array_equal(split.y, split.types.to_numpy().max(axis=1))
        assert len(split.months) == len(split.y) == len(split.target_pos)
        assert split.y.sum() == 7


def test_late_payment_is_not_a_positive(tables, labels, fx):
    """Fails if the late_payment label makes a row positive."""
    split = build_split(tables, labels, WINDOWS[0])
    pos = list(_target_ids(split)).index(fx.ids["late"])
    assert split.y[pos] == 0
    assert split.types.iloc[pos].sum() == 0


def test_months_are_event_month_strings(tables, labels, fx):
    """Fails if months use the invoice date or another format."""
    train = build_split(tables, labels, WINDOWS[0])
    assert all(MONTH_PATTERN.match(m) for m in train.months)
    pos = list(_target_ids(train)).index(fx.ids["late"])
    paid = LATE_INVOICE + timedelta(days=TERMS_DAYS + LATE_DAYS)
    assert train.months[pos] == paid.strftime("%Y-%m")


def test_crafted_rows_are_positive_targets_of_their_window(tables, labels, fx):
    """Fails if a crafted row is in the wrong window, in two, or has the wrong type."""
    kind_type = {
        "spike": "amount_spike",
        "weekend": "weekend_payment",
        "new_vendor": "new_vendor_large",
        "duplicate": "duplicate_invoice",
        "split0": "split_payment",
        "split1": "split_payment",
        "split2": "split_payment",
    }
    splits = build_splits(tables, labels)
    for key, txn_id in fx.ids.items():
        if key == "late":
            continue
        kind, window = key.split("/")
        for name, split in splits.items():
            ids = list(_target_ids(split))
            assert (txn_id in ids) == (name == window)
            if name == window:
                pos = ids.index(txn_id)
                assert split.y[pos] == 1
                assert split.types[kind_type[kind]].iloc[pos] == 1


def test_unpaid_rows_are_test_targets(tables, labels, fx):
    """Fails if unpaid invoices are dropped or placed in an earlier window."""
    splits = build_splits(tables, labels)
    test_ids = list(_target_ids(splits["test"]))
    snap_tx = splits["test"].snapshot.transactions.set_index("txn_id")
    for txn_id in fx.unpaid:
        assert txn_id in test_ids
        assert pd.isna(snap_tx.loc[txn_id, "paid_on"])
        assert splits["test"].months[test_ids.index(txn_id)] == "2023-12"
        assert txn_id not in _target_ids(splits["train"])
        assert txn_id not in _target_ids(splits["val"])


def test_build_splits_keys_and_cuts(tables, labels):
    """Fails if a split key or cut date is wrong."""
    splits = build_splits(tables, labels)
    assert list(splits) == ["train", "val", "test"]
    assert [s.cut for s in splits.values()] == [w.end for w in WINDOWS]
