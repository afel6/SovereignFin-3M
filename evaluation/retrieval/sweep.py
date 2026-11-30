"""Retrieval tuning sweep: fallback threshold, rankers and query instruction on a split."""

import argparse
import csv
import math
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from evaluation.retrieval import intervals
from evaluation.retrieval.__main__ import (
    DEFAULT_SPLITS,
    REPORT_UNWRITABLE,
    ROWS_UNWRITABLE,
    missing_input,
    rank_rows,
    read_queries,
    relevant_sets,
    row_scores,
)
from evaluation.retrieval.pacing import paced, parse_pace
from evaluation.retrieval.rows import RankRow, read_rows, recall_from_ranks, write_rows
from rag_engine import api, embedding
from rag_engine.store import RetrievalError

ROWS_TEMPLATE = "evaluation/retrieval/rows_{split}_sweep.csv"
SCORES_TEMPLATE = "evaluation/retrieval/dense_top_{split}.csv"
REPORT_TEMPLATE = "evaluation/retrieval/sweep_{split}.md"
SHIPPED_THRESHOLD = api.MIN_FILTERED_DENSE_SCORE
THRESHOLD_TEXT = f"{SHIPPED_THRESHOLD:.2f}"
GRID = (0.50, 0.60, SHIPPED_THRESHOLD, 0.70, 0.75)
BGE_INSTRUCTION = "Represent this sentence for searching relevant passages: "
RECALL_K = 5
RIGHT_PERCENTILES = (1, 5, 10, 50)
WRONG_PERCENTILES = (50, 90, 95, 99)
SCORES_HEADER = ("row_id", "ticker", "right_top", "wrong_ticker", "wrong_top")
MODES = (
    "hybrid",
    "dense",
    "bm25",
    "nofallback_right",
    "nofallback_wrong",
    "unfiltered",
    "instruction_nofallback",
)
REPORT_MODES = ("hybrid", "dense", "bm25", "nofallback_right", "instruction_nofallback")
LABELS = {
    "hybrid": ("hybrid (RRF)", f"threshold {THRESHOLD_TEXT} (shipped)"),
    "dense": ("dense", f"threshold {THRESHOLD_TEXT}"),
    "bm25": ("BM25", f"threshold {THRESHOLD_TEXT}"),
    "nofallback_right": ("hybrid (RRF)", "no fallback, no instruction"),
    "instruction_nofallback": ("hybrid (RRF)", "no fallback, BGE query instruction"),
}
SCORES_UNWRITABLE = (
    "The scores file cannot be written: choose a --scores file in a writable folder."
)
SCORES_UNREADABLE = "A scores file cannot be read: check the --scores file."
ROWS_INCOMPLETE = "The rows file lacks the rows of a mode or query the report needs: run the sweep."
SCORES_UNMATCHED = "The scores file names a query that is missing from the rows file."
INTRO = (
    "This repeats on the {split} split the tuning that chose the shipped settings on "
    "2026-11-25 (fallback threshold {threshold}, no query instruction). The ranker comparison "
    "was added on 2026-11-26, after the test-split numbers were known, and chose nothing. "
    "Fusing dense and BM25 results with RRF was a design choice that was never swept on data, "
    "so the ranker comparisons are the only data on it. Only queries of the {split} split were "
    "used."
)
ROTATION = (
    "The wrong ticker of a query is the next ticker in alphabetical order among the tickers of "
    "the cleaned dataset, the last wrapping to the first. At a threshold, a query keeps the "
    "filtered ranks when its best dense cosine inside the filter is at least the threshold "
    "and otherwise uses the unfiltered ranks; a query with no filtered result falls back."
)
# What the 2026-11-25 dev tuning recorded, quoted beside today's dev tables.
DEV_RECORD = (
    "Recorded by the 2026-11-25 tuning on the dev split, whose wrong-ticker rotation was not "
    "recorded: at thresholds 0.50/0.60/0.65/0.70/0.75 a right-ticker fallback of "
    "0.000/0.000/0.002/0.021/0.101, a wrong-ticker fallback of 0.011/0.197/0.431/0.719/0.907 and "
    "Recall@5 0.929/0.929/0.927/0.919/0.902; best dense cosine p1/p5/p10/p50 "
    "0.678/0.729/0.750/0.838 (right ticker) and p50/p90/p95/p99 0.663/0.747/0.776/0.823 (wrong "
    "ticker); with no fallback, without and with the BGE query instruction, Recall@1 0.763 and "
    "0.751, Recall@5 0.929 and 0.927, MRR@10 0.839 and 0.830."
)


@dataclass(frozen=True)
class ScoreRow:
    """The best dense cosine of one query inside its own and inside a wrong ticker filter."""

    row_id: str
    ticker: str
    right_top: float
    wrong_ticker: str
    wrong_top: float


@contextmanager
def patched(min_score: float, instruction: str | None = None) -> Iterator[None]:
    """Set the fallback threshold (and optionally the query instruction); restore on exit."""
    saved = (api.MIN_FILTERED_DENSE_SCORE, embedding.QUERY_INSTRUCTION)
    api.MIN_FILTERED_DENSE_SCORE = min_score
    if instruction is not None:
        embedding.QUERY_INSTRUCTION = instruction
    try:
        yield
    finally:
        api.MIN_FILTERED_DENSE_SCORE, embedding.QUERY_INSTRUCTION = saved


def rotate(tickers: list[str], ticker: str) -> str:
    """The next ticker of the sorted list, the last wrapping to the first."""
    return tickers[(tickers.index(ticker) + 1) % len(tickers)]


def top_scores(queries: pd.DataFrame, tickers: pd.Series) -> list[float]:
    """Best dense cosine of each question inside its ticker filter (nan when no result).

    dense_search answers an empty filter with an unfiltered passage of another ticker, so only a
    passage of the filter's ticker gives a score.
    """
    tops = []
    for question, ticker in zip(queries["question"], tickers, strict=True):
        found = api.dense_search(str(question), [str(ticker)], k=1)
        inside = found and found[0].ticker == str(ticker)
        tops.append(found[0].score if inside else math.nan)
    return tops


def run_passes(
    queries: pd.DataFrame, relevant: dict[str, set[str]], tickers: list[str]
) -> tuple[list[RankRow], list[ScoreRow]]:
    """Run the three passes; return the rank rows in MODES order and the dense top scores."""
    wrong = queries["ticker"].astype(str).map(lambda t: rotate(tickers, t))
    wrong_queries = queries.assign(ticker=wrong)
    found = {
        "hybrid": row_scores(queries, relevant, True, api.search),
        "dense": row_scores(queries, relevant, True, api.dense_search),
        "bm25": row_scores(queries, relevant, True, api.sparse_search),
    }
    with patched(-math.inf):
        found["nofallback_right"] = row_scores(queries, relevant, True, api.search)
        right_top = top_scores(queries, queries["ticker"])
        found["nofallback_wrong"] = row_scores(wrong_queries, relevant, True, api.search)
        wrong_top = top_scores(queries, wrong)
        found["unfiltered"] = row_scores(queries, relevant, False, api.search)
    with patched(-math.inf, BGE_INSTRUCTION):
        found["instruction_nofallback"] = row_scores(queries, relevant, True, api.search)
    rows = [row for mode in MODES for row in rank_rows(queries, relevant, mode, found[mode])]
    ids = queries["row_id"].astype(str)
    scores = [
        ScoreRow(i, str(t), r, str(w), x)
        for i, t, r, w, x in zip(ids, queries["ticker"], right_top, wrong, wrong_top, strict=True)
    ]
    return rows, scores


def write_scores(path: Path, scores: list[ScoreRow]) -> None:
    """Write the dense top scores as a UTF-8 CSV with LF line ends."""
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(SCORES_HEADER)
        for s in scores:
            writer.writerow(
                [s.row_id, s.ticker, repr(s.right_top), s.wrong_ticker, repr(s.wrong_top)]
            )


def read_scores(path: Path) -> list[ScoreRow]:
    """Read the dense top scores file."""
    try:
        with path.open(encoding="utf-8", newline="") as handle:
            reader = csv.reader(handle)
            if tuple(next(reader, ())) != SCORES_HEADER:
                raise RetrievalError(SCORES_UNREADABLE)
            return [ScoreRow(r[0], r[1], float(r[2]), r[3], float(r[4])) for r in reader]
    except (OSError, ValueError, IndexError, csv.Error) as exc:
        raise RetrievalError(SCORES_UNREADABLE) from exc


def mean(values: list[float]) -> float:
    """Arithmetic mean of a non-empty list."""
    return sum(values) / len(values)


def threshold_cells(
    t: float, scores: list[ScoreRow], by_mode: dict[str, dict[str, RankRow]]
) -> list[str]:
    """Table cells of one threshold: both fallback shares and both Recall@5 means."""
    cells = [f"{t:.2f} (shipped)" if t == SHIPPED_THRESHOLD else f"{t:.2f}"]
    right = [not (s.right_top >= t) for s in scores]
    wrong = [not (s.wrong_top >= t) for s in scores]
    cells += [f"{mean([float(f) for f in right]):.3f}", f"{mean([float(f) for f in wrong]):.3f}"]
    for kept, top in (("nofallback_right", "right_top"), ("nofallback_wrong", "wrong_top")):
        values = []
        for s in scores:
            mode = kept if getattr(s, top) >= t else "unfiltered"
            row = by_mode[mode][s.row_id]
            values.append(recall_from_ranks(row.ranks, row.relevant, RECALL_K))
        cells.append(f"{mean(values):.3f}")
    return cells


def percentile_text(label: str, values: list[float], points: tuple[int, ...]) -> str:
    """Dense-top percentiles of finite values, as `label p1 0.123, ...`."""
    finite = np.array([v for v in values if not math.isnan(v)])
    cells = [f"p{p} {np.percentile(finite, p):.3f}" if finite.size else f"p{p} n/a" for p in points]
    return f"{label}: " + ", ".join(cells)


def render_report(
    split: str,
    rows: list[RankRow],
    scores: list[ScoreRow],
    paths: tuple[Path, Path],
) -> str:
    """Build the markdown report from the rows and the scores."""
    by_mode: dict[str, dict[str, RankRow]] = {mode: {} for mode in MODES}
    for row in rows:
        if row.mode in by_mode:
            by_mode[row.mode][row.row_id] = row
    if not scores or any(not by_mode[m] for m in MODES):
        raise RetrievalError(ROWS_INCOMPLETE)
    if any(s.row_id not in by_mode[m] for s in scores for m in MODES):
        raise RetrievalError(SCORES_UNMATCHED)
    summaries = [intervals.summarize(m, list(by_mode[m].values())) for m in REPORT_MODES]
    table = [
        "| Threshold | Right-ticker fallback | Wrong-ticker fallback | Recall@5 right ticker "
        "| Recall@5 wrong ticker |",
        "|---|---|---|---|---|",
        *("| " + " | ".join(threshold_cells(t, scores, by_mode)) + " |" for t in GRID),
    ]
    lines = [
        f"# Retrieval tuning sweep: {split} split",
        "",
        INTRO.format(split=split, threshold=THRESHOLD_TEXT),
        "",
        "## Rankers and query instruction",
        "",
        *intervals.render(summaries, LABELS),
        "",
        "## Fallback threshold",
        "",
        *table,
        "",
        percentile_text(
            "Dense top cosine, right ticker", [s.right_top for s in scores], RIGHT_PERCENTILES
        )
        + ". "
        + percentile_text("wrong ticker", [s.wrong_top for s in scores], WRONG_PERCENTILES)
        + ".",
        "",
        ROTATION,
        "",
        *([DEV_RECORD, ""] if split == "dev" else []),
        f"Rows: {paths[0].as_posix()}; dense top cosines: {paths[1].as_posix()}.",
        "",
    ]
    return "\n".join(lines)


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse the command line."""
    parser = argparse.ArgumentParser(prog="python -m evaluation.retrieval.sweep")
    parser.add_argument("--cleaned", default=str(api.DEFAULT_CLEANED))
    parser.add_argument("--splits", default=DEFAULT_SPLITS)
    parser.add_argument("--split", choices=["dev", "test"], default="dev")
    parser.add_argument("--rows", default=None)
    parser.add_argument("--scores", default=None)
    parser.add_argument("--out", default=None)
    parser.add_argument("--pace", default="0")
    parser.add_argument("--report-only", action="store_true")
    return parser.parse_args(argv)


def run(args: argparse.Namespace, pace: float, rows_path: Path, scores_path: Path) -> None:
    """Search the split's queries in every mode and write the rows and scores files."""
    cleaned, queries = read_queries(args)
    tickers = sorted({str(t) for t in cleaned["ticker"]})
    relevant = relevant_sets(cleaned)
    with paced(pace):
        rows, scores = run_passes(queries, relevant, tickers)
    try:
        rows_path.parent.mkdir(parents=True, exist_ok=True)
        write_rows(rows_path, args.split, rows)
    except OSError as exc:
        raise RetrievalError(ROWS_UNWRITABLE) from exc
    try:
        scores_path.parent.mkdir(parents=True, exist_ok=True)
        write_scores(scores_path, scores)
    except OSError as exc:
        raise RetrievalError(SCORES_UNWRITABLE) from exc


def report(args: argparse.Namespace, rows_path: Path, scores_path: Path, out: Path) -> None:
    """Render the report from the rows and scores files and write it."""
    try:
        rows = read_rows(rows_path)
    except (OSError, ValueError) as exc:
        raise RetrievalError(str(exc)) from exc
    text = render_report(args.split, rows, read_scores(scores_path), (rows_path, scores_path))
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8", newline="\n")
    except OSError as exc:
        raise RetrievalError(REPORT_UNWRITABLE) from exc


def main(argv: list[str] | None = None) -> int:
    """Run the sweep (unless --report-only) and write the report."""
    args = parse_args(argv)
    try:
        pace = parse_pace(args.pace)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    rows_path = Path(args.rows or ROWS_TEMPLATE.format(split=args.split))
    scores_path = Path(args.scores or SCORES_TEMPLATE.format(split=args.split))
    out = Path(args.out or REPORT_TEMPLATE.format(split=args.split))
    missing = None if args.report_only else missing_input(args)
    if missing:
        print(missing, file=sys.stderr)
        return 1
    try:
        if not args.report_only:
            run(args, pace, rows_path, scores_path)
        report(args, rows_path, scores_path, out)
    except RetrievalError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"Sweep report written to {out.as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
