"""The benchmark's written comparison (comparison.md) and its two charts (latency, accuracy)."""

import math
import os
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from evaluation.benchmark.metrics import latency_percentiles

SYSTEMS = ("system", "baseline")
CATEGORIES = ("numeric", "text", "sql", "anomaly")
SYSTEM_LABELS = {"system": "System (POST /ask)", "baseline": "Baseline (search + LLM)"}
TARGET_LABELS = {"mock": "mock server", "real": "real system"}
SETTING_VARIABLES = (
    ("Strong model", "SF_LLM_STRONG_MODEL"),
    ("Fast model", "SF_LLM_FAST_MODEL"),
    ("LLM provider", "SF_LLM_PROVIDER"),
)
# Decimals of the numbers in comparison.md and above the chart bars.
RATE_DIGITS = 2
F1_DIGITS = 3
LATENCY_DIGITS = 1
SCORE_BAR_DIGITS = 2
UNSET = "default"
NOT_APPLICABLE = "n/a"
CHART_SIZE_INCHES = (7.0, 4.5)
CHART_DPI = 100
BAR_WIDTH = 0.38
SCORE_RANGE = (0, 1)
LEGEND_ANCHOR = (0.5, -0.14)  # below the x-axis label, clear of the bars
MOCK_NOTE = (
    "The system answers come from the mock server, which picks a canned reply by keyword, "
    "so these numbers test the benchmark itself and say nothing about answer quality."
)
STUB_NOTE = (
    "SF_LLM_PROVIDER is stub: no baseline answer comes from a language model, so the baseline "
    "scores, errors and latency say nothing about its quality or speed."
)
NOTES = (
    "The baseline has no database access, so it cannot answer the sql and anomaly questions; "
    "it runs on them anyway, and those rows count in its error count and latency.",
    "Latency covers every row, errors included: the whole POST for the system, the search plus "
    "the LLM call for the baseline.",
    "A row with an error has an empty answer, numeric match 0 and token F1 0.0.",
)

Row = dict[str, str]


@dataclass(frozen=True)
class Summary:
    numeric_rate: float | None
    text_f1: float | None
    p50_ms: float
    p95_ms: float
    errors: int


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _rate(rows: Sequence[Row]) -> float | None:
    return _mean([float(r["numeric_match"]) for r in rows if r["category"] == "numeric"])


def _f1(rows: Sequence[Row], category: str) -> float | None:
    return _mean([float(r["token_f1"]) for r in rows if r["category"] == category])


def summarize(rows: Sequence[Row], system_name: str) -> Summary:
    """The headline numbers of one system."""
    mine = [row for row in rows if row["system_name"] == system_name]
    p50, p95 = latency_percentiles([float(row["latency_ms"]) for row in mine])
    errors = sum(1 for row in mine if row["error"])
    return Summary(_rate(mine), _f1(mine, "text"), p50, p95, errors)


def _fmt(value: float | None, digits: int) -> str:
    return NOT_APPLICABLE if value is None else f"{value:.{digits}f}"


def _header(rows: Sequence[Row], target: str, run_date: date) -> list[str]:
    counts = {c: sum(1 for r in rows if r["category"] == c) // len(SYSTEMS) for c in CATEGORIES}
    count_text = ", ".join(f"{n} {c}" for c, n in counts.items())
    lines = ["# Benchmark: full system against plain RAG", ""]
    lines.append(f"- Target: {TARGET_LABELS[target]}")
    lines.append(f"- Run date: {run_date.isoformat()}")
    for label, variable in SETTING_VARIABLES:
        lines.append(f"- {label} ({variable}): {os.environ.get(variable) or UNSET}")
    lines.append(f"- Questions: {sum(counts.values())} ({count_text})")
    return lines


def _overall_table(summaries: dict[str, Summary]) -> list[str]:
    system, baseline = summaries["system"], summaries["baseline"]
    measures = (
        (
            "Numeric match rate (numeric rows)",
            system.numeric_rate,
            baseline.numeric_rate,
            RATE_DIGITS,
        ),
        ("Mean token F1 (text rows)", system.text_f1, baseline.text_f1, F1_DIGITS),
        ("Latency p50 (ms)", system.p50_ms, baseline.p50_ms, LATENCY_DIGITS),
        ("Latency p95 (ms)", system.p95_ms, baseline.p95_ms, LATENCY_DIGITS),
    )
    lines = ["| Measure | System | Baseline |", "|---|---|---|"]
    for name, mine, theirs, digits in measures:
        lines.append(f"| {name} | {_fmt(mine, digits)} | {_fmt(theirs, digits)} |")
    lines.append(f"| Errors | {system.errors} | {baseline.errors} |")
    return lines


def _category_table(rows: Sequence[Row]) -> list[str]:
    lines = [
        "| Category | Questions | System mean token F1 | Baseline mean token F1 "
        "| System numeric match rate | Baseline numeric match rate |",
        "|---|---|---|---|---|---|",
    ]
    for category in CATEGORIES:
        by_system = {
            s: [r for r in rows if r["category"] == category and r["system_name"] == s]
            for s in SYSTEMS
        }
        if not by_system["system"]:
            continue
        f1s = [_fmt(_f1(by_system[s], category), F1_DIGITS) for s in SYSTEMS]
        rates = [_fmt(_rate(by_system[s]), RATE_DIGITS) for s in SYSTEMS]
        cells = [category, str(len(by_system["system"])), *f1s, *rates]
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def render_comparison(rows: Sequence[Row], target: str, run_date: date) -> str:
    summaries = {name: summarize(rows, name) for name in SYSTEMS}
    lines = _header(rows, target, run_date)
    if target == "mock":
        lines += ["", MOCK_NOTE]
    if os.environ.get("SF_LLM_PROVIDER") == "stub":
        lines += ["", STUB_NOTE]
    lines += ["", "## System against baseline", "", *_overall_table(summaries)]
    lines += ["", "## Per category", "", *_category_table(rows)]
    lines += ["", "## Notes", "", *(f"- {note}" for note in NOTES)]
    lines += ["", "Charts: [latency](latency.png), [accuracy](accuracy.png)."]
    return "\n".join(lines) + "\n"


@dataclass(frozen=True)
class Chart:
    title: str
    x_label: str
    y_label: str
    groups: tuple[str, ...]
    digits: int  # decimals of the value written above each bar
    y_range: tuple[float, float] | None = None  # None fits the axis to the bars


def _bar_chart(path: Path, chart: Chart, bars: dict[str, list[float]]) -> None:
    """Grouped bars, one group per measure and one bar per system; a missing value is not drawn."""
    figure = Figure(figsize=CHART_SIZE_INCHES, dpi=CHART_DPI, layout="constrained")
    FigureCanvasAgg(figure)
    axes = figure.add_subplot()
    positions = np.arange(len(chart.groups))
    for offset, system_name in enumerate(SYSTEMS):
        shift = (offset - (len(SYSTEMS) - 1) / 2) * BAR_WIDTH
        label = SYSTEM_LABELS[system_name]
        drawn = axes.bar(positions + shift, bars[system_name], BAR_WIDTH, label=label)
        axes.bar_label(drawn, fmt=f"%.{chart.digits}f")
    axes.set_xticks(positions, chart.groups)
    axes.set_title(chart.title)
    axes.set_xlabel(chart.x_label)
    axes.set_ylabel(chart.y_label)
    if chart.y_range is not None:
        axes.set_ylim(chart.y_range)
    axes.legend(loc="upper center", bbox_to_anchor=LEGEND_ANCHOR, ncols=len(SYSTEMS))
    figure.savefig(path, format="png")


LATENCY_CHART = Chart(
    "Latency per question",
    "Percentile",
    "Latency in milliseconds",
    ("p50 (median)", "p95"),
    digits=LATENCY_DIGITS,
)
ACCURACY_CHART = Chart(
    "Answer accuracy",
    "Measure",
    "Score from 0 to 1",
    ("Numeric match rate", "Mean token F1 on text questions"),
    digits=SCORE_BAR_DIGITS,
    y_range=SCORE_RANGE,
)


def _value(value: float | None) -> float:
    return math.nan if value is None else value


def write_charts(summaries: dict[str, Summary], out_dir: Path) -> None:
    latency = {s: [summaries[s].p50_ms, summaries[s].p95_ms] for s in SYSTEMS}
    _bar_chart(out_dir / "latency.png", LATENCY_CHART, latency)
    accuracy = {
        s: [_value(summaries[s].numeric_rate), _value(summaries[s].text_f1)] for s in SYSTEMS
    }
    _bar_chart(out_dir / "accuracy.png", ACCURACY_CHART, accuracy)


def write_report(rows: Sequence[Row], out_dir: Path, *, target: str, run_date: date) -> None:
    """comparison.md, latency.png and accuracy.png in out_dir."""
    text = render_comparison(rows, target, run_date)
    path = out_dir / "comparison.md"
    # A setting may hold a lone surrogate, which UTF-8 cannot encode; it is written as its escape.
    path.write_text(text, encoding="utf-8", errors="backslashreplace", newline="\n")
    write_charts({name: summarize(rows, name) for name in SYSTEMS}, out_dir)
