"""Markdown report of the anomaly model evaluation."""

from __future__ import annotations

from typing import TYPE_CHECKING

from evaluation.rdl.arms import B0, B1, B2
from evaluation.rdl.leak_check import MAX_LEAK_RATIO, UNION
from evaluation.rdl.report_arms import SETUP_ARM_LINES, arm_sections, num, table
from rdl_engine.data import T1_TYPES
from rdl_engine.metrics import ALERT_SHARE, CI_LEVEL

if TYPE_CHECKING:
    from evaluation.rdl.run import EvalResults

MODELS = (B0, B1, B2)
NOT_CHECKED = "not checked"
MAIN_INTRO = "Mean ± sd over the seeds (B0 rules, B0f and B0w are deterministic, sd 0)."
LEAK_SCOPE = (
    "It covers only the transaction id and the invoice-number format; it does not cover "
    "features that restate an injection rule (see Features and the injection rules)."
)
VERDICT_SENTENCES = {
    "above zero": "The GNN adds value: the interval for the AUPRC difference lies above zero.",
    "includes zero": (
        "There is no evidence the GNN adds value: the interval for the AUPRC difference "
        "includes zero."
    ),
    "below zero": (
        "On the test window the GNN is worse than the GBDT: the interval for the AUPRC "
        "difference lies below zero."
    ),
}
BUDGET_LABEL = f"{ALERT_SHARE:.1%}"


_num = num
_table = table


def _mean_sd(pair: tuple[float, float]) -> str:
    return f"{_num(pair[0])} ± {_num(pair[1])}"


def _setup(r: EvalResults) -> list[str]:
    lines = ["## Setup", "", f"- Data snapshot: {r.data_snapshot}"]
    for name, start, end in r.windows:
        lines.append(f"- Window {name}: {start} to {end}")
    lines += [
        "- Positive class: the union of the five injected types "
        f"({', '.join(T1_TYPES)}); late_payment is excluded.",
        "- A transaction belongs to the window of its event time: the payment date, or the "
        "invoice date while it is unpaid. Features are computed from the data as it "
        "stood at the end of the window.",
        "- B2 gets the same features as B1.",
        *SETUP_ARM_LINES,
        f"- Alert budget: per month the top ceil({BUDGET_LABEL} of the transactions) by score; "
        "transactions tied at the cut-off share the remaining slots equally. The recall "
        "ceiling is the share of positives an ideal ranking reaches with that budget.",
        "",
    ]
    header = ["Split", "Targets", "Positives", "Unpaid", *T1_TYPES]
    rows = [
        [
            name,
            *(str(c[k]) for k in ("targets", "positives", "unpaid")),
            *(str(c[t]) for t in T1_TYPES),
        ]
        for name, c in r.counts.items()
    ]
    return lines + _table(header, rows) + [""]


def _main_table(r: EvalResults) -> list[str]:
    header = [
        "Model",
        "val AUPRC",
        "test AUPRC",
        "test ROC-AUC",
        f"test recall@{BUDGET_LABEL}/month",
    ]
    keys = ("val_auprc", "test_auprc", "test_roc_auc", "test_recall")
    rows = [[m, *(_mean_sd(r.metrics[m][k]) for k in keys)] for m in (*MODELS, *r.arms)]
    lines = ["## Main results", "", MAIN_INTRO, ""]
    lines += _table(header, rows)
    lines += [
        "",
        f"Base rate (test): {_num(r.base_rate)}. Recall ceiling at {BUDGET_LABEL} per month: "
        f"{_num(r.ceiling)}.",
        "",
    ]
    return lines


def _per_type(r: EvalResults) -> list[str]:
    header = ["Type", *MODELS, "Ceiling"]
    rows = [
        [t, *(_num(r.type_recall[m][t]) for m in MODELS), _num(r.type_ceiling[t])] for t in T1_TYPES
    ]
    lines = [
        f"## Per-type recall at {BUDGET_LABEL} per month (test)",
        "",
        "All types share one budget per month, so a type's recall shows how many of its positives "
        "rank inside that shared budget, not whether the model can detect the type; the per-type "
        "ceiling assumes the whole budget goes to that type, and the overall ceiling is "
        f"{_num(r.ceiling)}.",
        "",
    ]
    return lines + _table(header, rows) + [""]


def _comparison(r: EvalResults) -> list[str]:
    return [
        "## GNN vs GBDT",
        "",
        f"Test AUPRC difference (GNN minus GBDT, mean over seeds): {_num(r.bootstrap_diff)}, "
        f"{CI_LEVEL:.0%} CI [{_num(r.bootstrap_low)}, {_num(r.bootstrap_high)}] "
        f"from {r.bootstrap_samples} paired bootstrap resamples of the test transactions "
        "(the same transactions are drawn for both models).",
        "",
        VERDICT_SENTENCES[r.verdict],
        "",
    ]


def _production(r: EvalResults) -> list[str]:
    val = r.production_val
    n_train = r.counts["train"]["targets"]
    n_all = sum(c["targets"] for c in r.counts.values())
    return [
        "## Production model",
        "",
        f"{r.production}, the model `python -m rdl_engine.train` stores: the higher validation "
        f"AUPRC at seed {r.production_seed} ({B1} {_num(val[B1])}, {B2} {_num(val[B2])}); "
        f"a tie goes to {B1}.",
        "",
        "It is fitted on the train window and then scores every transaction, so the stored "
        f"scores of the {n_train} train-window transactions ({n_train / n_all:.0%} of {n_all}) "
        "are in-sample predictions. Only the test window's scores are fully held out; the "
        "validation window chose the model.",
        "",
    ]


def _leak(r: EvalResults) -> list[str]:
    header = ["Target", "AUPRC", "Base rate", "Ratio", "Result"]
    rows = []
    for kind in (*T1_TYPES, UNION):
        entry = r.leak[kind]
        if entry is None:
            rows.append([kind, *[NOT_CHECKED] * 4])
            continue
        auprc, base = entry
        ratio = auprc / base
        rows.append(
            [
                kind,
                _num(auprc),
                _num(base),
                _num(ratio),
                "no leak" if ratio <= MAX_LEAK_RATIO else "leak",
            ]
        )
    lines = [
        "## Leak check",
        "",
        "A decision tree sees only the invoice-number format and the transaction id and is "
        "scored out of fold, grouped by invoice month. A ratio of AUPRC to base rate of "
        f"{MAX_LEAK_RATIO} or less means no leak.",
        LEAK_SCOPE,
        "",
    ]
    return lines + _table(header, rows) + [""]


def _runtime(r: EvalResults) -> list[str]:
    lines = ["## Runtime and hardware", ""]
    lines += [f"- {stage}: {seconds:.1f} s" for stage, seconds in r.runtime.items()]
    lines += [f"- {key}: {value}" for key, value in r.hardware.items()]
    return lines + [""]


def render(results: EvalResults) -> str:
    """Render the evaluation results as markdown; a pure function of the results."""
    seeds = ["## Seeds", "", ", ".join(str(s) for s in results.seeds), ""]
    sections = [
        ["# Anomaly model evaluation", ""],
        _setup(results),
        _main_table(results),
        _per_type(results),
        *arm_sections(results),
        _comparison(results),
        _production(results),
        _leak(results),
        _runtime(results),
        seeds,
    ]
    return "\n".join(line for section in sections for line in section)
