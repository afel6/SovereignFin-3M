"""Train the GBDT and GNN models, pick the better one and write production scores."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from database.queries import QueryError
from rdl_engine import gbdt, gnn, graph, metrics, rules, store
from rdl_engine.api import TrainReport
from rdl_engine.data import (
    DATA_DIR,
    DataFilesError,
    load_data_snapshot,
    load_labels,
    load_tables,
)
from rdl_engine.dataset import Split, build_splits, check_splits
from rdl_engine.gnn import GnnConfig

MODEL_REVISION = 1
GBDT = "gbdt"
GNN = "gnn"
OWNER_URL_VARIABLE = "DATABASE_URL_OWNER"
OWNER_URL_MISSING_MESSAGE = f"{OWNER_URL_VARIABLE} is not set."
HELP_FLAGS = ("--help", "-h")
UNKNOWN_ARGUMENT_MESSAGE = "Unknown argument: {argument}. Run with --help to see the usage."
USAGE = f"""Usage: uv run --env-file .env python -m rdl_engine.train

Trains the gradient-boosted and graph models on the synthetic data in data/, picks the better
one by validation AUPRC, scores every transaction and stores the scores in anomaly_scores.
The command takes no options besides --help.

Environment variables:
  {OWNER_URL_VARIABLE}  connection URL of the database owner that writes the scores (required)"""

# Scores every transaction row of a split's snapshot.
Predictor = Callable[[Split], np.ndarray]


def model_version(name: str) -> str:
    return f"rdl-{name}-r{MODEL_REVISION}"


@dataclass(frozen=True)
class TrainConfig:
    gnn: GnnConfig = GnnConfig()
    seed: int = 0


@dataclass(frozen=True)
class FittedModel:
    name: str
    val_ap: float
    predict: Predictor


def _target_ap(split: Split, scores: np.ndarray) -> float:
    return metrics.average_precision(split.y, scores[split.target_pos])


def fit_b1(train: Split, val: Split, seed: int) -> FittedModel:
    """Fit the gradient-boosted trees on the training targets and score validation."""
    model = gbdt.fit_gbdt(train.features.iloc[train.target_pos], train.y, seed)

    def predict(split: Split) -> np.ndarray:
        return gbdt.predict_gbdt(model, split.features)

    return FittedModel(GBDT, _target_ap(val, predict(val)), predict)


def fit_b2(train: Split, val: Split, config: TrainConfig) -> FittedModel:
    """Fit the heterogeneous graph network, stopping on validation AUPRC."""
    standardizer = graph.fit_standardizer(train.features)

    def build(split: Split):
        x = graph.encode_transactions(split.features, standardizer)
        return graph.build_graph(split.snapshot, x)

    model = gnn.fit_gnn(
        build(train),
        train.target_pos,
        train.y,
        build(val),
        val.target_pos,
        val.y,
        config.gnn,
        config.seed,
    )

    def predict(split: Split) -> np.ndarray:
        return gnn.predict_gnn(model, build(split))

    return FittedModel(GNN, _target_ap(val, predict(val)), predict)


def choose(b1: FittedModel, b2: FittedModel) -> FittedModel:
    """Higher validation AUPRC wins; a tie goes to the GBDT."""
    return b2 if b2.val_ap > b1.val_ap else b1


def _notes(b1: FittedModel, b2: FittedModel, chosen: FittedModel, written: int, n: int) -> str:
    return (
        f"chose {chosen.name} (val AUPRC gbdt {b1.val_ap:.3f}, gnn {b2.val_ap:.3f}); "
        f"wrote {written} of {n} rows; rows whose stored data_snapshot is newer were kept"
    )


def run(db_url: str, data_dir: Path = DATA_DIR, config: TrainConfig = TrainConfig()) -> TrainReport:
    """Train both models, score every transaction with the better one and store the scores."""
    tables = load_tables(data_dir)
    labels = load_labels(data_dir)
    snapshot_id = load_data_snapshot(data_dir)
    splits = build_splits(tables, labels)
    check_splits(splits)
    train, val, test = splits["train"], splits["val"], splits["test"]

    b1 = fit_b1(train, val, config.seed)
    b2 = fit_b2(train, val, config)
    chosen = choose(b1, b2)

    scores = chosen.predict(test)
    txn_ids = test.snapshot.transactions["txn_id"].to_numpy()
    written = store.write_scores(
        db_url,
        txn_ids,
        scores,
        rules.reasons(test.features),
        model_version(chosen.name),
        snapshot_id,
    )
    return TrainReport(
        model_version=model_version(chosen.name),
        auprc=_target_ap(test, scores),
        n_train=len(train.target_pos),
        n_test=len(test.target_pos),
        notes=_notes(b1, b2, chosen, written, len(txn_ids)),
    )


def _first_unknown(args: list[str]) -> str:
    """The first argument that is not a help flag (the first one when all are)."""
    return next((arg for arg in args if arg not in HELP_FLAGS), args[0])


def main(argv: list[str] | None = None) -> int:
    """Command line entry: train, score and print one result line."""
    args = argv or []
    if args and list(args) in ([flag] for flag in HELP_FLAGS):
        print(USAGE)
        return 0
    if args:
        print(UNKNOWN_ARGUMENT_MESSAGE.format(argument=_first_unknown(args)), file=sys.stderr)
        return 2
    url = os.environ.get(OWNER_URL_VARIABLE)
    if not url:
        print(OWNER_URL_MISSING_MESSAGE)
        return 1
    try:
        report = run(url)
    except (DataFilesError, QueryError) as exc:
        print(str(exc))
        return 1
    print(
        f"Scored all transactions with {report.model_version} "
        f"(test AUPRC {report.auprc:.3f}); {report.notes}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
