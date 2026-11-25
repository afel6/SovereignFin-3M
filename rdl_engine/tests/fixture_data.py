"""Tiny hand-built synthetic ERP data set for the anomaly-engine tests.

Three companies buy monthly from four vendors (2022-01..2023-12, paid one day before due).
Each window (train, val, test) gets one crafted row per detection type:
amount spike, duplicate invoice, split payment (3 rows), weekend payment, new vendor large.
One extra row is paid 20 days late (late_payment label only).
"""

import csv
import json
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import numpy as np

DATA_SNAPSHOT = 1_700_000_000
TERMS_DAYS = 30
LAST_DAY = date(2023, 12, 31)
SATURDAY = 5

COMPANIES = [
    (1, "AAA", "Alpha Corp", "Industrials", "M"),
    (2, "BBB", "Beta Inc", "Information Technology", "L"),
    (3, "CCC", "Gamma plc", "Health Care", "S"),
]
OLD = "2020-01-01"
VENDORS = [
    (1, "Vendor One", "US", "software", OLD, TERMS_DAYS),
    (2, "Vendor Two", "GB", "hardware", OLD, TERMS_DAYS),
    (3, "Vendor Three", "DE", "logistics", OLD, TERMS_DAYS),
    (4, "Vendor Four", "FR", "facilities", OLD, TERMS_DAYS),
    (5, "New Vendor Train", "IN", "marketing", "2023-03-01", TERMS_DAYS),
    (6, "New Vendor Val", "US", "travel", "2023-07-10", TERMS_DAYS),
    (7, "New Vendor Test", "US", "raw_materials", "2023-10-10", TERMS_DAYS),
    (8, "Future Vendor", "US", "software", "2024-02-01", TERMS_DAYS),
]
# Invoice dates of the crafted rows per window; all are paid inside that window.
CRAFT_DATES = {
    "train": date(2023, 3, 20),
    "val": date(2023, 7, 20),
    "test": date(2023, 10, 20),
}
NEW_VENDOR = {"train": 5, "val": 6, "test": 7}
SPIKE_MULTIPLE = 15
NEW_VENDOR_AMOUNT = 50_000.0
SPLIT_AMOUNTS = (9_500.0, 9_700.0, 9_900.0)
DUPLICATE_GAP_DAYS = 10
LATE_DAYS = 20


@dataclass
class Fixture:
    """Where the files are and which txn_id each crafted row got."""

    data_dir: Path
    ids: dict[str, int] = field(default_factory=dict)  # e.g. "spike/train" -> txn_id
    unpaid: list[int] = field(default_factory=list)
    n_transactions: int = 0


def positive_ids(fixture: Fixture) -> set[int]:
    """Every crafted T1 row; the late-payment row is never a positive."""
    return {txn for tag, txn in fixture.ids.items() if tag != "late"}


def oracle(ids, positives: set[int], flip: bool) -> np.ndarray:
    """Score 1 for a positive id and 0 otherwise; flip inverts it (the worst ranking)."""
    hit = np.isin(np.asarray(ids), list(positives)).astype(float)
    return 1.0 - hit if flip else hit


def _base_amount(company: int, vendor: int) -> float:
    return 1000.0 * company + 100.0 * vendor


def _business_day(day: date) -> date:
    while day.weekday() >= SATURDAY:
        day -= timedelta(days=1)
    return day


def _row(company, vendor, invoice, amount, *, paid=None, method="ach", tag=None):
    due = invoice + timedelta(days=TERMS_DAYS)
    paid = _business_day(due - timedelta(days=1)) if paid is None else paid
    return {
        "company_id": company,
        "vendor_id": vendor,
        "invoice_date": invoice,
        "due_date": due,
        "paid_on": paid if paid <= LAST_DAY else None,
        "amount": round(amount, 2),
        "payment_method": method,
        "tag": tag,
    }


def _normal_rows() -> list[dict]:
    rows = []
    for year in (2022, 2023):
        for month in range(1, 13):
            for company in (1, 2, 3):
                for vendor in (1, 2, 3, 4):
                    wiggle = 1 + 0.01 * (month % 3 - 1)
                    invoice = date(year, month, 5 + company + vendor)
                    rows.append(
                        _row(company, vendor, invoice, _base_amount(company, vendor) * wiggle)
                    )
    return rows


def _crafted_rows(window: str, day: date) -> list[dict]:
    saturday = day + timedelta(days=(SATURDAY - day.weekday()) % 7 + 7)
    rows = [
        _row(1, 1, day, _base_amount(1, 1) * SPIKE_MULTIPLE, tag=f"spike/{window}"),
        _row(1, 2, day, 777.0, paid=saturday, tag=f"weekend/{window}"),
        _row(2, NEW_VENDOR[window], day, NEW_VENDOR_AMOUNT, tag=f"new_vendor/{window}"),
    ]
    original_day = date(day.year, day.month, 5 + 2 + 2)
    duplicate_amount = round(_base_amount(2, 2) * (1 + 0.01 * (day.month % 3 - 1)), 2)
    rows.append(
        _row(
            2,
            2,
            original_day + timedelta(days=DUPLICATE_GAP_DAYS),
            duplicate_amount,
            tag=f"duplicate/{window}",
        )
    )
    for offset, amount in enumerate(SPLIT_AMOUNTS):
        rows.append(_row(3, 3, day + timedelta(days=offset), amount, tag=f"split{offset}/{window}"))
    return rows


LABEL_OF_TAG = {
    "spike": "amount_spike",
    "weekend": "weekend_payment",
    "new_vendor": "new_vendor_large",
    "duplicate": "duplicate_invoice",
    "split0": "split_payment",
    "split1": "split_payment",
    "split2": "split_payment",
    "late": "late_payment",
}


def _write_csv(path: Path, header: list[str], rows: list[list]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def write_fixture(data_dir: Path) -> Fixture:
    """Write companies, vendors, transactions, labels and manifest into data_dir."""
    rows = _normal_rows()
    for window, day in CRAFT_DATES.items():
        rows.extend(_crafted_rows(window, day))
    late_invoice = date(2023, 2, 14)
    late_paid = late_invoice + timedelta(days=TERMS_DAYS + LATE_DAYS)
    rows.append(_row(3, 4, late_invoice, _base_amount(3, 4), paid=late_paid, tag="late"))
    rows.sort(key=lambda r: r["invoice_date"])  # stable: txn_id follows invoice_date
    fixture = Fixture(data_dir=data_dir, n_transactions=len(rows))
    tx_rows, labels = [], []
    for txn_id, row in enumerate(rows, start=1):
        tx_rows.append(
            [
                txn_id,
                row["company_id"],
                row["vendor_id"],
                f"INV-{txn_id:06d}",
                row["invoice_date"].isoformat(),
                row["due_date"].isoformat(),
                "" if row["paid_on"] is None else row["paid_on"].isoformat(),
                f"{row['amount']:.2f}",
                row["payment_method"],
            ]
        )
        if row["paid_on"] is None:
            fixture.unpaid.append(txn_id)
        if row["tag"]:
            fixture.ids[row["tag"]] = txn_id
            labels.append([txn_id, LABEL_OF_TAG[row["tag"].split("/")[0]]])
    _write_csv(
        data_dir / "companies.csv",
        ["company_id", "ticker", "company_name", "sector", "size_tier"],
        [list(c) for c in COMPANIES],
    )
    _write_csv(
        data_dir / "vendors.csv",
        ["vendor_id", "vendor_name", "country", "category", "onboarded_on", "payment_terms_days"],
        [list(v) for v in VENDORS],
    )
    _write_csv(
        data_dir / "transactions.csv",
        [
            "txn_id",
            "company_id",
            "vendor_id",
            "invoice_number",
            "invoice_date",
            "due_date",
            "paid_on",
            "amount",
            "payment_method",
        ],
        tx_rows,
    )
    _write_csv(
        data_dir / "labels" / "transaction_labels.csv", ["txn_id", "anomaly_type"], sorted(labels)
    )
    manifest = {"seed": 0, "data_snapshot": DATA_SNAPSHOT, "files": {}}
    (data_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return fixture
