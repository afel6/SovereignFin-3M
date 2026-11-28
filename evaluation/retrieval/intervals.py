"""Bootstrap intervals for per-query retrieval metrics, and paired differences between modes."""

import argparse
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from evaluation.core.metrics import BOOTSTRAP_RESAMPLES, BOOTSTRAP_SEED, CI_PERCENTILES
from evaluation.retrieval.__main__ import REPORT_UNWRITABLE
from evaluation.retrieval.rows import RankRow, read_rows, row_metrics
from rag_engine import api

REPORT_TEMPLATE = "evaluation/retrieval/intervals_{split}.md"
CHUNK = 500
METRIC_NAMES = ("Recall@1", "Recall@5", "Recall@10", "MRR@10")
HEADER = "| Ranker | Setting | Queries | " + " | ".join(METRIC_NAMES) + " |"
SEPARATOR = "|---|---|---|---|---|---|---|"
HYBRID = "hybrid (RRF)"
SETTINGS = {
    "oracle": "dataset ticker filter, every query (upper bound)",
    "on": "ticker filter on (questions naming the company)",
    "off": "ticker filter off (the same questions)",
}
RANKER_PREFIXES = (("", HYBRID), ("dense_", "dense"), ("bm25_", "BM25"))
MODE_LABELS = {
    f"{prefix}{mode}": (ranker, setting)
    for prefix, ranker in RANKER_PREFIXES
    for mode, setting in SETTINGS.items()
}
PAIRS = (
    ("on", "off"),
    ("oracle", "dense_oracle"),
    ("oracle", "bm25_oracle"),
    ("on", "dense_on"),
    ("on", "bm25_on"),
    ("off", "dense_off"),
    ("off", "bm25_off"),
    ("dense_oracle", "bm25_oracle"),
    ("dense_on", "bm25_on"),
    ("dense_off", "bm25_off"),
)
OTHER_SPLIT = "A rows file holds rows of another split: use only {split} rows files."
ROWS_DUPLICATE = "A rows file repeats a query in the same mode: pass each rows file once."
PAIR_MISMATCH = "Two modes cover different queries and cannot be compared."
METHOD = (
    "Each cell is the mean over queries with a 95% bootstrap interval: "
    f"{BOOTSTRAP_RESAMPLES} resamples of the queries with replacement, seed {BOOTSTRAP_SEED}, "
    "2.5th and 97.5th percentiles. Recall@k is the share of the query's relevant contexts "
    "ranked in the first k; MRR@10 is 1 / best rank within 10, else 0. Queries are resampled "
    "one by one; paired differences use the same resampled queries in both modes."
)
RANKERS_TEXT = (
    "hybrid is search(): dense and BM25 fused with RRF; dense is dense_search(); BM25 is "
    "sparse_search(). All three use the same ticker filter and fallback test: when the best "
    f"dense cosine inside the filter is below {api.MIN_FILTERED_DENSE_SCORE:.2f} "
    "(api.MIN_FILTERED_DENSE_SCORE) or the ranker's own filtered result is empty, the query "
    "runs unfiltered. BM25's filtered result is also empty when no query word occurs inside "
    "the filter, so BM25 can fall back where the other two keep the filter."
)


@dataclass(frozen=True)
class Summary:
    """Mean and bootstrap interval of the four metrics over one set of queries."""

    name: str
    queries: int
    means: tuple[float, ...]
    lows: tuple[float, ...]
    highs: tuple[float, ...]


def bootstrap(
    values: np.ndarray,
    resamples: int = BOOTSTRAP_RESAMPLES,
    seed: int = BOOTSTRAP_SEED,
    chunk: int = CHUNK,
) -> tuple[np.ndarray, np.ndarray]:
    """Percentile interval of each column mean over resampled rows, drawn in chunks."""
    rng = np.random.default_rng(seed)
    n = values.shape[0]
    means = []
    done = 0
    while done < resamples:
        size = min(chunk, resamples - done)
        index = rng.integers(0, n, size=(size, n))
        means.append(values[index].mean(axis=1))
        done += size
    low, high = np.percentile(np.concatenate(means), CI_PERCENTILES, axis=0)
    return low, high


def _summary(name: str, values: np.ndarray) -> Summary:
    lows, highs = bootstrap(values)
    return Summary(
        name,
        values.shape[0],
        tuple(float(x) for x in values.mean(axis=0)),
        tuple(float(x) for x in lows),
        tuple(float(x) for x in highs),
    )


def summarize(name: str, rows: Sequence[RankRow]) -> Summary:
    """Summary of the four metrics over the rows of one mode."""
    return _summary(name, np.array([row_metrics(r) for r in rows], dtype=float))


def summarize_pair(a_rows: Sequence[RankRow], b_rows: Sequence[RankRow], name: str) -> Summary:
    """Summary of the per-query difference a - b, joined on row_id."""
    a = {r.row_id: row_metrics(r) for r in a_rows}
    b = {r.row_id: row_metrics(r) for r in b_rows}
    if a.keys() != b.keys():
        raise ValueError(PAIR_MISMATCH)
    ids = sorted(a)
    return _summary(name, np.array([a[i] for i in ids]) - np.array([b[i] for i in ids]))


def render(
    summaries: Sequence[Summary], labels: Mapping[str, tuple[str, str]], signed: bool = False
) -> list[str]:
    """Markdown table lines of the summaries."""
    spec = "+.3f" if signed else ".3f"
    lines = [HEADER, SEPARATOR]
    for s in summaries:
        ranker, setting = labels.get(s.name, (s.name, "-"))
        cells = [
            f"{m:{spec}} [{lo:{spec}}, {hi:{spec}}]"
            for m, lo, hi in zip(s.means, s.lows, s.highs, strict=True)
        ]
        lines.append("| " + " | ".join([ranker, setting, str(s.queries), *cells]) + " |")
    return lines


def pair_labels() -> dict[str, tuple[str, str]]:
    """Labels of the paired differences, by the name 'a - b'."""
    labels = {"on - off": (HYBRID, "filter on - filter off")}
    for a, b in PAIRS[1:]:
        (ranker_a, setting), (ranker_b, _) = MODE_LABELS[a], MODE_LABELS[b]
        labels[f"{a} - {b}"] = (f"{ranker_a} - {ranker_b}", setting)
    return labels


def group_modes(rows: Sequence[RankRow], split: str) -> dict[str, list[RankRow]]:
    """Rows by mode; ValueError for a row of another split or a repeated (row_id, mode)."""
    modes: dict[str, list[RankRow]] = {}
    seen: set[tuple[str, str]] = set()
    for row in rows:
        if row.split != split:
            raise ValueError(OTHER_SPLIT.format(split=split))
        if (row.row_id, row.mode) in seen:
            raise ValueError(ROWS_DUPLICATE)
        seen.add((row.row_id, row.mode))
        modes.setdefault(row.mode, []).append(row)
    return modes


def build_report(split: str, sources: Sequence[str], modes: Mapping[str, list[RankRow]]) -> str:
    """The full markdown report for the loaded modes."""
    per_mode = [summarize(name, rows) for name, rows in modes.items()]
    pairs = [
        summarize_pair(modes[a], modes[b], f"{a} - {b}")
        for a, b in PAIRS
        if a in modes and b in modes
    ]
    lines = [
        f"# Retrieval intervals and ablation: {split} split",
        "",
        METHOD,
        "",
        RANKERS_TEXT,
        "",
        "Sources: " + ", ".join(sources),
        "",
        "## Per mode",
        "",
        *render(per_mode, MODE_LABELS),
        "",
        "## Paired differences",
        "",
        *render(pairs, pair_labels(), signed=True),
        "",
    ]
    return "\n".join(lines)


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse the command line."""
    parser = argparse.ArgumentParser(prog="python -m evaluation.retrieval.intervals")
    parser.add_argument("--rows", nargs="+", required=True)
    parser.add_argument("--split", choices=["dev", "test"], default="test")
    parser.add_argument("--out", default=None)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Read the rows files, write the report and print its tables."""
    args = parse_args(argv)
    out = Path(args.out or REPORT_TEMPLATE.format(split=args.split))
    try:
        rows = [row for path in args.rows for row in read_rows(Path(path))]
        modes = group_modes(rows, args.split)
        report = build_report(args.split, [Path(p).as_posix() for p in args.rows], modes)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report, encoding="utf-8", newline="\n")
    except OSError:
        print(REPORT_UNWRITABLE, file=sys.stderr)
        return 1
    print(report.split("## Per mode", 1)[1])
    return 0


if __name__ == "__main__":
    sys.exit(main())
