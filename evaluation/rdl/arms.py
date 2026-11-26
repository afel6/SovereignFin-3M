"""The extra model arms of the evaluation: fair rules, rule-blind and raw-field models."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

import numpy as np

from evaluation.rdl import ablation, fair_rules, raw_graph
from rdl_engine import gbdt, gnn, metrics
from rdl_engine.dataset import Split
from rdl_engine.train import FittedModel, TrainConfig, fit_b1, fit_b2

B0, B1, B2 = "B0 rules", "B1 GBDT", "B2 GNN"
B0F = "B0f fair rules"
B0W = "B0w weighted rules"
B1B = "B1b GBDT rule-blind"
B2B = "B2b GNN rule-blind"
B1R = "B1r GBDT raw fields"
B2R = "B2r GNN raw fields"
B2P = "B2p GNN raw + pair history"
B2V = "B2v GNN raw + vendor links"

Fitter = Callable[[Split, Split, TrainConfig], FittedModel]


@dataclass(frozen=True)
class Arm:
    """One extra model: its report label, rows column, fitter and how often it is fitted."""

    label: str
    column: str
    fit: Fitter
    seeded: bool
    raw_gnn: bool = False


def _target_ap(split: Split, scores: np.ndarray) -> float:
    return metrics.average_precision(split.y, scores[split.target_pos])


def _blinded(model: FittedModel) -> FittedModel:
    """The model fitted on blinded splits, scoring every split it is given blinded."""

    def predict(split: Split) -> np.ndarray:
        return model.predict(ablation.blind_split(split))

    return FittedModel(model.name, model.val_ap, predict)


def fit_blind_gbdt(train: Split, val: Split, config: TrainConfig) -> FittedModel:
    """B1 on the rule-blind features."""
    blind_train, blind_val = ablation.blind_split(train), ablation.blind_split(val)
    return _blinded(fit_b1(blind_train, blind_val, config.seed))


def fit_blind_gnn(train: Split, val: Split, config: TrainConfig) -> FittedModel:
    """B2 on the rule-blind features."""
    blind_train, blind_val = ablation.blind_split(train), ablation.blind_split(val)
    return _blinded(fit_b2(blind_train, blind_val, config))


def fit_raw_gbdt(train: Split, val: Split, config: TrainConfig) -> FittedModel:
    """A tree on the raw table fields of each transaction row, with no graph."""
    frame = raw_graph.tabular_inputs(train.snapshot, train.cut)
    columns = tuple(frame.columns)
    model = gbdt.fit_gbdt(
        frame.iloc[train.target_pos], train.y, config.seed, columns=columns, categorical=()
    )

    def predict(split: Split) -> np.ndarray:
        inputs = raw_graph.tabular_inputs(split.snapshot, split.cut)
        return gbdt.predict_gbdt(model, inputs, columns)

    return FittedModel("gbdt_raw", _target_ap(val, predict(val)), predict)


def fit_raw_gnn(kind: str, train: Split, val: Split, config: TrainConfig) -> FittedModel:
    """A graph network on raw inputs over the graph of `kind`."""
    scaler = raw_graph.fit_raw_scaler(train.snapshot, train.cut)

    def build(split: Split):
        return raw_graph.build_raw_graph(split.snapshot, split.cut, scaler, kind)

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

    return FittedModel(f"gnn_{kind}", _target_ap(val, predict(val)), predict)


ARMS: tuple[Arm, ...] = (
    Arm(B0F, "rules_fair", fair_rules.fit_rule_count, seeded=False),
    Arm(B0W, "rules_weighted", fair_rules.fit_rule_weights, seeded=False),
    Arm(B1B, "gbdt_blind", fit_blind_gbdt, seeded=True),
    Arm(B2B, "gnn_blind", fit_blind_gnn, seeded=True),
    Arm(B1R, "gbdt_raw", fit_raw_gbdt, seeded=True),
    Arm(B2R, "gnn_raw", partial(fit_raw_gnn, raw_graph.STAR), seeded=True, raw_gnn=True),
    Arm(B2P, "gnn_raw_pair", partial(fit_raw_gnn, raw_graph.PAIR), seeded=True, raw_gnn=True),
    Arm(
        B2V,
        "gnn_raw_vendor",
        partial(fit_raw_gnn, raw_graph.VENDOR_LINKS),
        seeded=True,
        raw_gnn=True,
    ),
)

# (base, other): the difference is other minus base.
COMPARISONS: tuple[tuple[str, str], ...] = (
    (B0W, B1),
    (B1B, B2B),
    (B1R, B2R),
    (B1R, B2P),
    (B2R, B2P),
    (B2R, B2V),
)
