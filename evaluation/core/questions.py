"""Benchmark question set: sampling from the 10-K data, shuffling and CSV storage."""

from __future__ import annotations

import csv
import random
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from evaluation.core.metrics import parse_numbers, strip_markers

SEED = 20261125
N_NUMERIC = 80
N_TEXT = 40
MAX_NUMERIC_GOLD_WORDS = 20
KINDS = ("tenk", "sql", "anomaly")
QUESTION_COLUMNS = (
    "id",
    "kind",
    "question",
    "ticker",
    "gold_answer",
    "gold_number",
    "gold_ids",
    "source",
    "db_snapshot",
)
ID_SEPARATOR = ";"
CLEANED_COLUMNS = (
    "row_id",
    "ticker",
    "question",
    "answer",
    "context_id",
    "qgroup_id",
    "mentions_company",
)
SPLIT_COLUMNS = ("row_id", "split")
TEST_SPLIT = "test"

MISSING_COLUMNS = "The input table lacks the columns: {columns}."
TOO_FEW_ROWS = "Only {have} {pool} questions are available; {need} are needed."
QUESTIONS_MISSING = "The questions file was not found. Run the sample command first."
QUESTIONS_NOT_UTF8 = (
    "The questions file is not UTF-8 text; rebuild it with `python -m evaluation.core sample`."
)
QUESTIONS_BAD_HEADER = "The questions file has an unexpected header."
QUESTIONS_BAD_ROW = "The questions file has a bad row at line {line}."


@dataclass(frozen=True)
class Question:
    """One benchmark question with its gold answer and acceptable citation ids."""

    id: str
    kind: str
    question: str
    ticker: str
    gold_answer: str
    gold_number: float | None
    gold_ids: tuple[str, ...]
    source: str
    db_snapshot: str


def gold_number(answer: str, *, scale: bool = True) -> float | None:
    """Return the single non-year number of a short answer, else None."""
    numbers = parse_numbers(strip_markers(answer), scale=scale)
    values = {n.value for n in numbers if not n.is_year}
    if len(values) == 1 and len(answer.split()) <= MAX_NUMERIC_GOLD_WORDS:
        return next(iter(values))
    return None


def _check_columns(frame: pd.DataFrame, needed: Sequence[str]) -> None:
    missing = [c for c in needed if c not in frame.columns]
    if missing:
        raise ValueError(MISSING_COLUMNS.format(columns=", ".join(missing)))


def _pick(pool: pd.DataFrame, n: int, seed: int, name: str) -> pd.DataFrame:
    if len(pool) < n:
        raise ValueError(TOO_FEW_ROWS.format(have=len(pool), pool=name, need=n))
    return pool.sample(n, random_state=seed)


def _to_question(row: pd.Series) -> Question:
    answer = str(row["answer"])
    row_id = row["row_id"]
    return Question(
        id=f"tenk-{row_id}",
        kind="tenk",
        question=str(row["question"]),
        ticker=str(row["ticker"]),
        gold_answer=answer,
        gold_number=gold_number(answer),
        gold_ids=(str(row["context_id"]),),
        source=str(row_id),
        db_snapshot="",
    )


def sample_tenk(
    cleaned: pd.DataFrame,
    splits: pd.DataFrame,
    *,
    n_numeric: int = N_NUMERIC,
    n_text: int = N_TEXT,
    seed: int = SEED,
) -> list[Question]:
    """Pick numeric and text test questions from the cleaned 10-K table."""
    _check_columns(cleaned, CLEANED_COLUMNS)
    _check_columns(splits, SPLIT_COLUMNS)
    test_ids = splits.loc[splits["split"] == TEST_SPLIT, "row_id"]
    rows = cleaned[cleaned["row_id"].isin(test_ids) & (cleaned["mentions_company"] == True)]  # noqa: E712
    rows = rows.sort_values("row_id").drop_duplicates("qgroup_id", keep="first")
    is_numeric = rows["answer"].map(lambda a: gold_number(str(a)) is not None)
    picks = [
        _pick(rows[is_numeric], n_numeric, seed, "numeric"),
        _pick(rows[~is_numeric], n_text, seed, "text"),
    ]
    out: list[Question] = []
    for picked in picks:
        group = [_to_question(r) for _, r in picked.iterrows()]
        out.extend(sorted(group, key=lambda q: q.id))
    return out


def shuffle(questions: Sequence[Question], seed: int = SEED) -> list[Question]:
    """Return a new list sorted by id and then shuffled with the seed."""
    ordered = sorted(questions, key=lambda q: q.id)
    random.Random(seed).shuffle(ordered)
    return ordered


def _row_values(q: Question) -> list[str]:
    number = "" if q.gold_number is None else repr(float(q.gold_number))
    return [
        q.id,
        q.kind,
        q.question,
        q.ticker,
        q.gold_answer,
        number,
        ID_SEPARATOR.join(q.gold_ids),
        q.source,
        q.db_snapshot,
    ]


def write_questions(path: Path, questions: Sequence[Question]) -> None:
    """Write the questions to a CSV file, creating its folder."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(QUESTION_COLUMNS)
        for q in questions:
            writer.writerow(_row_values(q))


def _parse_row(row: dict[str, str], line: int, seen: set[str]) -> Question:
    bad = ValueError(QUESTIONS_BAD_ROW.format(line=line))
    qid, text = row["id"], row["question"]
    if not qid or not text or row["kind"] not in KINDS or qid in seen:
        raise bad
    number: float | None = None
    if row["gold_number"] != "":
        try:
            number = float(row["gold_number"])
        except ValueError as error:
            raise bad from error
    ids = tuple(row["gold_ids"].split(ID_SEPARATOR)) if row["gold_ids"] else ()
    return Question(
        id=qid,
        kind=row["kind"],
        question=text,
        ticker=row["ticker"],
        gold_answer=row["gold_answer"],
        gold_number=number,
        gold_ids=ids,
        source=row["source"],
        db_snapshot=row["db_snapshot"],
    )


def read_questions(path: Path) -> list[Question]:
    """Read the questions file in file order, validating header and rows."""
    path = Path(path)
    if not path.is_file():
        raise ValueError(QUESTIONS_MISSING)
    try:
        return _read_rows(path)
    except UnicodeDecodeError as error:
        raise ValueError(QUESTIONS_NOT_UTF8) from error


def _read_rows(path: Path) -> list[Question]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        header = next(reader, None)
        if header is None or tuple(header) != QUESTION_COLUMNS:
            raise ValueError(QUESTIONS_BAD_HEADER)
        out: list[Question] = []
        seen: set[str] = set()
        for fields in reader:
            line = reader.line_num
            if len(fields) != len(QUESTION_COLUMNS):
                raise ValueError(QUESTIONS_BAD_ROW.format(line=line))
            question = _parse_row(dict(zip(QUESTION_COLUMNS, fields, strict=True)), line, seen)
            seen.add(question.id)
            out.append(question)
    return out
