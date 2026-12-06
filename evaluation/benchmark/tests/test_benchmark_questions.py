"""The committed questions file: shape, categories, gold values and (needs_data) 10-K sources."""

import csv
import re
from collections import Counter
from pathlib import Path

import pandas as pd
import pytest

BENCHMARK_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BENCHMARK_DIR.parents[1]
QUESTIONS = BENCHMARK_DIR / "questions.csv"
CLEANED = REPO_ROOT / "data" / "processed" / "cleaned_10k_reports.parquet"

COLUMNS = ["id", "category", "question", "gold_answer", "gold_number", "ticker", "source"]
CATEGORY_COUNTS = {"numeric": 12, "text": 10, "sql": 4, "anomaly": 4}
TENK_CATEGORIES = {"numeric", "text"}
MAX_QUESTION_CHARS = 2000
ROW_ID = re.compile(r"\d{4}-[0-9a-f]{12}")


def _rows() -> list[dict[str, str]]:
    with QUESTIONS.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_header_lists_the_columns_in_order() -> None:
    with QUESTIONS.open(encoding="utf-8", newline="") as handle:
        assert next(csv.reader(handle)) == COLUMNS


def test_file_uses_lf_line_ends() -> None:
    assert b"\r" not in QUESTIONS.read_bytes()


def test_thirty_rows_with_the_category_counts() -> None:
    rows = _rows()
    assert len(rows) == sum(CATEGORY_COUNTS.values())
    assert Counter(row["category"] for row in rows) == CATEGORY_COUNTS


def test_ids_are_unique_and_gold_answers_and_sources_are_filled() -> None:
    rows = _rows()
    assert len({row["id"] for row in rows}) == len(rows)
    assert all(row["gold_answer"].strip() and row["source"].strip() for row in rows)


def test_gold_number_is_a_plain_number_only_on_numeric_rows() -> None:
    for row in _rows():
        if row["category"] == "numeric":
            assert re.fullmatch(r"-?\d+(\.\d+)?", row["gold_number"]), row["id"]
            float(row["gold_number"])
        else:
            assert row["gold_number"] == "", row["id"]


def test_questions_are_1_to_2000_characters_after_stripping() -> None:
    for row in _rows():
        assert 1 <= len(row["question"].strip()) <= MAX_QUESTION_CHARS, row["id"]


def test_tenk_rows_name_a_ticker_and_a_row_id_and_database_rows_no_ticker() -> None:
    for row in _rows():
        if row["category"] in TENK_CATEGORIES:
            assert row["ticker"], row["id"]
            assert ROW_ID.fullmatch(row["source"]), row["id"]
        else:
            assert row["ticker"] == "", row["id"]


def test_num_12_says_financing_cash_increased() -> None:
    # Lilly 10-K: net cash from financing was (5,406.7) million in 2022 and 3,495.6 million in
    # 2023, a rise of 8,902.3 million (review comment on PR #20).
    row = next(row for row in _rows() if row["id"] == "num-12")
    assert "increased by $8,902.3 million" in row["gold_answer"]
    assert "decreased" not in row["gold_answer"]
    assert row["gold_number"] == "8902300000"


@pytest.mark.needs_data
def test_tenk_gold_values_come_from_their_cleaned_rows() -> None:
    cleaned = pd.read_parquet(CLEANED).set_index("row_id")
    for row in _rows():
        if row["category"] not in TENK_CATEGORIES:
            continue
        assert row["source"] in cleaned.index, row["id"]
        source = cleaned.loc[row["source"]]
        assert row["ticker"] == source["ticker"], row["id"]
        if row["category"] == "numeric":
            texts = (source["answer"], row["gold_answer"])
            assert any(row["gold_number"] in text.replace(",", "") for text in texts), row["id"]
        else:
            assert row["gold_answer"] == source["answer"], row["id"]
