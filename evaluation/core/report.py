"""Scores the benchmark runs and writes results.csv, results.md and the charts."""

from __future__ import annotations

import csv
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from pathlib import Path

from evaluation.core import metrics
from evaluation.core import questions as qmod
from evaluation.core.scoring import Scored, score

RESULT_COLUMNS = (
    "id",
    "kind",
    "arm",
    "question",
    "gold_answer",
    "gold_number",
    "outcome",
    "error",
    "answer",
    "cited_ids",
    "latency_ms",
    "latency_excl_429_ms",
    "numeric_match",
    "numeric_match_scale_blind",
    "token_f1",
    "citation_present",
    "citation_correct",
    "answered_wrong",
    "lenient_match",
    "hedged",
    "cited_gold",
    "cited_n",
    "part_b_match",
    "part_b_cited",
    "overall",
    "list_precision",
    "list_recall",
    "total_correct",
    "route",
    "warnings",
)
TARGET_NUMERIC_MATCH = 0.6
TARGET_P95_S = 15.0
ARM_SYSTEM = "system"
ARM_BASELINE = "baseline"
ARM_ORDER = (ARM_SYSTEM, ARM_BASELINE, "system_guard_off", "system_dense")
OUTCOMES = ("answered", "not_found", "refused", "clarify", "error")
ID_SEPARATOR = ";"
MS_PER_S = 1000.0
RESULTS_CSV = "results.csv"
RESULTS_MD = "results.md"
NAN = math.nan


@dataclass(frozen=True)
class GroupSummary:
    """Counts, rates and latency percentiles for one (kind, arm) group."""

    kind: str
    arm: str
    n: int
    answered: int
    not_found: int
    refused: int
    clarify: int
    error: int
    numeric_n: int
    numeric_match_rate: float
    scale_blind_rate: float
    f1_text: float
    f1_all: float
    citation_present_rate: float
    citation_correct_rate: float
    not_found_rate: float
    wrong_n: int
    wrong_rate_numeric: float
    wrong_rate_answered: float
    p50_ms: float
    p95_ms: float
    p95_excl_429_ms: float
    lenient_n: int
    lenient_match_rate: float
    hedged_n: int
    citation_precision: float
    list_n: int
    list_precision: float
    list_recall: float
    total_correct_n: int


@dataclass(frozen=True)
class TwoSourceSummary:
    """Two-source results for one arm."""

    arm: str
    n: int
    part_a_right: int
    part_a_cited: int
    part_b_right: int
    part_b_cited: int
    both_right: int
    overall: int
    p50_ms: float
    p95_ms: float


@dataclass(frozen=True)
class Comparison:
    """Paired comparison of two arms on one metric."""

    metric: str
    arm_a: str
    arm_b: str
    boot: metrics.Bootstrap
    only_a: int
    only_b: int
    p_value: float


def latest(
    runs: Sequence[Mapping[str, str]], ids: frozenset[str] | None = None
) -> dict[tuple[str, str], dict[str, str]]:
    """Return the last run row per (id, arm); ids outside `ids` (when given) are ignored."""
    out: dict[tuple[str, str], dict[str, str]] = {}
    for row in runs:
        if ids is None or row["id"] in ids:
            out[(row["id"], row["arm"])] = dict(row)
    return out


def _rate(hits: int, total: int) -> float:
    return hits / total if total else NAN


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else NAN


def score_all(
    questions: Sequence[qmod.Question], runs: Sequence[Mapping[str, str]]
) -> list[Scored]:
    """Score the latest row of every (question, arm), in question order then arm order."""
    rows = latest(runs, frozenset(q.id for q in questions))
    return [
        score(q, rows[(q.id, arm)]) for q in questions for arm in ARM_ORDER if (q.id, arm) in rows
    ]


def _summary(kind: str, arm: str, rows: Sequence[Scored]) -> GroupSummary:
    numeric = [r for r in rows if r.numeric_match is not None]
    blind = [r for r in rows if r.numeric_match_scale_blind is not None]
    lenient = [r for r in rows if r.lenient_match is not None]
    lists = [r for r in rows if r.total_correct is not None]
    wrong = sum(1 for r in numeric if r.answered_wrong)
    p50, p95 = metrics.latency_percentiles([r.latency_ms for r in rows])
    _, p95_excl = metrics.latency_percentiles([r.latency_excl_429_ms for r in rows])
    count = {o: sum(1 for r in rows if r.outcome == o) for o in OUTCOMES}
    return GroupSummary(
        kind=kind,
        arm=arm,
        n=len(rows),
        answered=count["answered"],
        not_found=count["not_found"],
        refused=count["refused"],
        clarify=count["clarify"],
        error=count["error"],
        numeric_n=len(numeric),
        numeric_match_rate=_rate(sum(1 for r in numeric if r.numeric_match), len(numeric)),
        scale_blind_rate=_rate(sum(1 for r in blind if r.numeric_match_scale_blind), len(blind)),
        f1_text=_mean([r.token_f1 for r in rows if r.gold_number is None]),
        f1_all=_mean([r.token_f1 for r in rows]),
        citation_present_rate=_rate(sum(1 for r in rows if r.citation_present), len(rows)),
        citation_correct_rate=_rate(sum(1 for r in rows if r.citation_correct), len(rows)),
        not_found_rate=_rate(count["not_found"], len(rows)),
        wrong_n=wrong,
        wrong_rate_numeric=_rate(wrong, len(numeric)),
        wrong_rate_answered=_rate(wrong, sum(1 for r in numeric if r.outcome == "answered")),
        p50_ms=p50,
        p95_ms=p95,
        p95_excl_429_ms=p95_excl,
        lenient_n=len(lenient),
        lenient_match_rate=_rate(sum(1 for r in lenient if r.lenient_match), len(lenient)),
        hedged_n=sum(1 for r in rows if r.hedged),
        citation_precision=_rate(sum(r.cited_gold for r in rows), sum(r.cited_n for r in rows)),
        list_n=len(lists),
        list_precision=_mean([r.list_precision for r in lists if r.list_precision is not None]),
        list_recall=_mean([r.list_recall for r in lists if r.list_recall is not None]),
        total_correct_n=sum(1 for r in lists if r.total_correct),
    )


def summarize(scored: Sequence[Scored]) -> list[GroupSummary]:
    """One summary per (kind, arm) that has rows, kinds in KINDS order, system before baseline."""
    out = []
    for kind in qmod.KINDS:
        for arm in ARM_ORDER:
            rows = [r for r in scored if r.kind == kind and r.arm == arm]
            if rows:
                out.append(_summary(kind, arm, rows))
    return out


COMPARE_NUMERIC = "numeric_match"
COMPARE_CITATION = "citation_correct"


def compare(scored: Sequence[Scored], arm_a: str, arm_b: str, metric: str) -> Comparison:
    """Paired comparison of two arms over the 10-K questions that have a row in both.

    An errored ask is a miss, as in the match rates."""
    by_key = {(r.id, r.arm): r for r in scored if r.kind == "tenk"}
    ids = sorted(i for i, arm in by_key if arm == arm_a and (i, arm_b) in by_key)
    if metric == COMPARE_NUMERIC:
        ids = [i for i in ids if by_key[(i, arm_a)].numeric_match is not None]
        ids = [i for i in ids if by_key[(i, arm_b)].numeric_match is not None]
    a = [bool(getattr(by_key[(i, arm_a)], metric)) for i in ids]
    b = [bool(getattr(by_key[(i, arm_b)], metric)) for i in ids]
    only_a = sum(1 for x, y in zip(a, b, strict=True) if x and not y)
    only_b = sum(1 for x, y in zip(a, b, strict=True) if y and not x)
    return Comparison(
        metric=metric,
        arm_a=arm_a,
        arm_b=arm_b,
        boot=metrics.paired_bootstrap(a, b),
        only_a=only_a,
        only_b=only_b,
        p_value=metrics.mcnemar_exact(only_a, only_b),
    )


def bootstrap_numeric(scored: Sequence[Scored]) -> metrics.Bootstrap:
    """Paired bootstrap of numeric match (system minus baseline) on 10-K numeric rows."""
    return compare(scored, ARM_SYSTEM, ARM_BASELINE, COMPARE_NUMERIC).boot


def summarize_two_source(scored: Sequence[Scored]) -> list[TwoSourceSummary]:
    """One summary per arm that has two-source rows, arms in ARM_ORDER."""
    out = []
    for arm in ARM_ORDER:
        rows = [r for r in scored if r.kind == "two_source" and r.arm == arm]
        if rows:
            p50, p95 = metrics.latency_percentiles([r.latency_ms for r in rows])
            out.append(
                TwoSourceSummary(
                    arm=arm,
                    n=len(rows),
                    part_a_right=sum(1 for r in rows if r.numeric_match),
                    part_a_cited=sum(1 for r in rows if r.citation_correct),
                    part_b_right=sum(1 for r in rows if r.part_b_match),
                    part_b_cited=sum(1 for r in rows if r.part_b_cited),
                    both_right=sum(1 for r in rows if r.numeric_match and r.part_b_match),
                    overall=sum(1 for r in rows if r.overall),
                    p50_ms=p50,
                    p95_ms=p95,
                )
            )
    return out


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, tuple):
        return ID_SEPARATOR.join(value)
    return repr(value) if isinstance(value, float) else str(value)


def write_results_csv(scored: Sequence[Scored], path: Path) -> None:
    """Write the scored rows as results.csv."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(RESULT_COLUMNS)
        for row in scored:
            writer.writerow([_cell(getattr(row, f.name)) for f in fields(row)])


def p95_system_s(scored: Sequence[Scored]) -> float:
    """p95 latency in seconds of every system row, excluding 429 backoff."""
    values = [r.latency_excl_429_ms for r in scored if r.arm == ARM_SYSTEM]
    return metrics.latency_percentiles(values)[1] / MS_PER_S


def write_report(questions: Sequence[qmod.Question], runs_path: Path, out_dir: Path) -> list[Path]:
    """Write results.csv, results.md and the three charts into out_dir; return the paths."""
    from evaluation.core import charts, report_md, runner

    runs = runner.read_runs(runs_path)
    scored = score_all(questions, runs)
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path, md_path = out_dir / RESULTS_CSV, out_dir / RESULTS_MD
    write_results_csv(scored, csv_path)
    summaries = summarize(scored)
    md_path.write_text(
        report_md.render(questions, runs, scored, summaries), encoding="utf-8", newline="\n"
    )
    return [csv_path, md_path, *charts.draw(summaries, scored, out_dir)]
