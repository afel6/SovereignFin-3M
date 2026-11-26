"""Scores the benchmark runs and writes results.csv, results.md and the charts."""

from __future__ import annotations

import csv
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from pathlib import Path

from evaluation.core import metrics
from evaluation.core import questions as qmod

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
)
TARGET_NUMERIC_MATCH = 0.6
TARGET_P95_S = 15.0
ARM_SYSTEM = "system"
ARM_BASELINE = "baseline"
ARM_ORDER = (ARM_SYSTEM, ARM_BASELINE)
OUTCOMES = ("answered", "not_found", "refused", "clarify", "error")
ID_SEPARATOR = ";"
MS_PER_S = 1000.0
RESULTS_CSV = "results.csv"
RESULTS_MD = "results.md"
NOTES_MD = "notes.md"
RATE_LIMITED = "rate_limited"
BAD_NUMBER = "A number in runs.csv cannot be read: check the file."
NAN = math.nan


@dataclass(frozen=True)
class Scored:
    """One latest run row with its scores."""

    id: str
    kind: str
    arm: str
    question: str
    gold_answer: str
    gold_number: float | None
    outcome: str
    error: str
    answer: str
    cited_ids: tuple[str, ...]
    latency_ms: int
    latency_excl_429_ms: int
    numeric_match: bool | None
    numeric_match_scale_blind: bool | None
    token_f1: float
    citation_present: bool
    citation_correct: bool
    answered_wrong: bool | None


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


def _int(row: Mapping[str, str], key: str) -> int:
    try:
        return int(float(row.get(key, "") or 0))
    except (ValueError, OverflowError) as error:
        raise ValueError(BAD_NUMBER) from error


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


def score(question: qmod.Question, row: Mapping[str, str]) -> Scored:
    """Score one run row against its question."""
    answered = row["outcome"] == "answered"
    answer = row["answer"]
    cited = tuple(c for c in row["cited_ids"].split(ID_SEPARATOR) if c)
    gold = question.gold_number
    blind_gold = (
        qmod.gold_number(question.gold_answer, scale=False) if question.kind == "tenk" else gold
    )
    matched = None if gold is None else answered and metrics.numeric_match(answer, gold)
    blind = (
        None
        if blind_gold is None
        else answered and metrics.numeric_match(answer, blind_gold, scale=False)
    )
    latency, backoff = _int(row, "latency_ms"), _int(row, "backoff_429_ms")
    return Scored(
        id=question.id,
        kind=question.kind,
        arm=row["arm"],
        question=question.question,
        gold_answer=question.gold_answer,
        gold_number=gold,
        outcome=row["outcome"],
        error=row["error"],
        answer=answer,
        cited_ids=cited,
        latency_ms=latency,
        latency_excl_429_ms=latency - backoff,
        numeric_match=matched,
        numeric_match_scale_blind=blind,
        token_f1=metrics.token_f1(answer if answered else "", question.gold_answer),
        citation_present=bool(cited),
        citation_correct=bool(set(cited) & set(question.gold_ids)),
        answered_wrong=None if matched is None else answered and not matched,
    )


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


def bootstrap_numeric(scored: Sequence[Scored]) -> metrics.Bootstrap:
    """Paired bootstrap of numeric match (system minus baseline) on 10-K numeric rows.

    Every question with a system row and a baseline row is a pair; an errored ask is a miss,
    as in the match rates."""
    by_key = {(r.id, r.arm): r for r in scored if r.kind == "tenk" and r.numeric_match is not None}
    ids = sorted(
        i
        for i in {k[0] for k in by_key}
        if (i, ARM_SYSTEM) in by_key and (i, ARM_BASELINE) in by_key
    )
    return metrics.paired_bootstrap(
        [bool(by_key[(i, ARM_SYSTEM)].numeric_match) for i in ids],
        [bool(by_key[(i, ARM_BASELINE)].numeric_match) for i in ids],
    )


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
    notes_path = out_dir / NOTES_MD
    notes = notes_path.read_text(encoding="utf-8") if notes_path.is_file() else ""
    md_path.write_text(
        report_md.render(questions, runs, scored, summaries, notes), encoding="utf-8", newline="\n"
    )
    return [csv_path, md_path, *charts.draw(summaries, scored, out_dir)]
