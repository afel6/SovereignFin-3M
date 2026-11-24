"""Tests for evaluation/rdl/leak_check.py: invoice format and id must not reveal the labels."""

import numpy as np
import pandas as pd
import pytest

from evaluation.rdl.leak_check import leak_ratios
from rdl_engine.data import T1_TYPES

ROWS = 4000
PER_TYPE = 200
LATE_ROWS = 300
DAYS = 360
MAX_LEAK_RATIO = 1.5
SEED = 7


def build_frame(plant_leak: bool):
    """Random invoices; each T1 type labels PER_TYPE rows, late_payment labels LATE_ROWS more.

    With plant_leak the positives of every T1 type get larger ids than all other rows.
    """
    rng = np.random.default_rng(SEED)
    by_type = {t: rng.choice(ROWS, PER_TYPE, replace=False) for t in T1_TYPES}
    positions = np.unique(np.concatenate(list(by_type.values())))
    ids = np.arange(1, ROWS + 1)
    if plant_leak:
        ids[positions] = ROWS + 1 + np.arange(len(positions))
    transactions = pd.DataFrame(
        {
            "txn_id": ids,
            "invoice_number": [f"INV-{i:06d}" for i in range(ROWS)],
            "invoice_date": pd.Timestamp("2023-01-01")
            + pd.to_timedelta(rng.integers(0, DAYS, ROWS), unit="D"),
        }
    )
    rows = [(int(ids[p]), t) for t, picked in by_type.items() for p in picked]
    others = np.setdiff1d(np.arange(ROWS), positions)
    rows += [(int(ids[p]), "late_payment") for p in others[:LATE_ROWS]]
    labels = pd.DataFrame(rows, columns=["txn_id", "anomaly_type"])
    return transactions, labels, by_type, len(positions)


def test_keys_are_t1_types_and_union_only():
    """Fails if late_payment gets an entry, or a T1 type or the union is missing."""
    transactions, labels, _, _ = build_frame(plant_leak=False)
    ratios = leak_ratios(transactions, labels)
    assert set(ratios) == {*T1_TYPES, "union"}
    assert "late_payment" not in ratios


def test_base_rate_is_the_label_share():
    """Fails if the base rate is not the share of labelled rows, or the union counts late rows."""
    transactions, labels, by_type, union_size = build_frame(plant_leak=False)
    ratios = leak_ratios(transactions, labels)
    for kind in T1_TYPES:
        auprc, base = ratios[kind]
        assert base == pytest.approx(len(by_type[kind]) / ROWS)
        assert 0.0 <= auprc <= 1.0
    assert ratios["union"][1] == pytest.approx(union_size / ROWS)


def test_planted_id_leak_exceeds_the_threshold():
    """Fails if the check does not use txn_id, so a leak through the id goes unseen."""
    transactions, labels, _, _ = build_frame(plant_leak=True)
    ratios = leak_ratios(transactions, labels)
    for kind, (auprc, base) in ratios.items():
        assert auprc > MAX_LEAK_RATIO * base, kind


def test_inputs_are_not_modified():
    """Fails if the frames passed in are changed."""
    transactions, labels, _, _ = build_frame(plant_leak=False)
    before = (transactions.copy(), labels.copy())
    leak_ratios(transactions, labels)
    pd.testing.assert_frame_equal(transactions, before[0])
    pd.testing.assert_frame_equal(labels, before[1])


def test_one_invoice_month_is_not_checked():
    """Fails if a frame with no fold to form still reports a ratio."""
    transactions, labels, _, _ = build_frame(plant_leak=False)
    one_month = transactions.assign(invoice_date=pd.Timestamp("2023-01-15"))
    ratios = leak_ratios(one_month, labels)
    assert set(ratios) == {*T1_TYPES, "union"}
    assert all(entry is None for entry in ratios.values())


def test_type_without_labelled_rows_is_not_checked():
    """Fails if a type with no labelled transaction gets a ratio instead of None."""
    transactions, labels, _, _ = build_frame(plant_leak=False)
    ratios = leak_ratios(transactions, labels[labels["anomaly_type"] != "amount_spike"])
    assert ratios["amount_spike"] is None
    assert ratios["union"] is not None


def test_type_labelled_in_one_month_only_is_not_checked():
    """Fails if a fold that trains on one class crashes or still reports a ratio."""
    transactions, labels, _, _ = build_frame(plant_leak=False)
    january = transactions["invoice_date"].dt.month == 1
    january_ids = set(transactions.loc[january, "txn_id"])
    spikes = labels["anomaly_type"] == "amount_spike"
    kept = labels[~spikes | labels["txn_id"].isin(january_ids)]
    assert kept["anomaly_type"].eq("amount_spike").any()
    ratios = leak_ratios(transactions, kept)
    assert ratios["amount_spike"] is None
    assert ratios["union"] is not None
