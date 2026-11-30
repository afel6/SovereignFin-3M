"""Command line retrieval evaluation: recall and MRR of the passage search on a split."""

import argparse
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from evaluation.retrieval import metrics
from evaluation.retrieval.pacing import paced, parse_pace
from evaluation.retrieval.rows import (
    K_VALUES,
    MODE_OFF,
    MODE_ON,
    MODE_ORACLE,
    MRR_K,
    RankRow,
    relevant_ranks,
    write_rows,
)
from rag_engine import api, store
from rag_engine.store import RetrievalError

REPORT_TEMPLATE = "evaluation/retrieval/results_{split}.md"
DEFAULT_SPLITS = "evaluation/splits.csv"
CLEANED_COLUMNS = ["row_id", "ticker", "question", "qgroup_id", "context_id", "mentions_company"]
SEARCH_K = 10
NOT_AVAILABLE = "n/a"
SETTING_ORACLE = "dataset ticker (oracle filter, upper bound)"
SETTING_ON = "ticker filter on (mentions_company rows)"
SETTING_OFF = "ticker filter off (mentions_company rows)"
SPLITS_MISSING = (
    "The split file is missing: run `uv run python -m evaluation.splits --cleaned "
    "data/processed/cleaned_10k_reports.parquet --out evaluation/splits.csv`."
)
DATA_UNOPENABLE = (
    "The evaluation data cannot be opened: check the --cleaned and --splits paths "
    "and their permissions."
)
ROWS_UNWRITABLE = "The rows file cannot be written: choose a --rows file in a writable folder."
REPORT_UNWRITABLE = "The report cannot be written: choose an --out file in a writable folder."
REQUIRED_VALUE_COLUMNS = ("question", "ticker", "qgroup_id", "context_id")
DATA_UNREADABLE = "The evaluation data cannot be read: check the cleaned dataset and split file."
HEADER = "| Setting | Queries | Recall@1 | Recall@5 | Recall@10 | MRR@10 |"
SEPARATOR = "|---|---|---|---|---|---|"


@dataclass(frozen=True)
class SettingScore:
    """Mean metrics of one search setting; `means` is empty when there are no queries."""

    name: str
    queries: int
    means: tuple[float, ...]


def relevant_sets(cleaned: pd.DataFrame) -> dict[str, set[str]]:
    """Map each question group to the context ids of all its rows."""
    grouped = cleaned.groupby("qgroup_id")["context_id"].agg(set)
    return {str(group): set(ids) for group, ids in grouped.items()}


def row_scores(
    rows: pd.DataFrame,
    relevant: dict[str, set[str]],
    use_filter: bool,
    search: Callable[..., list] = api.search,
) -> list[tuple[tuple[float, ...], tuple[int, ...]]]:
    """Search each row's question (filtered by its ticker when use_filter).

    One (metric scores, relevant ranks) pair per row, both from the same ranked list.
    """
    result = []
    for row in rows.itertuples(index=False):
        found = search(str(row.question), [str(row.ticker)] if use_filter else None, k=SEARCH_K)
        ranked = [passage.context_id for passage in found]
        wanted = relevant[str(row.qgroup_id)]
        scores = [metrics.recall_at_k(ranked, wanted, k) for k in K_VALUES]
        scores.append(metrics.mrr_at_k(ranked, wanted, MRR_K))
        result.append((tuple(scores), relevant_ranks(ranked, wanted)))
    return result


def rank_rows(
    queries: pd.DataFrame,
    relevant: dict[str, set[str]],
    mode: str,
    found: list[tuple[tuple[float, ...], tuple[int, ...]]],
) -> list[RankRow]:
    """Turn the ranks of each searched query into rows of one mode."""
    ids = queries["row_id"].astype(str).tolist()
    sizes = [len(relevant[str(group)]) for group in queries["qgroup_id"]]
    return [
        RankRow(row_id, mode, size, ranks)
        for row_id, size, (_, ranks) in zip(ids, sizes, found, strict=True)
    ]


def average(name: str, scores: list[tuple[float, ...]]) -> SettingScore:
    """Mean of each metric over the per-row scores."""
    if not scores:
        return SettingScore(name, 0, ())
    return SettingScore(
        name, len(scores), tuple(sum(col) / len(scores) for col in zip(*scores, strict=True))
    )


def render_table(scores: list[SettingScore]) -> str:
    """Format the scores as a markdown table."""
    lines = [HEADER, SEPARATOR]
    for score in scores:
        cells = [f"{m:.3f}" for m in score.means] or [NOT_AVAILABLE] * (len(K_VALUES) + 1)
        lines.append("| " + " | ".join([score.name, str(score.queries), *cells]) + " |")
    return "\n".join(lines)


def report_notes(split: str) -> list[str]:
    """Text below the table: how to read the rows, and for the test split how it was run."""
    notes = [
        "The first row uses the dataset's ticker for every question, which the system cannot "
        "know for questions that do not name the company, so it is an upper bound. The second "
        "and third rows compare the ticker filter on and off on the same questions.",
        "",
    ]
    if split == "test":
        notes += [
            "Equal fused scores are ordered by context id (the whole fused candidate list is "
            "fetched, sorted, then cut to k), so equal scores never change places between runs. "
            "No setting was chosen on the test split (settings were tuned on the dev split). "
            f"Qdrant calls ran with the default {store.QUERY_TIMEOUT_S} s limit per call and "
            "no retry.",
            "",
        ]
    return notes


def render_report(split: str, table: str) -> str:
    """Build the full markdown report for a split."""
    return "\n".join(
        [
            f"# Retrieval evaluation: {split} split",
            "",
            "Models: dense BAAI/bge-small-en-v1.5 + sparse Qdrant/bm25, fused with RRF.",
            "",
            "A retrieved passage is relevant when its context id belongs to any row of the "
            "same question group.",
            "",
            "Recall@k is the share of the relevant passages in the first k results and "
            "MRR@10 is the mean reciprocal rank of the first relevant passage within 10.",
            "",
            table,
            "",
            *report_notes(split),
        ]
    )


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse the command line."""
    parser = argparse.ArgumentParser(prog="python -m evaluation.retrieval")
    parser.add_argument("--cleaned", default=str(api.DEFAULT_CLEANED))
    parser.add_argument("--splits", default=DEFAULT_SPLITS)
    parser.add_argument("--split", choices=["dev", "test"], default="dev")
    parser.add_argument("--out", default=None)
    parser.add_argument("--rows", default=None)
    parser.add_argument("--skip-build", action="store_true")
    parser.add_argument("--pace", default="0")
    return parser.parse_args(argv)


def read_queries(args: argparse.Namespace) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return all cleaned rows (answer column never read) and the rows of the chosen split."""
    try:
        cleaned = pd.read_parquet(Path(args.cleaned), columns=CLEANED_COLUMNS)
        splits = pd.read_csv(Path(args.splits), encoding="utf-8")
        ids = set(splits.loc[splits["split"] == args.split, "row_id"].astype(str))
    except OSError as exc:
        # pyarrow reports a corrupt Parquet file as an OSError without an errno.
        raise RetrievalError(DATA_UNREADABLE if exc.errno is None else DATA_UNOPENABLE) from exc
    except (ValueError, KeyError) as exc:
        raise RetrievalError(DATA_UNREADABLE) from exc
    api.require_values(cleaned, REQUIRED_VALUE_COLUMNS)
    return cleaned, cleaned[cleaned["row_id"].astype(str).isin(ids)]


def settings(
    queries: pd.DataFrame,
    relevant: dict[str, set[str]],
    search: Callable[..., list],
    prefix: str,
) -> tuple[list[SettingScore], list[RankRow]]:
    """Score the oracle, filter-on and filter-off settings of one ranker; modes get the prefix."""
    mentioned = queries["mentions_company"].fillna(False).astype(bool).tolist()
    filtered = row_scores(queries, relevant, True, search)
    mentions = queries[mentioned]
    unfiltered = row_scores(mentions, relevant, False, search)
    on_found = [f for f, m in zip(filtered, mentioned, strict=True) if m]
    scores = [
        average(SETTING_ORACLE, [s for s, _ in filtered]),
        average(SETTING_ON, [s for s, _ in on_found]),
        average(SETTING_OFF, [s for s, _ in unfiltered]),
    ]
    rows = [
        *rank_rows(queries, relevant, f"{prefix}{MODE_ORACLE}", filtered),
        *rank_rows(mentions, relevant, f"{prefix}{MODE_ON}", on_found),
        *rank_rows(mentions, relevant, f"{prefix}{MODE_OFF}", unfiltered),
    ]
    return scores, rows


def evaluate(args: argparse.Namespace) -> tuple[list[SettingScore], list[RankRow]]:
    """Score the oracle, same-rows filter-on and filter-off settings; also return the rank rows."""
    if not args.skip_build:
        api.build_index(Path(args.cleaned))
    cleaned, queries = read_queries(args)
    return settings(queries, relevant_sets(cleaned), api.search, "")


def missing_input(args: argparse.Namespace) -> str | None:
    """The message for a missing cleaned or split file (cleaned checked first), else None."""
    if not Path(args.cleaned).exists():
        return api.CLEANED_MISSING
    if not Path(args.splits).exists():
        return SPLITS_MISSING
    return None


def main(argv: list[str] | None = None) -> int:
    """Run the evaluation; print the table and write the report."""
    args = parse_args(argv)
    try:
        pace = parse_pace(args.pace)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    out = Path(args.out or REPORT_TEMPLATE.format(split=args.split))
    missing = missing_input(args)
    if missing:
        print(missing, file=sys.stderr)
        return 1
    try:
        with paced(pace):
            scores, rows = evaluate(args)
        table = render_table(scores)
    except RetrievalError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_report(args.split, table), encoding="utf-8", newline="\n")
    except OSError:
        print(REPORT_UNWRITABLE, file=sys.stderr)
        return 1
    if args.rows is not None:
        try:
            rows_path = Path(args.rows)
            rows_path.parent.mkdir(parents=True, exist_ok=True)
            write_rows(rows_path, args.split, rows)
        except OSError:
            print(ROWS_UNWRITABLE, file=sys.stderr)
            return 1
    print(table)
    return 0


if __name__ == "__main__":
    sys.exit(main())
