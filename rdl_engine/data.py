"""Loading of the synthetic ERP tables, labels and the point-in-time snapshot."""

import errno
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
T1_TYPES = (
    "amount_spike",
    "duplicate_invoice",
    "split_payment",
    "new_vendor_large",
    "weekend_payment",
)
PAYMENT_METHODS = ("ach", "wire", "check", "card")
VENDOR_CATEGORIES = (
    "software",
    "hardware",
    "professional_services",
    "logistics",
    "facilities",
    "marketing",
    "raw_materials",
    "travel",
)
SIZE_TIERS = ("S", "M", "L")
COUNTRIES = ("US", "GB", "DE", "FR", "IN")

DATE_FORMAT = "%Y-%m-%d"
MISSING_MESSAGE = (
    "Synthetic data files are missing; run `uv run python -m data_pipeline.synth --out-dir data`."
)
FORMAT_MESSAGE = "The synthetic data files are not in the expected format."
NOT_A_FOLDER_MESSAGE = "The data folder path is not a folder."

COMPANY_COLUMNS = ("company_id", "ticker", "company_name", "sector", "size_tier")
VENDOR_COLUMNS = (
    "vendor_id",
    "vendor_name",
    "country",
    "category",
    "onboarded_on",
    "payment_terms_days",
)
TRANSACTION_COLUMNS = (
    "txn_id",
    "company_id",
    "vendor_id",
    "invoice_number",
    "invoice_date",
    "due_date",
    "paid_on",
    "amount",
    "payment_method",
)


@dataclass(frozen=True)
class Window:
    name: str
    start: date | None
    end: date


WINDOWS = (
    Window("train", None, date(2023, 6, 30)),
    Window("val", date(2023, 7, 1), date(2023, 9, 30)),
    Window("test", date(2023, 10, 1), date(2023, 12, 31)),
)


@dataclass(frozen=True)
class Tables:
    companies: pd.DataFrame
    vendors: pd.DataFrame
    transactions: pd.DataFrame


class DataFilesError(Exception):
    """The data files are missing or malformed; the message is one friendly line."""


def _os_error(exc: OSError, path: Path) -> DataFilesError:
    """One friendly line for an operating-system error on a data file, never a full path."""
    code = exc.errno
    denied = code in (errno.EACCES, errno.EPERM)
    if code == errno.ENOENT:
        message = MISSING_MESSAGE
    elif code == errno.EISDIR or (denied and path.is_dir()):
        message = f"{path.name} is a folder, not a data file."
    elif denied:
        message = f"{path.name} cannot be read: permission denied."
    elif code == errno.ENOTDIR:
        message = NOT_A_FOLDER_MESSAGE
    else:
        message = f"{path.name} could not be read."
    return DataFilesError(message)


def _read_csv(
    path: Path,
    columns: tuple[str, ...],
    ints: tuple[str, ...] = (),
    floats: tuple[str, ...] = (),
    dates: tuple[str, ...] = (),
    nullable_dates: tuple[str, ...] = (),
) -> pd.DataFrame:
    try:
        raw = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8")
    except OSError as exc:
        raise _os_error(exc, path) from exc
    except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError) as exc:
        raise DataFilesError(FORMAT_MESSAGE) from exc
    if not set(columns) <= set(raw.columns):
        raise DataFilesError(FORMAT_MESSAGE)
    try:
        parsed = {c: raw[c].astype("int64") for c in ints}
        parsed |= {c: raw[c].astype("float64") for c in floats}
        parsed |= {c: pd.to_datetime(raw[c], format=DATE_FORMAT) for c in dates}
        parsed |= {
            c: pd.to_datetime(raw[c].where(raw[c] != ""), format=DATE_FORMAT)
            for c in nullable_dates
        }
    except (ValueError, OverflowError) as exc:
        raise DataFilesError(FORMAT_MESSAGE) from exc
    return raw[list(columns)].assign(**parsed)


def load_tables(data_dir: Path = DATA_DIR) -> Tables:
    companies = _read_csv(data_dir / "companies.csv", COMPANY_COLUMNS, ints=("company_id",))
    vendors = _read_csv(
        data_dir / "vendors.csv",
        VENDOR_COLUMNS,
        ints=("vendor_id", "payment_terms_days"),
        dates=("onboarded_on",),
    )
    transactions = _read_csv(
        data_dir / "transactions.csv",
        TRANSACTION_COLUMNS,
        ints=("txn_id", "company_id", "vendor_id"),
        floats=("amount",),
        dates=("invoice_date", "due_date"),
        nullable_dates=("paid_on",),
    )
    transactions = transactions.sort_values("txn_id", kind="stable").reset_index(drop=True)
    return Tables(companies, vendors, transactions)


def load_labels(data_dir: Path = DATA_DIR) -> pd.DataFrame:
    labels = _read_csv(
        data_dir / "labels" / "transaction_labels.csv",
        ("txn_id", "anomaly_type"),
        ints=("txn_id",),
    )
    return labels.astype({"anomaly_type": str})


def load_data_snapshot(data_dir: Path = DATA_DIR) -> int:
    path = data_dir / "manifest.json"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise _os_error(exc, path) from exc
    except UnicodeDecodeError as exc:
        raise DataFilesError(FORMAT_MESSAGE) from exc
    try:
        value = json.loads(text)["data_snapshot"]
    except (ValueError, KeyError, TypeError) as exc:
        raise DataFilesError(FORMAT_MESSAGE) from exc
    if isinstance(value, bool) or not isinstance(value, int):
        raise DataFilesError(FORMAT_MESSAGE)
    return value


def event_time(transactions: pd.DataFrame) -> pd.Series:
    """Payment date, or the invoice date for invoices that are still unpaid."""
    return transactions["paid_on"].fillna(transactions["invoice_date"])


def snapshot(tables: Tables, cut: date) -> Tables:
    """What was known at the end of day `cut`; the inputs are not changed."""
    stamp = pd.Timestamp(cut)
    tx = tables.transactions
    tx = tx[tx["invoice_date"] <= stamp].reset_index(drop=True)
    tx = tx.assign(paid_on=tx["paid_on"].where(tx["paid_on"] <= stamp))
    vendors = tables.vendors
    vendors = vendors[vendors["onboarded_on"] <= stamp].reset_index(drop=True)
    return Tables(tables.companies.copy(), vendors, tx)


def type_matrix(labels: pd.DataFrame, txn_ids: np.ndarray) -> pd.DataFrame:
    """One int8 column per T1 type, 1 where the transaction carries that label."""
    columns = {}
    for kind in T1_TYPES:
        hit = labels.loc[labels["anomaly_type"] == kind, "txn_id"].to_numpy()
        columns[kind] = np.isin(txn_ids, hit).astype(np.int8)
    return pd.DataFrame(columns, index=pd.Index(txn_ids))
