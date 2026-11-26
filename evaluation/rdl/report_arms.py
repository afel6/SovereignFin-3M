"""Report sections for the extra model arms: features, rules, intervals and comparisons."""

from __future__ import annotations

from typing import TYPE_CHECKING

from evaluation.rdl.ablation import DIRECT, FEATURE_RELATIONS
from evaluation.rdl.arms import B0F, B0W, B1, B1B, B1R, B2, B2B, B2P, B2R, B2V
from evaluation.rdl.intervals import TARGET_ALL, TARGETS
from rdl_engine.data import T1_TYPES
from rdl_engine.metrics import CI_LEVEL, Interval
from rdl_engine.rules import DUPLICATE_MAX_DAYS

if TYPE_CHECKING:
    from evaluation.rdl.run import EvalResults

NO_POSITIVES = "no positives"
NO_TYPES = "-"
SETUP_ARM_LINES = (
    "- B0f and B0w: five rules (spike, duplicate, split, weekend, new vendor) with the "
    "duplicate window chosen on the train window; B0f scores the share that fire, B0w a "
    "logistic regression on the five flags fitted on the train window.",
    "- B1b and B2b: B1 and B2 without the features that restate an injection rule (see "
    "Features and the injection rules). The kept invoice weekday, payment terms and days late "
    "still give the payment weekday of a paid invoice exactly (their sum mod 7), so these "
    "arms could still learn the weekend rule.",
    "- B1r, B2r, B2p and B2v: raw table fields only (amount, dates as age, terms, payment "
    "delay, weekdays, payment method, vendor and company columns); B1r is a tree on the "
    "transaction row joined with its vendor and company, B2r a graph network on the "
    "company-transaction-vendor graph, B2p adds edges from each invoice's 5 previous "
    "invoices of the same company-vendor pair, B2v adds vendor-vendor edges between vendors "
    "that bill a common company. B2p's edges run both ways, so through its two layers an "
    "invoice also draws on up to 10 later invoices of its pair that are in the window's "
    "snapshot (every graph arm, B2 included, draws on all of the snapshot's invoices of the "
    "invoice's vendor and company through those nodes). These arms see the payment "
    "weekday and the invoice and onboarding dates, so the weekend and new-vendor rules stay "
    "learnable from their inputs: they are free of hand-made features, not rule-blind.",
)


def num(value: float) -> str:
    return f"{value:.3f}"


def table(header: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join(["---"] * len(header)) + "|"]
    return lines + ["| " + " | ".join(row) + " |" for row in rows]


def _features(r: EvalResults) -> list[str]:
    rows = [
        [
            f"`{f.feature}`",
            ", ".join(f.types) or NO_TYPES,
            f.relation,
            "dropped" if f.relation == DIRECT else "kept",
            f.note,
        ]
        for f in FEATURE_RELATIONS
    ]
    lines = [
        "## Features and the injection rules",
        "",
        "The anomalies are injected into synthetic data by fixed rules (data_pipeline/synth), "
        "and several features compute the very quantity a rule is defined on, so B1 and B2 are "
        "told the rules; a feature marked direct is dropped in the rule-blind arms, a partial "
        "one is kept and still carries part of a rule.",
        "",
    ]
    header = ["Feature", "Types", "Relation", "Rule-blind arms (kept / dropped)", "Note"]
    return lines + table(header, rows) + [""]


def _rules(r: EvalResults) -> list[str]:
    w = r.duplicate_window
    return [
        "## Rules baselines",
        "",
        "B0 rules is the original baseline (the 4 rules in rdl_engine/rules.py with equal weight "
        f"and a 1-{DUPLICATE_MAX_DAYS} day duplicate window, no split rule); its row is kept as "
        "it was.",
        "",
        f"The duplicate window of B0f and B0w is 1-{w.max_days} days, the best F1 of the "
        f"duplicate rule against duplicate_invoice on the train window: precision "
        f"{num(w.precision)}, recall {num(w.recall)} there, against {num(w.wide_precision)} "
        f"and {num(w.wide_recall)} for the original 1-{DUPLICATE_MAX_DAYS} days (same-amount "
        "subscription invoices recur every 25-35 days).",
        "",
        "The five rules use the generator's own constants (the 10,000 approval threshold, the "
        "weekend, the 99th percentile), so B0f and B0w are informed rules, not rule-blind ones.",
        "",
    ]


def _cell(interval: Interval | None) -> str:
    if interval is None:
        return NO_POSITIVES
    return f"{num(interval.point)} [{num(interval.low)}, {num(interval.high)}]"


def _base_rates(r: EvalResults) -> str:
    test = r.counts["test"]
    normal = test["targets"] - test["positives"]
    rates = {TARGET_ALL: test["positives"] / test["targets"]}
    for t in T1_TYPES:
        rates[t] = test[t] / (test[t] + normal) if test[t] + normal else 0.0
    return (
        "Base rate of each target (positives / rows of that target on test): "
        + ", ".join(f"{target} {num(rate)}" for target, rate in rates.items())
        + "."
    )


def _intervals(r: EvalResults) -> list[str]:
    iv = r.intervals
    lines = [
        f"## Test AUPRC with {CI_LEVEL:.0%} intervals",
        "",
        "The value is the mean over seeds (one run for B0, B0f and B0w); the interval is the "
        f"2.5-97.5 percentile range over {iv.samples} bootstrap resamples of the target's "
        "rows, the same resamples for every model; the all column uses every test target, and "
        "a type column scores that type's positives against all normal test transactions "
        "(other anomaly types left out), resampling those rows.",
        "",
    ]
    rows = [[m, *(_cell(by[t]) for t in TARGETS)] for m, by in iv.by_model.items()]
    return lines + table(["Model", *TARGETS], rows) + ["", _base_rates(r), ""]


def _comparisons(r: EvalResults) -> list[str]:
    rows = [
        [
            f"{c.other} minus {c.base}",
            num(c.diff),
            f"[{num(c.low)}, {num(c.high)}]",
            c.verdict,
            "yes" if c.seeds_agree else "no",
        ]
        for c in r.intervals.comparisons
    ]
    header = ["Comparison", "Difference", f"{CI_LEVEL:.0%} interval", "Reading", "Seeds agree"]
    return [
        "## Comparisons",
        "",
        "Differences use the same bootstrap resamples for both models. The interval resamples "
        "the test rows with the fitted models held fixed, so it does not cover seed-to-seed "
        "variance: Seeds agree says whether every seed of one model scores on the same side of "
        "every seed of the other (a deterministic model counts as one seed), and where it says "
        "no the reading is not settled.",
        "",
        f"The comparison {B2P} minus {B1R} was chosen after the other results were known; the "
        "other comparisons were set in advance. The dropped rule-blind features follow the rule "
        "definitions in Features and the injection rules; one earlier candidate set, which kept "
        "vendor_age_days, had been scored on the test window.",
        "",
        *table(header, rows),
        "",
    ]


def _point(r: EvalResults, label: str) -> str:
    return num(r.intervals.by_model[label][TARGET_ALL].point)


def _type_points(r: EvalResults, label: str) -> str:
    parts = []
    for t in T1_TYPES:
        interval = r.intervals.by_model[label][t]
        parts.append(f"{t} {NO_POSITIVES if interval is None else num(interval.point)}")
    return ", ".join(parts)


def _reading(r: EvalResults) -> list[str]:
    def p(label: str) -> str:
        return _point(r, label)

    return [
        "## What the arms show",
        "",
        f"All features: {B1} {p(B1)}, {B2} {p(B2)}; fair rules: {B0F} {p(B0F)}, {B0W} {p(B0W)}.",
        "",
        f"Rule-blind: {B1B} {p(B1B)}, {B2B} {p(B2B)}. {B1B} per type: {_type_points(r, B1B)}. "
        f"{B2B} per type: {_type_points(r, B2B)}.",
        "",
        f"Raw fields: {B1R} {p(B1R)}, {B2R} {p(B2R)}, {B2P} {p(B2P)}, {B2V} {p(B2V)}.",
        "",
        "The full-feature scores measure how well the features restate the injection rules; "
        "the rule-blind and raw-field arms show what a model learns from generic fields. A "
        "type whose rule-blind value stays near its base rate is not detectable from generic "
        "features in this data. The rule-blind arms can still compute the payment weekday "
        "from kept features, and the raw-field arms see it and the dates behind a vendor's "
        "age, so a high weekend value there, or a high new-vendor value in a raw-field arm, is "
        "not evidence of detection without the rules.",
        "",
    ]


def arm_sections(r: EvalResults) -> list[list[str]]:
    """The sections that follow the per-type recall table, in report order."""
    return [_features(r), _rules(r), _intervals(r), _comparisons(r), _reading(r)]
