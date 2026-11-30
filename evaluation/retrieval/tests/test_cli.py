"""Command-line behaviour of the retrieval evaluation, with search and indexing replaced."""

import dataclasses
from pathlib import Path

import pandas
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from data_pipeline.contract.reference import CLEANED_SCHEMA
from evaluation.retrieval import __main__ as cli
from evaluation.retrieval.__main__ import (
    DATA_UNOPENABLE,
    DATA_UNREADABLE,
    REPORT_UNWRITABLE,
    main,
)
from evaluation.retrieval.rows import RankRow, relevant_ranks, write_rows
from rag_engine import api, store

HEADER = "| Setting | Queries | Recall@1 | Recall@5 | Recall@10 | MRR@10 |"
RETRIEVAL_ERROR = store.QDRANT_DOWN
SPLITS_MISSING_PREFIX = "The split file is missing"
ORACLE = "dataset ticker (oracle filter, upper bound)"
ON = "ticker filter on (mentions_company rows)"
OFF = "ticker filter off (mentions_company rows)"
EXPLANATION = "uses the dataset's ticker for every question"
TEST_NOTE = "No setting was chosen on the test split"

# (row_id, ticker, qgroup, context_id, mentions_company, split)
ROWS = [
    ("r1", "AAA", "g1", "c1", True, "dev"),
    ("r2", "AAA", "g2", "c2", False, "dev"),
    ("r3", "BBB", "g3", "c3", True, "dev"),
    ("r4", "BBB", "g4", "c4", True, "test"),
    ("r5", "AAA", "g5", "c5", True, "dev"),
    ("r6", "AAA", "g5", "c6", True, "test"),
]


def question(row_id):
    return f"question {row_id}"


def passages(*ids):
    return [
        api.Passage(
            context_id=i, ticker="AAA", filing="f", text="t", score=1.0 - n / 100, row_ids=[]
        )
        for n, i in enumerate(ids)
    ]


# Ranked context ids returned per (question, tickers) with k = 10.
RANKINGS = {
    (question("r1"), ("AAA",)): ["c1"],
    (question("r2"), ("AAA",)): ["x1", "x2", "x3", "x4", "c2"],
    (question("r3"), ("BBB",)): ["x1", "x2", "x3", "x4", "x5", "x6", "c3"],
    (question("r5"), ("AAA",)): ["c5", "y1", "y2", "y3", "y4", "y5", "c6"],
    (question("r4"), ("BBB",)): ["c4"],
    (question("r6"), ("AAA",)): ["c6"],
    (question("r1"), None): ["x1", "c1"],
    (question("r3"), None): ["c3"],
    (question("r5"), None): ["z1", "c5", "z2", "z3", "z4", "c6"],
    (question("r4"), None): ["c4"],
    (question("r6"), None): ["x1", "c6"],
}


class Fakes:
    def __init__(self):
        self.searches = []
        self.builds = []
        self.search_error = None

    def search(self, query, tickers=None, k=5):
        if self.search_error is not None:
            raise self.search_error
        key = tuple(tickers) if tickers else None
        self.searches.append((query, key, k))
        return passages(*RANKINGS[(query, key)])

    def build_index(self, cleaned_parquet):
        self.builds.append(cleaned_parquet)
        return 7


@pytest.fixture
def fakes(monkeypatch):
    fake = Fakes()
    monkeypatch.setattr(api, "search", fake.search)
    monkeypatch.setattr(api, "build_index", fake.build_index)
    return fake


def write_dataset(tmp_path, rows=ROWS, int_groups=False, null_question=False):
    schema = CLEANED_SCHEMA
    groups = [r[2] for r in rows]
    questions = [question(r[0]) for r in rows]
    if int_groups:
        groups = [int(g[1:]) for g in groups]
        schema = pa.schema(
            [pa.field(f.name, pa.int64()) if f.name == "qgroup_id" else f for f in CLEANED_SCHEMA]
        )
    if null_question:
        questions[0] = None
    cleaned = tmp_path / "cleaned.parquet"
    splits = tmp_path / "splits.csv"
    table = pa.table(
        {
            "row_id": [r[0] for r in rows],
            "raw_index": pa.array(range(len(rows)), type=pa.int32()),
            "ticker": [r[1] for r in rows],
            "company_name": [f"Company {r[1]}" for r in rows],
            "filing": ["10-K 2020"] * len(rows),
            "question": questions,
            "answer": ["SECRET ANSWER"] * len(rows),
            "context": [f"context {r[3]}" for r in rows],
            "context_id": [r[3] for r in rows],
            "qgroup_id": groups,
            "is_table": [False] * len(rows),
            "mentions_company": [r[4] for r in rows],
        },
        schema=schema,
    )
    pq.write_table(table, cleaned)
    lines = ["row_id,component,split"] + [f"{r[0]},text,{r[5]}" for r in rows]
    splits.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return cleaned, splits


def run(tmp_path, *extra, rows=ROWS, **dataset):
    cleaned, splits = write_dataset(tmp_path, rows, **dataset)
    out = tmp_path / "out.md"
    argv = ["--cleaned", str(cleaned), "--splits", str(splits), "--out", str(out), *extra]
    return main(argv), out


def table_lines(text):
    return [line for line in text.splitlines() if line.startswith("|")]


def test_dev_run_writes_report_with_hand_computed_means(tmp_path, fakes, capsys):
    """Catches wrong relevant sets (own context only), wrong means, wrong rows or row order."""
    code, out = run(tmp_path, "--skip-build")
    assert code == 0
    text = out.read_text(encoding="utf-8")
    assert text.splitlines()[0] == "# Retrieval evaluation: dev split"
    # filter on, 4 dev queries. Recall@1 (1+0+0+0.5)/4, Recall@5 (1+1+0+0.5)/4, Recall@10 1,
    # MRR (1+1/5+1/7+1)/4; the g5 query has two relevant ids (c5 dev, c6 test).
    oracle = f"| {ORACLE} | 4 | 0.375 | 0.625 | 1.000 | 0.586 |"
    # same 3 mentions rows with the filter on: Recall@1 (1+0+0.5)/3, Recall@5 (1+0+0.5)/3,
    # Recall@10 1, MRR (1+1/7+1)/3.
    on = f"| {ON} | 3 | 0.500 | 0.500 | 1.000 | 0.714 |"
    # filter off, 3 mentions rows. Recall@1 (0+1+0)/3, Recall@5 (1+1+0.5)/3, MRR (1/2+1+1/2)/3.
    off = f"| {OFF} | 3 | 0.333 | 0.833 | 1.000 | 0.667 |"
    expected = [HEADER, "|---|---|---|---|---|---|", oracle, on, off]
    assert table_lines(text) == expected
    assert table_lines(capsys.readouterr().out) == expected


def test_dev_run_searches_only_dev_rows_with_k_10(tmp_path, fakes):
    """Catches searching test rows, a wrong k, wrong ticker arguments or a wrong row subset."""
    run(tmp_path, "--skip-build")
    on = [(question(r), (t,), 10) for r, t in [("r1", "AAA"), ("r2", "AAA"), ("r3", "BBB")]]
    on.append((question("r5"), ("AAA",), 10))
    off = [(question(r), None, 10) for r in ("r1", "r3", "r5")]
    assert sorted(fakes.searches, key=str) == sorted(on + off, key=str)


def test_test_split_run_uses_test_rows_only(tmp_path, fakes):
    """Catches ignoring --split, a hard-coded dev title, or relevant sets limited to the split."""
    code, out = run(tmp_path, "--skip-build", "--split", "test")
    assert code == 0
    text = out.read_text(encoding="utf-8")
    assert text.splitlines()[0] == "# Retrieval evaluation: test split"
    # r4 ranks c4 first; r6 has relevant {c5, c6} (c5 is dev) and ranks c6 first: recall 0.5.
    on = "| {} | 2 | 0.750 | 0.750 | 0.750 | 1.000 |"
    off = f"| {OFF} | 2 | 0.500 | 0.750 | 0.750 | 0.750 |"
    assert table_lines(text)[2:] == [on.format(ORACLE), on.format(ON), off]
    assert {s[0] for s in fakes.searches} == {question("r4"), question("r6")}


def test_dev_report_explains_the_oracle_row_and_has_no_test_note(tmp_path, fakes):
    """Catches a report without the explanation, or the test-split note on the dev split."""
    _, out = run(tmp_path, "--skip-build")
    text = out.read_text(encoding="utf-8")
    assert EXPLANATION in text
    assert "upper bound" in text.split(EXPLANATION)[1]
    assert TEST_NOTE not in text
    assert "ordered by context id" not in text


def test_test_report_carries_the_note_with_the_query_limit_from_the_constant(
    tmp_path, fakes, monkeypatch
):
    """Catches a missing note, a typed 5 s limit, or a note that omits the tie order."""
    monkeypatch.setattr(store, "QUERY_TIMEOUT_S", 7)
    _, out = run(tmp_path, "--skip-build", "--split", "test")
    text = out.read_text(encoding="utf-8")
    assert EXPLANATION in text
    assert TEST_NOTE in text
    assert "ordered by context id" in text
    assert "default 7 s limit per call and no retry" in text


def test_skip_build_does_not_build(tmp_path, fakes):
    """Catches building the index despite --skip-build."""
    run(tmp_path, "--skip-build")
    assert fakes.builds == []


def test_default_builds_index_once_from_cleaned_path(tmp_path, fakes):
    """Catches never building, building twice, or passing a str instead of a Path."""
    run(tmp_path)
    assert fakes.builds == [tmp_path / "cleaned.parquet"]
    assert isinstance(fakes.builds[0], Path)


def test_setting_without_queries_shows_n_a(tmp_path, fakes):
    """Catches a ZeroDivisionError or 0.000 for a setting with no queries."""
    rows = [r for r in ROWS if r[0] in ("r2", "r4")]
    code, out = run(tmp_path, "--skip-build", rows=rows)
    assert code == 0
    text = out.read_text(encoding="utf-8")
    assert f"| {OFF} | 0 | n/a | n/a | n/a | n/a |" in text
    assert f"| {ON} | 0 | n/a | n/a | n/a | n/a |" in text
    assert f"| {ORACLE} | 1 | 0.000 | 1.000 | 1.000 | 0.200 |" in text


def test_answer_column_is_never_read(tmp_path, fakes, monkeypatch):
    """Catches loading the whole parquet (including the answer column)."""
    seen = []
    original = pandas.read_parquet

    def spy(*args, **kwargs):
        seen.append(kwargs.get("columns"))
        return original(*args, **kwargs)

    monkeypatch.setattr(pandas, "read_parquet", spy)
    run(tmp_path, "--skip-build")
    assert seen
    for columns in seen:
        assert columns is not None
        assert "answer" not in columns


def test_missing_cleaned_file_prints_one_line_and_returns_1(tmp_path, fakes, capsys):
    """Catches a traceback or a different message for a missing cleaned file."""
    _, splits = write_dataset(tmp_path)
    argv = ["--cleaned", str(tmp_path / "none.parquet"), "--splits", str(splits)]
    assert main([*argv, "--out", str(tmp_path / "o.md")]) == 1
    assert capsys.readouterr().err.splitlines() == [api.CLEANED_MISSING]


def test_missing_splits_file_prints_one_line_and_returns_1(tmp_path, fakes, capsys):
    """Catches a traceback or a wrong message for a missing split file."""
    cleaned, _ = write_dataset(tmp_path)
    argv = ["--cleaned", str(cleaned), "--splits", str(tmp_path / "none.csv")]
    assert main([*argv, "--out", str(tmp_path / "o.md")]) == 1
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith(SPLITS_MISSING_PREFIX)


def test_retrieval_error_prints_its_message_and_returns_1(tmp_path, fakes, capsys):
    """Catches letting RetrievalError escape or printing more than its one-line message."""
    fakes.search_error = store.RetrievalError(RETRIEVAL_ERROR)
    code, _ = run(tmp_path, "--skip-build")
    assert code == 1
    assert capsys.readouterr().err.splitlines() == [RETRIEVAL_ERROR]


def test_int_qgroup_ids_are_scored_like_text_ids(tmp_path, fakes):
    """Catches a lookup of an integer group id in a table keyed by text."""
    code, out = run(tmp_path, "--skip-build", int_groups=True)
    assert code == 0
    assert table_lines(out.read_text(encoding="utf-8"))[2] == (
        f"| {ORACLE} | 4 | 0.375 | 0.625 | 1.000 | 0.586 |"
    )


def test_null_question_is_reported_in_one_line(tmp_path, fakes, capsys):
    """Catches searching for the text None when a question is empty."""
    code, _ = run(tmp_path, "--skip-build", null_question=True)
    assert code == 1
    assert capsys.readouterr().err.splitlines() == [
        "The cleaned dataset has empty values in column question."
    ]


def test_splits_path_that_is_a_directory_reports_unopenable_data(tmp_path, fakes, capsys):
    """Catches an OSError from the data files reported as a malformed file."""
    cleaned, _ = write_dataset(tmp_path)
    folder = tmp_path / "folder"
    folder.mkdir()
    code = main(["--cleaned", str(cleaned), "--splits", str(folder), "--skip-build"])
    assert code == 1
    assert capsys.readouterr().err.splitlines() == [DATA_UNOPENABLE]


def test_unwritable_report_path_prints_one_line_and_returns_1(tmp_path, fakes, capsys):
    """Catches a traceback when the report file cannot be written."""
    cleaned, splits = write_dataset(tmp_path)
    argv = ["--cleaned", str(cleaned), "--splits", str(splits), "--skip-build"]
    assert main([*argv, "--out", str(tmp_path)]) == 1
    assert capsys.readouterr().err.splitlines() == [REPORT_UNWRITABLE]


def test_cleaned_file_that_is_not_parquet_reports_unreadable_data(tmp_path, fakes, capsys):
    """Catches a corrupt Parquet file reported as a path or permission problem."""
    _, splits = write_dataset(tmp_path)
    broken = tmp_path / "broken.parquet"
    broken.write_bytes(b"PAR1" + bytes([255]) * 40 + (40).to_bytes(4, "little") + b"PAR1")
    code = main(["--cleaned", str(broken), "--splits", str(splits), "--skip-build"])
    assert code == 1
    assert capsys.readouterr().err.splitlines() == [DATA_UNREADABLE]


def test_splits_without_split_column_reports_unreadable_data(tmp_path, fakes, capsys):
    """Catches a splits file lacking the split column escaping as a traceback."""
    cleaned, splits = write_dataset(tmp_path)
    splits.write_text("row_id,component\nr1,text\n", encoding="utf-8")
    code = main(["--cleaned", str(cleaned), "--splits", str(splits), "--skip-build"])
    assert code == 1
    assert capsys.readouterr().err.splitlines() == [DATA_UNREADABLE]


ROWS_HEADER = "row_id,split,mode,relevant,ranks"
ROWS_UNWRITABLE = "The rows file cannot be written: choose a --rows file in a writable folder."
# Hand-derived from RANKINGS and ROWS: 1-based positions of each distinct relevant id.
DEV_ROW_LINES = [
    "r1,dev,oracle,1,1",
    "r2,dev,oracle,1,5",
    "r3,dev,oracle,1,7",
    "r5,dev,oracle,2,1;7",
    "r1,dev,on,1,1",
    "r3,dev,on,1,7",
    "r5,dev,on,2,1;7",
    "r1,dev,off,1,2",
    "r3,dev,off,1,1",
    "r5,dev,off,2,2;6",
]
TEST_ROW_LINES = [
    "r4,test,oracle,1,1",
    "r6,test,oracle,2,1",
    "r4,test,on,1,1",
    "r6,test,on,2,1",
    "r4,test,off,1,1",
    "r6,test,off,2,2",
]


def lf_join(lines):
    return "".join(f"{line}{chr(10)}" for line in lines)


def rows_text(path):
    return path.read_bytes().decode("utf-8")


def test_relevant_ranks_takes_first_occurrence_of_each_distinct_relevant_id():
    """Catches ranks of every occurrence, 0-based ranks, and a missing id being invented."""
    assert relevant_ranks(["a", "b", "a", "c"], {"a", "c", "z"}) == (1, 4)


def test_relevant_ranks_is_empty_when_no_relevant_id_is_listed():
    """Catches a placeholder rank or an error for a miss."""
    assert relevant_ranks(["x", "y"], {"a"}) == ()


def test_relevant_ranks_sorts_ascending_and_ranks_past_ten_in_a_long_list():
    """Catches ranks in relevant-set order, or cutting the list it is given at 10."""
    ranked = [f"x{i}" for i in range(1, 11)] + ["b", "a"]
    assert relevant_ranks(ranked, {"a", "b"}) == (11, 12)
    assert relevant_ranks(["b", "q", "a"], ["a", "b"]) == (1, 3)


def test_write_rows_writes_header_lf_and_semicolon_joined_ranks(tmp_path):
    """Catches a wrong header, CRLF, comma-joined ranks, or "()" for an empty tuple."""
    path = tmp_path / "rows.csv"
    rows = [RankRow("a", "oracle", 2, (1, 4)), RankRow("b", "on", 1, ())]
    write_rows(path, "test", rows)
    expected = [ROWS_HEADER, "a,test,oracle,2,1;4", "b,test,on,1,"]
    assert path.read_bytes() == lf_join(expected).encode("utf-8")
    with pytest.raises(dataclasses.FrozenInstanceError):
        rows[0].relevant = 3


def test_rows_file_has_exact_rows_for_the_dev_split(tmp_path, fakes):
    """Catches wrong columns, row count, mode order, 0-based or all-occurrence ranks."""
    path = tmp_path / "rows.csv"
    code, _ = run(tmp_path, "--skip-build", "--rows", str(path))
    assert code == 0
    assert rows_text(path) == lf_join([ROWS_HEADER, *DEV_ROW_LINES])


def test_rows_file_for_the_test_split_names_the_split_and_counts_relevant_ids(tmp_path, fakes):
    """Catches a hard-coded split name and a relevant count limited to the split."""
    path = tmp_path / "rows.csv"
    run(tmp_path, "--skip-build", "--split", "test", "--rows", str(path))
    assert rows_text(path) == lf_join([ROWS_HEADER, *TEST_ROW_LINES])


def test_rows_row_count_is_split_length_plus_twice_the_mentions_rows(tmp_path, fakes):
    """Catches missing off rows or on rows, and mentions_company=False rows in on/off."""
    path = tmp_path / "rows.csv"
    run(tmp_path, "--skip-build", "--rows", str(path))
    lines = rows_text(path).splitlines()[1:]
    assert len(lines) == 4 + 2 * 3
    assert "r2,dev,on,1,5" not in lines
    assert not any(line.startswith("r2,dev,off") for line in lines)


def test_rows_with_no_hit_have_empty_ranks_and_repeats_count_once(tmp_path, fakes, monkeypatch):
    """Catches a placeholder for a miss and the position of a repeated id counted again."""
    monkeypatch.setitem(RANKINGS, (question("r2"), ("AAA",)), ["x1", "x2"])
    monkeypatch.setitem(RANKINGS, (question("r5"), ("AAA",)), ["c5", "c5", "c6"])
    path = tmp_path / "rows.csv"
    run(tmp_path, "--skip-build", "--rows", str(path))
    lines = rows_text(path).splitlines()
    assert "r2,dev,oracle,1," in lines
    assert "r5,dev,oracle,2,1;3" in lines


def mean_cells(lines, mode):
    """Recall@1, 5, 10 and MRR@10 as the rows file defines them, from rows of one mode."""
    parsed = [line.split(",") for line in lines if line.split(",")[2] == mode]
    sums = [0.0, 0.0, 0.0, 0.0]
    for _, _, _, relevant, ranks in parsed:
        found = [int(r) for r in ranks.split(";") if r]
        for i, k in enumerate((1, 5, 10)):
            sums[i] += sum(r <= k for r in found) / int(relevant)
        sums[3] += 1 / min(found) if found else 0.0
    return [f"{total / len(parsed):.3f}" for total in sums]


@pytest.mark.parametrize("split", ["dev", "test"])
def test_means_of_rows_equal_the_printed_table_cells(tmp_path, fakes, capsys, split):
    """Catches rows whose ranks disagree with the table (wrong mode, wrong relevant count)."""
    path = tmp_path / "rows.csv"
    run(tmp_path, "--skip-build", "--split", split, "--rows", str(path))
    table = table_lines(capsys.readouterr().out)[2:]
    lines = rows_text(path).splitlines()[1:]
    for table_line, mode in zip(table, ("oracle", "on", "off"), strict=True):
        cells = [c.strip() for c in table_line.strip("|").split("|")]
        assert cells[2:] == mean_cells(lines, mode)


def test_on_rows_equal_their_oracle_rows_ranks(tmp_path, fakes):
    """Catches on rows built from the unfiltered search."""
    path = tmp_path / "rows.csv"
    run(tmp_path, "--skip-build", "--rows", str(path))
    lines = [line.split(",") for line in rows_text(path).splitlines()[1:]]
    oracle = {c[0]: c[3:] for c in lines if c[2] == "oracle"}
    on = [c for c in lines if c[2] == "on"]
    assert on
    assert all(oracle[c[0]] == c[3:] for c in on)


def test_rows_option_leaves_report_and_printed_table_unchanged(tmp_path, fakes, capsys):
    """Catches a changed report or table with --rows, and a stray file without it."""
    plain = tmp_path / "plain"
    plain.mkdir()
    code, plain_out = run(plain, "--skip-build")
    plain_printed = capsys.readouterr().out
    assert sorted(p.name for p in plain.iterdir()) == ["cleaned.parquet", "out.md", "splits.csv"]
    with_rows = tmp_path / "with"
    with_rows.mkdir()
    rows_path = with_rows / "rows.csv"
    code2, rows_out = run(with_rows, "--skip-build", "--rows", str(rows_path))
    assert code == code2 == 0
    assert rows_out.read_bytes() == plain_out.read_bytes()
    assert capsys.readouterr().out == plain_printed


def test_rows_path_in_missing_folders_creates_them(tmp_path, fakes):
    """Catches a failure when the parent folders of --rows do not exist."""
    path = tmp_path / "deep" / "er" / "rows.csv"
    code, _ = run(tmp_path, "--skip-build", "--rows", str(path))
    assert code == 0
    assert path.is_file()


def test_rows_path_that_is_a_folder_prints_one_line_and_returns_1(tmp_path, fakes, capsys):
    """Catches a traceback or another message when the rows file cannot be written."""
    code, _ = run(tmp_path, "--skip-build", "--rows", str(tmp_path))
    assert code == 1
    err = capsys.readouterr().err
    assert err.splitlines() == [ROWS_UNWRITABLE]
    assert "Traceback" not in err


PACE_INVALID = "--pace must be a finite number, 0 or more."


class PaceSpy:
    """Stands in for paced(): records the interval and whether the run happened inside it."""

    def __init__(self):
        self.intervals = []
        self.active = False

    def __call__(self, interval):
        spy = self
        spy.intervals.append(interval)

        class Block:
            def __enter__(self):
                spy.active = True

            def __exit__(self, *exc):
                spy.active = False
                return False

        return Block()


@pytest.mark.parametrize("value", ["-1", "nan", "inf", "-inf", "abc"])
def test_invalid_pace_prints_the_one_line_exits_1_and_writes_nothing(
    tmp_path, fakes, capsys, value
):
    """Catches accepting nan/inf/negative, a raw float() error, or writing a report anyway."""
    path = tmp_path / "rows.csv"
    code, out = run(tmp_path, "--skip-build", f"--pace={value}", "--rows", str(path))
    assert code == 1
    assert capsys.readouterr().err.splitlines() == [PACE_INVALID]
    assert not out.exists()
    assert not path.exists()
    assert fakes.searches == []


def test_pace_wraps_the_whole_run_in_paced_with_the_given_interval(tmp_path, fakes, monkeypatch):
    """Catches ignoring --pace, pacing only part of the run, or an interval changed on the way."""
    spy = PaceSpy()
    seen = []
    monkeypatch.setattr(cli, "paced", spy)
    original = fakes.search
    monkeypatch.setattr(
        api, "search", lambda *a, **k: (seen.append(spy.active), original(*a, **k))[1]
    )
    code, _ = run(tmp_path, "--skip-build", "--pace", "2.5")
    assert code == 0
    assert spy.intervals == [2.5]
    assert seen and all(seen)
    assert spy.active is False


def test_default_pace_is_zero_so_nothing_is_paced(tmp_path, fakes, monkeypatch):
    """Catches a non-zero default pace that would slow every run."""
    spy = PaceSpy()
    monkeypatch.setattr(cli, "paced", spy)
    run(tmp_path, "--skip-build")
    assert spy.intervals in ([], [0], [0.0])


def test_pacing_ends_when_the_run_fails(tmp_path, fakes, monkeypatch):
    """Catches leaving the store wrapped when a RetrievalError ends the run."""
    original = store.run_query
    fakes.search_error = store.RetrievalError(RETRIEVAL_ERROR)
    code, _ = run(tmp_path, "--skip-build", "--pace", "0.5")
    assert code == 1
    assert store.run_query is original


def test_settings_gives_three_prefixed_modes_in_order_and_the_unprefixed_ones(fakes):
    """Catches a prefix applied to the wrong modes, a different order, or a prefix that sticks."""
    queries = pandas.DataFrame(
        {
            "row_id": ["r1"],
            "ticker": ["AAA"],
            "question": [question("r1")],
            "qgroup_id": ["g1"],
            "context_id": ["c1"],
            "mentions_company": [True],
        }
    )
    relevant = {"g1": {"c1"}}
    scores, rows = cli.settings(queries, relevant, fakes.search, "bm25_")
    assert [r.mode for r in rows] == ["bm25_oracle", "bm25_on", "bm25_off"]
    assert [r.ranks for r in rows] == [(1,), (1,), (2,)]
    assert [s.queries for s in scores] == [1, 1, 1]
    _, plain = cli.settings(queries, relevant, fakes.search, "")
    assert [r.mode for r in plain] == ["oracle", "on", "off"]


def test_row_scores_uses_the_search_it_is_given(fakes):
    """Catches a hard-wired api.search that ignores the search argument."""
    calls = []

    def other(query, tickers=None, k=5):
        calls.append((query, tickers, k))
        return passages("c1")

    rows = pandas.DataFrame({"question": ["q"], "ticker": ["AAA"], "qgroup_id": ["g1"]})
    found = cli.row_scores(rows, {"g1": {"c1"}}, True, other)
    assert calls == [("q", ["AAA"], 10)]
    assert found == [((1.0, 1.0, 1.0, 1.0), (1,))]
    assert fakes.searches == []


DEV_RESULTS = "\n".join(
    [
        "# Retrieval evaluation: dev split",
        "",
        "Models: dense BAAI/bge-small-en-v1.5 + sparse Qdrant/bm25, fused with RRF.",
        "",
        "A retrieved passage is relevant when its context id belongs to any row of the same "
        "question group.",
        "",
        "Recall@k is the share of the relevant passages in the first k results and MRR@10 is "
        "the mean reciprocal rank of the first relevant passage within 10.",
        "",
        HEADER,
        "|---|---|---|---|---|---|",
        f"| {ORACLE} | 4 | 0.375 | 0.625 | 1.000 | 0.586 |",
        f"| {ON} | 3 | 0.500 | 0.500 | 1.000 | 0.714 |",
        f"| {OFF} | 3 | 0.333 | 0.833 | 1.000 | 0.667 |",
        "",
        "The first row uses the dataset's ticker for every question, which the system cannot "
        "know for questions that do not name the company, so it is an upper bound. The second "
        "and third rows compare the ticker filter on and off on the same questions.",
        "",
    ]
)


def test_results_file_is_byte_identical_to_the_committed_layout(tmp_path, fakes):
    """Catches any change of the results file layout, line ends or wording."""
    _, out = run(tmp_path, "--skip-build")
    assert out.read_bytes() == DEV_RESULTS.encode("utf-8")
