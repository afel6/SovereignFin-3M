"""Dense-only and BM25-only retrieval on the same queries and filters as the hybrid search."""

import argparse
import sys
from dataclasses import replace
from pathlib import Path

from evaluation.retrieval.__main__ import (
    DEFAULT_SPLITS,
    ROWS_UNWRITABLE,
    SettingScore,
    missing_input,
    read_queries,
    relevant_sets,
    render_table,
    settings,
)
from evaluation.retrieval.pacing import paced, parse_pace
from evaluation.retrieval.rows import RankRow, write_rows
from rag_engine import api
from rag_engine.store import RetrievalError

ROWS_TEMPLATE = "evaluation/retrieval/rows_{split}_ablation.csv"
RANKERS = (("dense", api.dense_search), ("bm25", api.sparse_search))


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse the command line."""
    parser = argparse.ArgumentParser(prog="python -m evaluation.retrieval.ablation")
    parser.add_argument("--cleaned", default=str(api.DEFAULT_CLEANED))
    parser.add_argument("--splits", default=DEFAULT_SPLITS)
    parser.add_argument("--split", choices=["dev", "test"], default="test")
    parser.add_argument("--rows", default=None)
    parser.add_argument("--pace", default="0")
    return parser.parse_args(argv)


def run(args: argparse.Namespace) -> tuple[list[SettingScore], list[RankRow]]:
    """Score each ranker on the oracle, filter-on and filter-off settings."""
    cleaned, queries = read_queries(args)
    relevant = relevant_sets(cleaned)
    scores: list[SettingScore] = []
    rows: list[RankRow] = []
    for name, search in RANKERS:
        ranker_scores, ranker_rows = settings(queries, relevant, search, f"{name}_")
        scores += [replace(s, name=f"{name}: {s.name}") for s in ranker_scores]
        rows += ranker_rows
    return scores, rows


def main(argv: list[str] | None = None) -> int:
    """Run the ranker comparison; print the table and write the rows file."""
    args = parse_args(argv)
    try:
        pace = parse_pace(args.pace)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    missing = missing_input(args)
    if missing:
        print(missing, file=sys.stderr)
        return 1
    try:
        with paced(pace):
            scores, rows = run(args)
    except RetrievalError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    rows_path = Path(args.rows or ROWS_TEMPLATE.format(split=args.split))
    try:
        rows_path.parent.mkdir(parents=True, exist_ok=True)
        write_rows(rows_path, args.split, rows)
    except OSError:
        print(ROWS_UNWRITABLE, file=sys.stderr)
        return 1
    print(render_table(scores))
    return 0


if __name__ == "__main__":
    sys.exit(main())
