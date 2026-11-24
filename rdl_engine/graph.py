"""Heterogeneous company - transaction - vendor graph and its feature encoders."""

from dataclasses import dataclass

import numpy as np
import pandas as pd
import torch
from torch_geometric.data import HeteroData

from rdl_engine.data import COUNTRIES, PAYMENT_METHODS, SIZE_TIERS, VENDOR_CATEGORIES, Tables
from rdl_engine.features import CATEGORICAL_COLUMNS, FEATURE_COLUMNS

TXN, COMPANY, VENDOR = "transaction", "company", "vendor"
EDGE_TYPES = (
    (TXN, "billed_to", COMPANY),
    (COMPANY, "billed", TXN),
    (TXN, "issued_by", VENDOR),
    (VENDOR, "issued", TXN),
)
TERMS_SCALE = 90.0
VOCABULARIES = {
    "payment_method": PAYMENT_METHODS,
    "vendor_category": VENDOR_CATEGORIES,
    "size_tier": SIZE_TIERS,
}
NUMERIC_COLUMNS = tuple(c for c in FEATURE_COLUMNS if c not in CATEGORICAL_COLUMNS)


def _one_hot(values: pd.Series, vocabulary: tuple[str, ...]) -> np.ndarray:
    index = {name: i for i, name in enumerate(vocabulary)}
    out = np.zeros((len(values), len(vocabulary)), dtype=np.float32)
    for row, value in enumerate(values):
        if value in index:
            out[row, index[value]] = 1.0
    return out


def company_features(companies: pd.DataFrame) -> np.ndarray:
    sectors = tuple(sorted(companies["sector"].dropna().unique()))
    return np.hstack(
        [_one_hot(companies["size_tier"], SIZE_TIERS), _one_hot(companies["sector"], sectors)]
    ).astype(np.float32)


def vendor_features(vendors: pd.DataFrame) -> np.ndarray:
    terms = (vendors["payment_terms_days"].to_numpy(dtype=np.float64) / TERMS_SCALE)[:, None]
    return np.hstack(
        [
            _one_hot(vendors["category"], VENDOR_CATEGORIES),
            _one_hot(vendors["country"], COUNTRIES),
            terms,
        ]
    ).astype(np.float32)


@dataclass(frozen=True)
class Standardizer:
    mean: np.ndarray
    std: np.ndarray


def fit_standardizer(features: pd.DataFrame) -> Standardizer:
    values = features[list(NUMERIC_COLUMNS)].to_numpy(dtype=np.float64)
    std = values.std(axis=0)
    return Standardizer(mean=values.mean(axis=0), std=np.where(std == 0, 1.0, std))


def _one_hot_codes(codes: np.ndarray, size: int) -> np.ndarray:
    out = np.zeros((len(codes), size), dtype=np.float32)
    valid = (codes >= 0) & (codes < size)
    out[np.flatnonzero(valid), codes[valid]] = 1.0
    return out


def encode_transactions(features: pd.DataFrame, std: Standardizer) -> np.ndarray:
    numeric = features[list(NUMERIC_COLUMNS)].to_numpy(dtype=np.float64)
    parts = [((numeric - std.mean) / std.std).astype(np.float32)]
    for column in CATEGORICAL_COLUMNS:
        codes = features[column].to_numpy(dtype=np.int64)
        parts.append(_one_hot_codes(codes, len(VOCABULARIES[column])))
    return np.hstack(parts).astype(np.float32)


def _positions(keys: pd.Series, node_ids: pd.Series) -> np.ndarray:
    return pd.Index(node_ids).get_indexer(keys)


def _edges(txn_pos: np.ndarray, other_pos: np.ndarray) -> tuple[torch.Tensor, torch.Tensor]:
    keep = other_pos >= 0
    forward = np.stack([txn_pos[keep], other_pos[keep]]).astype(np.int64)
    return torch.from_numpy(forward), torch.from_numpy(forward[::-1].copy())


def build_graph(snap: Tables, txn_x: np.ndarray) -> HeteroData:
    data = HeteroData()
    data[COMPANY].x = torch.from_numpy(company_features(snap.companies))
    data[VENDOR].x = torch.from_numpy(vendor_features(snap.vendors))
    data[TXN].x = torch.from_numpy(np.ascontiguousarray(txn_x, dtype=np.float32))
    txns = snap.transactions
    txn_pos = np.arange(len(txns), dtype=np.int64)
    company_pos = _positions(txns["company_id"], snap.companies["company_id"])
    vendor_pos = _positions(txns["vendor_id"], snap.vendors["vendor_id"])
    data[EDGE_TYPES[0]].edge_index, data[EDGE_TYPES[1]].edge_index = _edges(txn_pos, company_pos)
    data[EDGE_TYPES[2]].edge_index, data[EDGE_TYPES[3]].edge_index = _edges(txn_pos, vendor_pos)
    return data
