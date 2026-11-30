"""Evaluate the rules, GBDT and GNN anomaly models and write the results report."""

import argparse
import errno
import os
import platform
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from evaluation.rdl.arms import ARMS, B0, B1, B2, COMPARISONS, Arm
from evaluation.rdl.fair_rules import DuplicateWindow, choose_duplicate_window
from evaluation.rdl.intervals import Intervals, compute_intervals
from evaluation.rdl.leak_check import leak_ratios
from evaluation.rdl.report import render
from evaluation.rdl.rows import TestRows, build_test_rows, write_rows
from rdl_engine import metrics
from rdl_engine.data import (
    DATA_DIR,
    T1_TYPES,
    WINDOWS,
    DataFilesError,
    load_data_snapshot,
    load_labels,
    load_tables,
)
from rdl_engine.dataset import Split, build_splits, check_splits
from rdl_engine.gnn import GnnConfig
from rdl_engine.rules import rule_score
from rdl_engine.train import GNN, FittedModel, TrainConfig, choose, fit_b1, fit_b2

DEFAULT_SEEDS = (0, 1, 2, 3, 4)
DEFAULT_OUT = Path(__file__).resolve().parent / "results.md"
OPEN_START = "start of data"
ROWS_ERROR = "The rows file could not be written."
OUTPUT_ERROR = "The results file could not be written."
OUTPUT_MISSING_FOLDER = "The output folder does not exist."
OUTPUT_IS_FOLDER = "The output path is a folder."
OUTPUT_DENIED = "The results file cannot be written: permission denied."
# python -m rdl_engine.train fits this seed; the report names the model it stores.
TRAINING_SEED = TrainConfig().seed
SEED_MISSING = f"The seeds must include the training seed {TRAINING_SEED}."


@dataclass(frozen=True)
class EvalConfig:
    seeds: tuple[int, ...] = DEFAULT_SEEDS
    gnn: GnnConfig = field(default_factory=GnnConfig)
    bootstrap_samples: int = metrics.BOOTSTRAP_SAMPLES
    raw_gnn: GnnConfig = field(default_factory=GnnConfig)

    def __post_init__(self) -> None:
        if TRAINING_SEED not in self.seeds:
            raise ValueError(SEED_MISSING)


@dataclass(frozen=True)
class EvalResults:
    data_snapshot: int
    windows: tuple[tuple[str, str, str], ...]
    counts: dict[str, dict[str, int]]
    seeds: tuple[int, ...]
    metrics: dict[str, dict[str, tuple[float, float]]]
    base_rate: float
    ceiling: float
    type_recall: dict[str, dict[str, float]]
    type_ceiling: dict[str, float]
    bootstrap_samples: int
    bootstrap_diff: float
    bootstrap_low: float
    bootstrap_high: float
    verdict: str
    production: str
    production_seed: int
    production_val: dict[str, float]
    leak: dict[str, tuple[float, float] | None]
    runtime: dict[str, float]
    hardware: dict[str, str]
    test_rows: TestRows
    arms: tuple[str, ...]
    intervals: Intervals
    duplicate_window: DuplicateWindow


@dataclass(frozen=True)
class Run:
    val_ap: float
    test_ap: float
    test_auc: float
    test_recall: float
    type_recall: dict[str, float]
    test_scores: np.ndarray
    model: FittedModel | None = None


def _timed(fn, *args):
    start = time.perf_counter()
    result = fn(*args)
    return result, time.perf_counter() - start


def _mean_sd(values: list[float]) -> tuple[float, float]:
    sd = float(np.std(values, ddof=1)) if len(values) >= 2 else 0.0
    return float(np.mean(values)), sd


def _type_recall(weights: np.ndarray, column: np.ndarray) -> float:
    total = float(column.sum())
    return float((weights * column).sum() / total) if total > 0 else 0.0


def _make_run(
    val_ap: float, test: Split, test_scores: np.ndarray, model: FittedModel | None = None
) -> Run:
    weights = metrics.alert_weights(test_scores, test.months)
    per_type = {t: _type_recall(weights, test.types[t].to_numpy()) for t in T1_TYPES}
    return Run(
        val_ap=val_ap,
        test_ap=metrics.average_precision(test.y, test_scores),
        test_auc=metrics.roc_auc(test.y, test_scores),
        test_recall=metrics.budget_recall(test.y, test_scores, test.months),
        type_recall=per_type,
        test_scores=test_scores,
        model=model,
    )


def _run_b0(splits: dict[str, Split]) -> list[Run]:
    val, test = splits["val"], splits["test"]
    val_scores = rule_score(val.features)[val.target_pos]
    test_scores = rule_score(test.features)[test.target_pos]
    return [_make_run(metrics.average_precision(val.y, val_scores), test, test_scores)]


def _model_run(model: FittedModel, test: Split) -> Run:
    return _make_run(model.val_ap, test, model.predict(test)[test.target_pos], model)


def _run_b1(splits: dict[str, Split], seeds: tuple[int, ...]) -> list[Run]:
    train, val, test = splits["train"], splits["val"], splits["test"]
    return [_model_run(fit_b1(train, val, seed), test) for seed in seeds]


def _run_b2(splits: dict[str, Split], config: EvalConfig) -> list[Run]:
    train, val, test = splits["train"], splits["val"], splits["test"]
    return [
        _model_run(fit_b2(train, val, TrainConfig(gnn=config.gnn, seed=seed)), test)
        for seed in config.seeds
    ]


def _summarize(runs: list[Run]) -> dict[str, tuple[float, float]]:
    return {
        "val_auprc": _mean_sd([r.val_ap for r in runs]),
        "test_auprc": _mean_sd([r.test_ap for r in runs]),
        "test_roc_auc": _mean_sd([r.test_auc for r in runs]),
        "test_recall": _mean_sd([r.test_recall for r in runs]),
    }


def _mean_type_recall(runs: list[Run]) -> dict[str, float]:
    return {t: float(np.mean([r.type_recall[t] for r in runs])) for t in T1_TYPES}


def _counts(splits: dict[str, Split]) -> dict[str, dict[str, int]]:
    counts = {}
    for name, split in splits.items():
        unpaid = split.snapshot.transactions["paid_on"].isna().to_numpy()[split.target_pos]
        entry = {"targets": len(split.target_pos), "positives": int(split.y.sum())}
        entry["unpaid"] = int(unpaid.sum())
        entry.update({t: int(split.types[t].sum()) for t in T1_TYPES})
        counts[name] = entry
    return counts


def _windows(splits: dict[str, Split]) -> tuple[tuple[str, str, str], ...]:
    return tuple(
        (w.name, OPEN_START if w.start is None else w.start.isoformat(), w.end.isoformat())
        for w in WINDOWS
        if w.name in splits
    )


def _hardware() -> dict[str, str]:
    import sklearn
    import torch
    import torch_geometric

    return {
        "processor": platform.processor() or "unknown",
        "cpu_count": str(os.cpu_count()),
        "torch_threads": str(torch.get_num_threads()),
        "torch": torch.__version__,
        "torch_geometric": torch_geometric.__version__,
        "scikit-learn": sklearn.__version__,
    }


def _production(
    b1: list[Run], b2: list[Run], seeds: tuple[int, ...]
) -> tuple[str, dict[str, float]]:
    """The model train.run stores: train.choose on the two fits of the training seed."""
    training_run = seeds.index(TRAINING_SEED)
    gbdt, gnn = b1[training_run].model, b2[training_run].model
    name = B2 if choose(gbdt, gnn).name == GNN else B1
    return name, {B1: gbdt.val_ap, B2: gnn.val_ap}


def _run_arm(splits: dict[str, Split], config: EvalConfig, arm: Arm) -> list[Run]:
    train, val, test = splits["train"], splits["val"], splits["test"]
    gnn_config = config.raw_gnn if arm.raw_gnn else config.gnn
    seeds = config.seeds if arm.seeded else (TRAINING_SEED,)
    return [
        _model_run(arm.fit(train, val, TrainConfig(gnn=gnn_config, seed=seed)), test)
        for seed in seeds
    ]


def _run_arms(
    splits: dict[str, Split], config: EvalConfig
) -> tuple[dict[str, list[Run]], dict[str, float]]:
    """Every arm's runs by label, and the seconds of all its fits by column name."""
    runs, seconds = {}, {}
    for arm in ARMS:
        runs[arm.label], seconds[arm.column] = _timed(_run_arm, splits, config, arm)
    return runs, seconds


def _test_rows(
    test: Split,
    runs: dict[str, list[Run]],
    seeds: tuple[int, ...],
) -> TestRows:
    """The test-window targets with the score every run gave them, in the split's order."""
    extra = {}
    for arm in ARMS:
        arm_runs = runs[arm.label]
        if arm.seeded:
            extra.update(
                {
                    f"{arm.column}_seed{s}": r.test_scores
                    for s, r in zip(seeds, arm_runs, strict=True)
                }
            )
        else:
            extra[arm.column] = arm_runs[0].test_scores
    return build_test_rows(
        test.snapshot.transactions["txn_id"].to_numpy()[test.target_pos],
        test.y,
        [r.test_scores for r in runs[B0]],
        [r.test_scores for r in runs[B1]],
        [r.test_scores for r in runs[B2]],
        seeds,
        extra,
    )


def _score_arrays(runs: dict[str, list[Run]]) -> dict[str, list[np.ndarray]]:
    return {label: [r.test_scores for r in label_runs] for label, label_runs in runs.items()}


def _run_fields(runs: dict[str, list[Run]], test: Split) -> dict:
    """The EvalResults fields summarising every model's runs on the test split."""
    return {
        "metrics": {label: _summarize(r) for label, r in runs.items()},
        "base_rate": float(test.y.mean()),
        "ceiling": metrics.budget_ceiling(test.y, test.months),
        "type_recall": {label: _mean_type_recall(r) for label, r in runs.items()},
        "type_ceiling": {
            t: metrics.budget_ceiling(test.types[t].to_numpy(), test.months) for t in T1_TYPES
        },
    }


def evaluate(data_dir: Path = DATA_DIR, config: EvalConfig = EvalConfig()) -> EvalResults:
    start = time.perf_counter()
    tables, labels = load_tables(data_dir), load_labels(data_dir)
    data_snapshot = load_data_snapshot(data_dir)
    splits, t_splits = _timed(build_splits, tables, labels)
    check_splits(splits)
    b0, t_b0 = _timed(_run_b0, splits)
    b1, t_b1 = _timed(_run_b1, splits, config.seeds)
    b2, t_b2 = _timed(_run_b2, splits, config)
    arm_runs, t_arms = _run_arms(splits, config)
    runs = {B0: b0, B1: b1, B2: b2, **arm_runs}
    test = splits["test"]
    boot, t_boot = _timed(
        metrics.paired_bootstrap,
        test.y, [r.test_scores for r in b1], [r.test_scores for r in b2], config.bootstrap_samples,
    )  # fmt: skip
    intervals, t_intervals = _timed(
        compute_intervals, test, _score_arrays(runs), COMPARISONS, config.bootstrap_samples
    )
    leak, t_leak = _timed(leak_ratios, tables.transactions, labels)
    production, production_val = _production(b1, b2, config.seeds)
    runtime = {
        "splits": t_splits, "b0": t_b0, "b1": t_b1, "b2": t_b2, **t_arms,
        "bootstrap": t_boot, "intervals": t_intervals, "leak_check": t_leak,
        "total": time.perf_counter() - start,
    }  # fmt: skip
    return EvalResults(
        data_snapshot=data_snapshot,
        windows=_windows(splits),
        counts=_counts(splits),
        seeds=config.seeds,
        **_run_fields(runs, test),
        bootstrap_samples=config.bootstrap_samples,
        bootstrap_diff=boot.diff,
        bootstrap_low=boot.low,
        bootstrap_high=boot.high,
        verdict=metrics.verdict(boot),
        production=production,
        production_seed=TRAINING_SEED,
        production_val=production_val,
        leak=leak,
        runtime=runtime,
        hardware=_hardware(),
        test_rows=_test_rows(test, runs, config.seeds),
        arms=tuple(arm.label for arm in ARMS),
        intervals=intervals,
        duplicate_window=choose_duplicate_window(splits["train"]),
    )


def _output_message(exc: OSError, out: Path) -> str:
    code = exc.errno
    denied = code in (errno.EACCES, errno.EPERM)
    if code == errno.ENOENT:
        return OUTPUT_MISSING_FOLDER
    if code == errno.EISDIR or (denied and out.is_dir()):
        return OUTPUT_IS_FOLDER
    if denied:
        return OUTPUT_DENIED
    return OUTPUT_ERROR


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="evaluation.rdl.run", description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--rows", type=Path, default=None)
    args = parser.parse_args(argv)
    try:
        results = evaluate(args.data_dir, EvalConfig())
    except DataFilesError as exc:
        print(str(exc))
        return 1
    try:
        args.out.write_text(render(results), encoding="utf-8", newline="\n")
    except OSError as exc:
        print(_output_message(exc, args.out))
        return 1
    if args.rows is not None:
        try:
            write_rows(args.rows, results.test_rows)
        except OSError:
            print(ROWS_ERROR)
            return 1
    print(f"Evaluation written to {args.out.name}; production model {results.production}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
