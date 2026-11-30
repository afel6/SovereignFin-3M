"""Per-transaction test scores of every model run, written as a CSV for later checks."""

import csv
import gzip
import io
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

GZIP_SUFFIX = ".gz"
GZIP_MTIME = 0
ID_COLUMN = "transaction_id"
LABEL_COLUMN = "label"
B0_COLUMN = "b0_rules"
# Column-name prefixes the claims checker reads as the headline model columns.
RESERVED_PREFIXES = ("b0_rules", "b1_gbdt_seed", "b2_gnn_seed")


@dataclass(frozen=True)
class TestRows:
    """Test-window targets in split order with the score each model column gave them."""

    transaction_ids: tuple[int, ...]
    labels: tuple[int, ...]
    scores: dict[str, tuple[float, ...]]


def build_test_rows(
    transaction_ids: Sequence[int],
    labels: Sequence[int],
    b0: Sequence[np.ndarray],
    b1: Sequence[np.ndarray],
    b2: Sequence[np.ndarray],
    seeds: Sequence[int],
    extra: Mapping[str, np.ndarray] | None = None,
) -> TestRows:
    """Build the rows: B0's single column, then one column per seed for B1 and for B2.

    `extra` columns follow in mapping order; a name that is taken or starts with a headline
    prefix is refused.
    """
    scores: dict[str, np.ndarray] = {B0_COLUMN: b0[0]}
    scores.update({f"b1_gbdt_seed{s}": a for s, a in zip(seeds, b1, strict=True)})
    scores.update({f"b2_gnn_seed{s}": a for s, a in zip(seeds, b2, strict=True)})
    for name, column in (extra or {}).items():
        if name in scores or name.startswith(RESERVED_PREFIXES):
            raise ValueError(f"The extra column name {name!r} is taken or reserved.")
        scores[name] = column
    return TestRows(
        transaction_ids=tuple(int(i) for i in transaction_ids),
        labels=tuple(int(v) for v in labels),
        scores={name: tuple(float(x) for x in column) for name, column in scores.items()},
    )


def _write_csv(handle, rows: TestRows) -> None:
    writer = csv.writer(handle, lineterminator="\n")
    columns: Mapping[str, tuple[float, ...]] = rows.scores
    writer.writerow([ID_COLUMN, LABEL_COLUMN, *columns])
    for i, (txn_id, label) in enumerate(zip(rows.transaction_ids, rows.labels, strict=True)):
        writer.writerow([txn_id, label, *(repr(float(col[i])) for col in columns.values())])


def write_rows(path: Path, rows: TestRows) -> None:
    """Write the CSV; a `.gz` path gets reproducible gzip (no time, no file name)."""
    if path.suffix != GZIP_SUFFIX:
        with path.open("w", encoding="utf-8", newline="") as handle:
            _write_csv(handle, rows)
        return
    with path.open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=GZIP_MTIME) as packed:
            with io.TextIOWrapper(packed, encoding="utf-8", newline="") as handle:
                _write_csv(handle, rows)
