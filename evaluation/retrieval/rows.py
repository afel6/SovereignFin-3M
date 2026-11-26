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


@dataclass(frozen=True)
class RankRow:
    """One query in one search mode: its relevant-set size and the ranks of the relevant ids."""

    row_id: str
    mode: str
    relevant: int
    ranks: tuple[int, ...]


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
