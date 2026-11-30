"""Per-query retrieval ranks: the rows the table means are computed from."""

import csv
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from pathlib import Path

MODE_ORACLE = "oracle"
MODE_ON = "on"
MODE_OFF = "off"
ROWS_HEADER = ("row_id", "split", "mode", "relevant", "ranks")
RANK_SEPARATOR = ";"
K_VALUES = (1, 5, 10)
MRR_K = 10
ROWS_UNREADABLE = "A rows file cannot be read: {reason}."


@dataclass(frozen=True)
class RankRow:
    """One query in one search mode: its relevant-set size and the ranks of the relevant ids."""

    row_id: str
    mode: str
    relevant: int
    ranks: tuple[int, ...]
    split: str = ""


def relevant_ranks(ranked: Sequence[str], relevant: Collection[str]) -> tuple[int, ...]:
    """1-based position of the first occurrence of each distinct relevant id, ascending."""
    wanted = set(relevant)
    seen: set[str] = set()
    ranks = []
    for position, context_id in enumerate(ranked, start=1):
        if context_id in wanted and context_id not in seen:
            seen.add(context_id)
            ranks.append(position)
    return tuple(ranks)


def write_rows(path: Path, split: str, rows: Sequence[RankRow]) -> None:
    """Write the rows as a UTF-8 CSV with LF line ends."""
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(ROWS_HEADER)
        for row in rows:
            ranks = RANK_SEPARATOR.join(str(rank) for rank in row.ranks)
            writer.writerow([row.row_id, split, row.mode, row.relevant, ranks])


def _parse_row(cells: list[str]) -> RankRow:
    if len(cells) != len(ROWS_HEADER):
        raise ValueError("a row does not have five columns")
    row_id, split, mode, relevant, ranks = cells
    parsed = tuple(int(rank) for rank in ranks.split(RANK_SEPARATOR)) if ranks else ()
    size = int(relevant)
    if size < 1 or any(rank < 1 for rank in parsed):
        raise ValueError("a relevant count or a rank is below 1")
    return RankRow(row_id, mode, size, parsed, split)


def read_rows(path: Path) -> list[RankRow]:
    """Read a rows file written by write_rows; ValueError(ROWS_UNREADABLE) when it is not one."""
    try:
        with path.open("r", encoding="utf-8", newline="") as handle:
            table = list(csv.reader(handle))
        if not table or tuple(table[0]) != ROWS_HEADER:
            raise ValueError("the header is not the rows header")
        return [_parse_row(cells) for cells in table[1:]]
    except (OSError, UnicodeDecodeError, csv.Error, ValueError) as exc:
        reason = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        raise ValueError(ROWS_UNREADABLE.format(reason=reason)) from exc


def recall_from_ranks(ranks: Sequence[int], relevant: int, k: int) -> float:
    """Share of the relevant contexts ranked within the first k."""
    return sum(1 for rank in ranks if rank <= k) / relevant


def mrr_from_ranks(ranks: Sequence[int], k: int) -> float:
    """Reciprocal of the best rank when it is within k, else 0."""
    return 1 / min(ranks) if ranks and min(ranks) <= k else 0.0


def row_metrics(row: RankRow) -> tuple[float, float, float, float]:
    """Recall@1, Recall@5, Recall@10 and MRR@10 of one row."""
    r1, r5, r10 = (recall_from_ranks(row.ranks, row.relevant, k) for k in K_VALUES)
    return r1, r5, r10, mrr_from_ranks(row.ranks, MRR_K)
