"""Time-ordered train/val/test splits with point-in-time features and T1 labels."""

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from rdl_engine.data import (
    WINDOWS,
    DataFilesError,
    Tables,
    Window,
    event_time,
    snapshot,
    type_matrix,
)
from rdl_engine.features import point_in_time_features

MONTH_FORMAT = "%Y-%m"
NO_POSITIVES_MESSAGE = (
    "The {name} window holds no labelled anomaly; training and evaluation need at least one."
)
NO_NEGATIVES_MESSAGE = (
    "The {name} window holds only labelled anomalies; training and evaluation need at least "
    "one normal transaction."
)


@dataclass(frozen=True)
class Split:
    name: str
    cut: date
    snapshot: Tables
    features: pd.DataFrame
    target_pos: np.ndarray
    y: np.ndarray
    types: pd.DataFrame
    months: np.ndarray


def _target_mask(events: pd.Series, window: Window) -> np.ndarray:
    mask = events <= pd.Timestamp(window.end)
    if window.start is not None:
        mask &= events >= pd.Timestamp(window.start)
    return mask.to_numpy()


def build_split(tables: Tables, labels: pd.DataFrame, window: Window) -> Split:
    """Targets are the transactions whose event time (on the full tables) is in the window."""
    events = event_time(tables.transactions)
    mask = _target_mask(events, window)
    target_ids = tables.transactions["txn_id"].to_numpy(np.int64)[mask]
    snap = snapshot(tables, window.end)
    snap_ids = pd.Index(snap.transactions["txn_id"])
    target_pos = snap_ids.get_indexer(target_ids).astype(np.int64)
    types = type_matrix(labels, target_ids)
    months = events[mask].dt.strftime(MONTH_FORMAT).to_numpy(dtype=str)
    return Split(
        name=window.name,
        cut=window.end,
        snapshot=snap,
        features=point_in_time_features(snap),
        target_pos=target_pos,
        y=types.to_numpy().any(axis=1).astype(np.int8),
        types=types,
        months=months,
    )


def build_splits(tables: Tables, labels: pd.DataFrame) -> dict[str, Split]:
    return {w.name: build_split(tables, labels, w) for w in WINDOWS}


def check_splits(splits: dict[str, Split]) -> None:
    """Raise when a window has no positive or no negative target to learn from or score."""
    for name, split in splits.items():
        if not split.y.any():
            raise DataFilesError(NO_POSITIVES_MESSAGE.format(name=name))
        if split.y.all():
            raise DataFilesError(NO_NEGATIVES_MESSAGE.format(name=name))
