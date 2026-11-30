"""Raw-field inputs and graph structure for graph networks and the no-graph tree control.

Every transaction input is computed from that row's own fields; no aggregate over other
transactions, no transaction id, no invoice number and no absolute date index is used. Extra
edge types give the graph network structure (pair history, shared companies) instead.
"""

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd
import torch

from rdl_engine import graph
from rdl_engine.data import COUNTRIES, PAYMENT_METHODS, VENDOR_CATEGORIES, Tables
from rdl_engine.pyg import HeteroData

DAYS_PER_YEAR = 365.0
WEEKDAYS = 7
PAIR_HISTORY = 5
STAR, PAIR, VENDOR_LINKS = "star", "pair", "vendor_links"
GRAPH_KINDS = (STAR, PAIR, VENDOR_LINKS)
FOLLOWS = (graph.TXN, "follows", graph.TXN)
PRECEDES = (graph.TXN, "precedes", graph.TXN)
SHARES_COMPANY = (graph.VENDOR, "shares_company", graph.VENDOR)

NUMERIC_COLUMNS = (
    "log_amount",
    "invoice_age_years",
    "terms_days",
    "paid_after_days",
    "unpaid",
)
TRANSACTION_COLUMNS = (
    *NUMERIC_COLUMNS,
    *(f"method_{m}" for m in PAYMENT_METHODS),
    *(f"invoice_dow_{d}" for d in range(WEEKDAYS)),
    *(f"paid_dow_{d}" for d in range(WEEKDAYS)),
)
VENDOR_COLUMNS = (
    *(f"vendor_category_{c}" for c in VENDOR_CATEGORIES),
    *(f"vendor_country_{c}" for c in COUNTRIES),
    "vendor_terms",
    "vendor_onboarded_age_years",
)


def _days_between(later: pd.Series, earlier: pd.Series) -> np.ndarray:
    """Days from `earlier` to `later`; NaN where either date is missing."""
    return ((later - earlier) / pd.Timedelta(days=1)).to_numpy(np.float64)


def _age_years(cut: date, dates: pd.Series) -> np.ndarray:
    """Years from each date to the cut."""
    cut_series = pd.Series(pd.Timestamp(cut), index=dates.index)
    return _days_between(cut_series, dates) / DAYS_PER_YEAR


def _weekday_one_hot(dates: pd.Series) -> np.ndarray:
    """Monday..Sunday one-hot of each date; all zero where the date is missing."""
    codes = dates.dt.day_of_week.fillna(-1).to_numpy(np.int64)
    return graph._one_hot_codes(codes, WEEKDAYS)


def transaction_inputs(snap: Tables, cut: date) -> np.ndarray:
    """Per-transaction raw inputs in TRANSACTION_COLUMNS order, one row per transaction."""
    tx = snap.transactions
    invoice = tx["invoice_date"]
    paid_after = _days_between(tx["paid_on"], invoice)
    unpaid = np.isnan(paid_after)
    numeric = np.column_stack(
        [
            np.log1p(tx["amount"].to_numpy(np.float64)),
            _age_years(cut, invoice),
            _days_between(tx["due_date"], invoice),
            np.where(unpaid, 0.0, paid_after),
            unpaid.astype(np.float64),
        ]
    )
    parts = [
        numeric.astype(np.float32),
        graph._one_hot(tx["payment_method"], PAYMENT_METHODS),
        _weekday_one_hot(invoice),
        _weekday_one_hot(tx["paid_on"]),
    ]
    return np.hstack(parts).astype(np.float32)


def vendor_inputs(snap: Tables, cut: date) -> np.ndarray:
    """Vendor features plus the vendor's age in years at the cut."""
    vendors = snap.vendors
    age = _age_years(cut, vendors["onboarded_on"])[:, None].astype(np.float32)
    return np.hstack([graph.vendor_features(vendors), age]).astype(np.float32)


def company_inputs(snap: Tables) -> np.ndarray:
    """Company one-hot features, as the star graph uses them."""
    return graph.company_features(snap.companies)


def company_columns(snap: Tables) -> tuple[str, ...]:
    """Names of the company_inputs columns."""
    sectors = sorted(snap.companies["sector"].dropna().unique())
    return (
        *(f"size_tier_{t}" for t in graph.SIZE_TIERS),
        *(f"sector_{s}" for s in sectors),
    )


@dataclass(frozen=True)
class RawScaler:
    mean: np.ndarray
    std: np.ndarray


def fit_raw_scaler(snap: Tables, cut: date) -> RawScaler:
    """Mean and standard deviation of the numeric columns (zero deviation becomes 1)."""
    size = len(NUMERIC_COLUMNS)
    numeric = transaction_inputs(snap, cut)[:, :size].astype(np.float64)
    if len(numeric) == 0:
        return RawScaler(np.zeros(size), np.ones(size))
    std = numeric.std(axis=0)
    return RawScaler(mean=numeric.mean(axis=0), std=np.where(std == 0, 1.0, std))


def scaled_transactions(snap: Tables, cut: date, scaler: RawScaler) -> np.ndarray:
    """Transaction inputs with the numeric columns standardized; one-hot columns unchanged."""
    raw = transaction_inputs(snap, cut)
    size = len(NUMERIC_COLUMNS)
    scaled = ((raw[:, :size].astype(np.float64) - scaler.mean) / scaler.std).astype(np.float32)
    return np.hstack([scaled, raw[:, size:]]).astype(np.float32)


def _joined(values: np.ndarray, keys: pd.Series, ids: pd.Series) -> np.ndarray:
    """Rows of `values` matched by id; zeros where the id is not in `ids`."""
    pos = graph._positions(keys, ids)
    out = np.zeros((len(keys), values.shape[1]), dtype=np.float64)
    found = pos >= 0
    out[found] = values[pos[found]]
    return out


def tabular_inputs(snap: Tables, cut: date) -> pd.DataFrame:
    """Own-row inputs joined with the row's own vendor and company, indexed by txn_id."""
    tx = snap.transactions
    vendor = _joined(vendor_inputs(snap, cut), tx["vendor_id"], snap.vendors["vendor_id"])
    company = _joined(company_inputs(snap), tx["company_id"], snap.companies["company_id"])
    values = np.hstack([transaction_inputs(snap, cut).astype(np.float64), vendor, company])
    names = [*TRANSACTION_COLUMNS, *VENDOR_COLUMNS, *company_columns(snap)]
    index = pd.Index(tx["txn_id"].to_numpy(np.int64), name="txn_id")
    return pd.DataFrame(values, index=index, columns=names)


def pair_history_edges(transactions: pd.DataFrame) -> np.ndarray:
    """Edges [2, m] from each of the previous PAIR_HISTORY same-pair transactions to a row."""
    columns = ("txn_id", "invoice_date", "vendor_id", "company_id")
    order = np.lexsort([transactions[c].to_numpy() for c in columns])
    company = transactions["company_id"].to_numpy()[order]
    vendor = transactions["vendor_id"].to_numpy()[order]
    pieces = [np.empty((2, 0), dtype=np.int64)]
    for k in range(1, PAIR_HISTORY + 1):
        same = (company[k:] == company[:-k]) & (vendor[k:] == vendor[:-k])
        target = np.flatnonzero(same) + k
        pieces.append(np.stack([order[target - k], order[target]]))
    return np.hstack(pieces).astype(np.int64)


def vendor_link_edges(snap: Tables) -> np.ndarray:
    """Edges [2, m] for each ordered pair of distinct vendors that serve a common company."""
    tx = snap.transactions
    pos = graph._positions(tx["vendor_id"], snap.vendors["vendor_id"])
    pairs = pd.DataFrame({"company": tx["company_id"].to_numpy(), "vendor": pos})
    pairs = pairs[pairs["vendor"] >= 0].drop_duplicates()
    joined = pairs.merge(pairs, on="company", suffixes=("_a", "_b"))
    joined = joined[joined["vendor_a"] != joined["vendor_b"]]
    edges = joined[["vendor_a", "vendor_b"]].drop_duplicates().to_numpy(np.int64)
    return np.ascontiguousarray(edges.T).reshape(2, -1)


def _extra_edges(snap: Tables, kind: str) -> dict[tuple[str, str, str], np.ndarray]:
    if kind == PAIR:
        forward = pair_history_edges(snap.transactions)
        return {FOLLOWS: forward, PRECEDES: forward[::-1]}
    if kind == VENDOR_LINKS:
        return {SHARES_COMPANY: vendor_link_edges(snap)}
    return {}


def build_raw_graph(snap: Tables, cut: date, scaler: RawScaler, kind: str) -> HeteroData:
    """Star graph with raw inputs, plus the extra edge types of `kind`."""
    if kind not in GRAPH_KINDS:
        raise ValueError(f"Unknown graph kind {kind!r}; expected one of {GRAPH_KINDS}.")
    data = graph.build_graph(snap, scaled_transactions(snap, cut, scaler))
    data[graph.VENDOR].x = torch.from_numpy(vendor_inputs(snap, cut))
    for edge_type, edges in _extra_edges(snap, kind).items():
        data[edge_type].edge_index = torch.from_numpy(np.ascontiguousarray(edges))
    return data
