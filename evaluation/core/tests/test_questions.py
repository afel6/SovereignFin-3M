"""Tests for the question set: gold numbers, the 10-K sample, and the CSV file."""

import csv
import dataclasses
import random
from pathlib import Path

import pandas as pd
import pytest

from evaluation.core import questions

REPO_ROOT = Path(__file__).resolve().parents[3]


def make_question(**over):
    fields = {
        "id": "tenk-a",
        "kind": "tenk",
        "question": "What was revenue?",
        "ticker": "AAPL",
        "gold_answer": "Revenue was 5.",
        "gold_number": 5.0,
        "gold_ids": ("ctx-1",),
        "source": "a",
        "db_snapshot": "",
    }
    fields.update(over)
    return questions.Question(**fields)


# --- constants and dataclass -------------------------------------------------


def test_constants():
    assert questions.SEED == 20261125
    assert questions.N_NUMERIC == 80
    assert questions.N_TEXT == 40
    assert questions.MAX_NUMERIC_GOLD_WORDS == 20
    assert questions.KINDS == ("tenk", "sql", "anomaly")
    assert questions.ID_SEPARATOR == ";"
    assert questions.QUESTION_COLUMNS == (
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


def test_question_is_frozen():
    with pytest.raises(dataclasses.FrozenInstanceError):
        make_question().id = "x"  # type: ignore[misc]


# --- gold_number -------------------------------------------------------------


def test_gold_number_single_value():
    assert questions.gold_number("Revenue was $5 million [1]") == 5e6
    assert questions.gold_number("It was 42.") == 42.0


def test_gold_number_scale_false():
    assert questions.gold_number("Revenue was 5 million", scale=False) == 5.0


def test_gold_number_repeated_value_counts_once():
    assert questions.gold_number("5 and 5.0 and 5") == 5.0


def test_gold_number_two_distinct_values_is_none():
    assert questions.gold_number("5 and 6") is None


def test_gold_number_no_number_is_none():
    assert questions.gold_number("no figures") is None


def test_gold_number_years_are_not_counted():
    assert questions.gold_number("In 2023 revenue was 5") == 5.0
    assert questions.gold_number("In 2023 and 2024") is None


def test_gold_number_markers_are_not_numbers():
    assert questions.gold_number("Revenue [1] was 5 [E2]") == 5.0
    assert questions.gold_number("see [1]") is None


def test_gold_number_word_limit():
    ok = "5 " + " ".join(["w"] * (questions.MAX_NUMERIC_GOLD_WORDS - 1))
    too_long = ok + " w"
    assert len(ok.split()) == questions.MAX_NUMERIC_GOLD_WORDS
    assert questions.gold_number(ok) == 5.0
    assert questions.gold_number(too_long) is None


# --- sample_tenk -------------------------------------------------------------


def make_cleaned(rows):
    """rows: (row_id, qgroup, answer, mentions_company)."""
    return pd.DataFrame(
        {
            "row_id": [r[0] for r in rows],
            "ticker": [f"T{r[0][-3:]}" for r in rows],
            "question": [f"Question {r[0]}?" for r in rows],
            "answer": [r[2] for r in rows],
            "context_id": [f"ctx-{r[0]}" for r in rows],
            "qgroup_id": [r[1] for r in rows],
            "mentions_company": [r[3] for r in rows],
        }
    )


def make_splits(cleaned, dev=()):
    return pd.DataFrame(
        {
            "row_id": cleaned["row_id"],
            "split": ["dev" if r in dev else "test" for r in cleaned["row_id"]],
        }
    )


def numeric_answer(i):
    return f"The figure was {i + 10} dollars."


TEXT_ANSWER = "The company grew strongly."


def pool_rows(prefix, n, numeric):
    return [
        (
            f"{prefix}{100 + i}",
            f"g-{prefix}{i}",
            numeric_answer(i) if numeric else TEXT_ANSWER,
            True,
        )
        for i in range(n)
    ]


def ids_of(result):
    return [q.id for q in result]


def test_sample_tenk_builds_questions_numeric_then_text_sorted():
    rows = pool_rows("n", 6, True) + pool_rows("t", 6, False)
    cleaned = make_cleaned(rows)
    result = questions.sample_tenk(
        cleaned, make_splits(cleaned), n_numeric=3, n_text=2, seed=questions.SEED
    )
    assert len(result) == 5
    numeric, text = result[:3], result[3:]
    assert all(q.gold_number is not None for q in numeric)
    assert all(q.gold_number is None for q in text)
    assert ids_of(numeric) == sorted(ids_of(numeric))
    assert ids_of(text) == sorted(ids_of(text))
    q = numeric[0]
    row = cleaned[cleaned["row_id"] == q.source].iloc[0]
    assert q.id == f"tenk-{row['row_id']}"
    assert q.kind == "tenk"
    assert q.question == row["question"]
    assert q.ticker == row["ticker"]
    assert q.gold_answer == row["answer"]
    assert q.gold_number == questions.gold_number(row["answer"])
    assert q.gold_ids == (row["context_id"],)
    assert q.db_snapshot == ""


def test_sample_tenk_filters_split_mentions_and_qgroup():
    valid = pool_rows("n", 3, True)
    dev_rows = [(f"d{100 + i}", f"g-d{i}", numeric_answer(i), True) for i in range(6)]
    not_mentioned = [(f"m{100 + i}", f"g-m{i}", numeric_answer(i), False) for i in range(6)]
    duplicates = [(f"z{100 + i}", f"g-n{i}", numeric_answer(i + 50), True) for i in range(3)]
    cleaned = make_cleaned(duplicates + not_mentioned + dev_rows + valid)
    splits = make_splits(cleaned, dev={r[0] for r in dev_rows})
    result = questions.sample_tenk(cleaned, splits, n_numeric=3, n_text=0)
    assert sorted(ids_of(result)) == sorted(f"tenk-{r[0]}" for r in valid)


def test_sample_tenk_keeps_first_row_of_qgroup_by_row_id():
    later = ("b200", "g-1", numeric_answer(1), True)
    first = ("a100", "g-1", numeric_answer(2), True)
    other = ("c300", "g-2", numeric_answer(3), True)
    cleaned = make_cleaned([later, other, first])
    result = questions.sample_tenk(cleaned, make_splits(cleaned), n_numeric=2, n_text=0)
    assert sorted(ids_of(result)) == ["tenk-a100", "tenk-c300"]


def test_sample_tenk_qgroup_first_row_is_chosen_after_filtering():
    dev_first = ("a100", "g-1", numeric_answer(1), True)
    kept = ("b200", "g-1", numeric_answer(2), True)
    unmentioned_first = ("c100", "g-2", numeric_answer(3), False)
    kept2 = ("d200", "g-2", numeric_answer(4), True)
    cleaned = make_cleaned([dev_first, kept, unmentioned_first, kept2])
    result = questions.sample_tenk(
        cleaned, make_splits(cleaned, dev={"a100"}), n_numeric=2, n_text=0
    )
    assert sorted(ids_of(result)) == ["tenk-b200", "tenk-d200"]


def test_sample_tenk_qgroup_is_classified_by_its_first_row():
    first_text = ("a100", "g-1", TEXT_ANSWER, True)
    second_numeric = ("b200", "g-1", numeric_answer(1), True)
    cleaned = make_cleaned([first_text, second_numeric])
    result = questions.sample_tenk(cleaned, make_splits(cleaned), n_numeric=0, n_text=1)
    assert ids_of(result) == ["tenk-a100"]


def test_sample_tenk_pool_sampling_uses_seed_and_pool_order():
    rows = pool_rows("n", 20, True) + pool_rows("t", 20, False)
    cleaned = make_cleaned(rows)
    splits = make_splits(cleaned)
    seed = 123
    ordered = cleaned.sort_values("row_id")
    numeric_pool = ordered[ordered["answer"].map(questions.gold_number).notna()]
    text_pool = ordered[ordered["answer"].map(questions.gold_number).isna()]
    expected_numeric = sorted(
        f"tenk-{r}" for r in numeric_pool.sample(5, random_state=seed)["row_id"]
    )
    expected_text = sorted(f"tenk-{r}" for r in text_pool.sample(4, random_state=seed)["row_id"])
    result = questions.sample_tenk(cleaned, splits, n_numeric=5, n_text=4, seed=seed)
    assert ids_of(result) == expected_numeric + expected_text


def test_sample_tenk_is_repeatable_and_seed_dependent():
    rows = pool_rows("n", 40, True) + pool_rows("t", 40, False)
    cleaned = make_cleaned(rows)
    splits = make_splits(cleaned)
    one = questions.sample_tenk(cleaned, splits, n_numeric=5, n_text=5, seed=1)
    again = questions.sample_tenk(cleaned, splits, n_numeric=5, n_text=5, seed=1)
    two = questions.sample_tenk(cleaned, splits, n_numeric=5, n_text=5, seed=2)
    default = questions.sample_tenk(cleaned, splits, n_numeric=5, n_text=5)
    explicit = questions.sample_tenk(cleaned, splits, n_numeric=5, n_text=5, seed=questions.SEED)
    assert one == again
    assert ids_of(one) != ids_of(two)
    assert default == explicit


def test_sample_tenk_does_not_mutate_inputs():
    rows = pool_rows("n", 8, True) + pool_rows("t", 8, False)
    cleaned = make_cleaned(list(reversed(rows)))
    splits = make_splits(cleaned)
    cleaned_before, splits_before = cleaned.copy(deep=True), splits.copy(deep=True)
    questions.sample_tenk(cleaned, splits, n_numeric=3, n_text=3)
    pd.testing.assert_frame_equal(cleaned, cleaned_before)
    pd.testing.assert_frame_equal(splits, splits_before)


@pytest.mark.parametrize("n_numeric,n_text", [(5, 1), (1, 5)])
def test_sample_tenk_too_small_pool_raises(n_numeric, n_text):
    rows = pool_rows("n", 3, True) + pool_rows("t", 3, False)
    cleaned = make_cleaned(rows)
    with pytest.raises(ValueError) as error:
        questions.sample_tenk(cleaned, make_splits(cleaned), n_numeric=n_numeric, n_text=n_text)
    assert str(error.value).startswith(questions.TOO_FEW_ROWS.split("{")[0])


@pytest.mark.parametrize("missing", ["qgroup_id", "mentions_company", "context_id"])
def test_sample_tenk_missing_cleaned_column_raises(missing):
    cleaned = make_cleaned(pool_rows("n", 3, True))
    with pytest.raises(ValueError) as error:
        questions.sample_tenk(
            cleaned.drop(columns=[missing]), make_splits(cleaned), n_numeric=1, n_text=0
        )
    assert str(error.value).startswith(questions.MISSING_COLUMNS.split("{")[0])
    assert missing in str(error.value)


def test_sample_tenk_missing_splits_column_raises():
    cleaned = make_cleaned(pool_rows("n", 3, True))
    with pytest.raises(ValueError) as error:
        questions.sample_tenk(
            cleaned, make_splits(cleaned).drop(columns=["split"]), n_numeric=1, n_text=0
        )
    assert str(error.value).startswith(questions.MISSING_COLUMNS.split("{")[0])
    assert "split" in str(error.value)


# --- shuffle -----------------------------------------------------------------


def test_shuffle_sorts_then_shuffles_with_seed():
    items = [make_question(id=f"tenk-{c}") for c in "dbeac"]
    expected = sorted(items, key=lambda q: q.id)
    random.Random(7).shuffle(expected)
    before = list(items)
    result = questions.shuffle(items, seed=7)
    assert result == expected
    assert result is not items
    assert items == before


def test_shuffle_ignores_input_order_and_defaults_to_seed():
    items = [make_question(id=f"tenk-{i:02d}") for i in range(12)]
    assert questions.shuffle(list(reversed(items))) == questions.shuffle(items)
    assert questions.shuffle(items) == questions.shuffle(items, seed=questions.SEED)


# --- write_questions / read_questions ----------------------------------------


def raw_csv(path, rows, header=questions.QUESTION_COLUMNS):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def raw_row(**over):
    row = {
        "id": "q1",
        "kind": "tenk",
        "question": "What?",
        "ticker": "AAPL",
        "gold_answer": "5",
        "gold_number": "5.0",
        "gold_ids": "c1",
        "source": "s",
        "db_snapshot": "",
    }
    row.update(over)
    return [row[c] for c in questions.QUESTION_COLUMNS]


def test_write_questions_format(tmp_path):
    path = tmp_path / "nested" / "dir" / "q.csv"
    items = [
        make_question(id="a", gold_number=5000000.0, gold_ids=("x", "y")),
        make_question(id="b", gold_number=0.1, gold_ids=()),
        make_question(id="c", gold_number=None, gold_ids=("z",)),
    ]
    questions.write_questions(path, items)
    raw = path.read_bytes()
    assert b"\r" not in raw
    lines = raw.decode("utf-8").split("\n")
    assert lines[0] == ",".join(questions.QUESTION_COLUMNS)
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [r["gold_number"] for r in rows] == ["5000000.0", "0.1", ""]
    assert [r["gold_ids"] for r in rows] == ["x;y", "", "z"]


def test_questions_round_trip(tmp_path):
    path = tmp_path / "q.csv"
    items = [
        make_question(id="z", question='Says "hi", ok?\nNext line', gold_ids=("a", "b")),
        make_question(
            id="a",
            kind="sql",
            gold_number=1234.5,
            gold_ids=(),
            db_snapshot="m@20260101",
            gold_answer="a, b",
        ),
        make_question(id="m", kind="anomaly", gold_number=None),
    ]
    questions.write_questions(path, items)
    assert questions.read_questions(path) == items


def test_read_questions_accepts_exponent_float_and_empty_ids(tmp_path):
    path = tmp_path / "q.csv"
    raw_csv(path, [raw_row(gold_number="1e3", gold_ids=""), raw_row(id="q2", gold_number="")])
    first, second = questions.read_questions(path)
    assert first.gold_number == 1000.0
    assert first.gold_ids == ()
    assert second.gold_number is None


def test_read_questions_missing_file(tmp_path):
    with pytest.raises(ValueError) as error:
        questions.read_questions(tmp_path / "none.csv")
    assert str(error.value) == questions.QUESTIONS_MISSING


@pytest.mark.parametrize(
    "header",
    [
        questions.QUESTION_COLUMNS[:-1],
        (*questions.QUESTION_COLUMNS, "extra"),
        tuple(reversed(questions.QUESTION_COLUMNS)),
    ],
)
def test_read_questions_bad_header(tmp_path, header):
    path = tmp_path / "q.csv"
    raw_csv(path, [], header=header)
    with pytest.raises(ValueError) as error:
        questions.read_questions(path)
    assert str(error.value) == questions.QUESTIONS_BAD_HEADER


@pytest.mark.parametrize(
    "bad",
    [
        raw_row(id="", question="What?"),
        raw_row(id="q9", question=""),
        raw_row(id="q9", kind="other"),
        raw_row(id="q9", kind=""),
        raw_row(id="q9", gold_number="abc"),
        raw_row(id="q1"),
    ],
    ids=["empty-id", "empty-question", "bad-kind", "empty-kind", "bad-number", "duplicate-id"],
)
def test_read_questions_bad_row_names_its_line(tmp_path, bad):
    path = tmp_path / "q.csv"
    raw_csv(path, [raw_row(id="q1"), raw_row(id="q2"), bad])
    with pytest.raises(ValueError) as error:
        questions.read_questions(path)
    assert str(error.value) == questions.QUESTIONS_BAD_ROW.format(line=4)


def test_read_questions_keeps_file_order(tmp_path):
    path = tmp_path / "q.csv"
    raw_csv(path, [raw_row(id="q3"), raw_row(id="q1"), raw_row(id="q2")])
    assert [q.id for q in questions.read_questions(path)] == ["q3", "q1", "q2"]


# --- real data ---------------------------------------------------------------


@pytest.mark.needs_data
def test_sample_tenk_on_real_data():
    cleaned = pd.read_parquet(REPO_ROOT / "data" / "processed" / "cleaned_10k_reports.parquet")
    splits = pd.read_csv(REPO_ROOT / "evaluation" / "splits.csv")
    first = questions.sample_tenk(cleaned, splits)
    second = questions.sample_tenk(cleaned, splits)
    assert first == second
    assert sum(q.gold_number is not None for q in first) == questions.N_NUMERIC
    assert sum(q.gold_number is None for q in first) == questions.N_TEXT
    split_of = dict(zip(splits["row_id"], splits["split"], strict=True))
    group_of = dict(zip(cleaned["row_id"], cleaned["qgroup_id"], strict=True))
    assert all(split_of[q.source] == "test" for q in first)
    groups = [group_of[q.source] for q in first]
    assert len(set(groups)) == len(groups)
    assert len({q.id for q in first}) == len(first)
