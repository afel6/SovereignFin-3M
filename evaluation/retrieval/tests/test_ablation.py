"""Dense-only and BM25-only evaluation runs, with every search function replaced."""

import pytest

from evaluation.retrieval import ablation
from evaluation.retrieval.ablation import main
from evaluation.retrieval.tests.test_cli import (
    DEV_ROW_LINES,
    HEADER,
    PACE_INVALID,
    RANKINGS,
    RETRIEVAL_ERROR,
    ROWS,
    ROWS_HEADER,
    ROWS_UNWRITABLE,
    SPLITS_MISSING_PREFIX,
    TEST_ROW_LINES,
    PaceSpy,
    lf_join,
    passages,
    table_lines,
    write_dataset,
)
from rag_engine import api, store

BM25_SHIFT = "nope"


class Fakes:
    """Dense returns the shared rankings; BM25 returns them one place lower."""

    def __init__(self):
        self.calls = []
        self.error = None

    def dense(self, query, tickers=None, k=5):
        return self._serve("dense", query, tickers, k, [])

    def sparse(self, query, tickers=None, k=5):
        return self._serve("bm25", query, tickers, k, [BM25_SHIFT])

    def _serve(self, who, query, tickers, k, lead):
        if self.error is not None:
            raise self.error
        key = tuple(tickers) if tickers else None
        self.calls.append((who, query, key, k))
        return passages(*lead, *RANKINGS[(query, key)])


def forbidden(*args, **kwargs):
    raise AssertionError("the hybrid search or the index builder must not be called")


@pytest.fixture
def fakes(monkeypatch):
    fake = Fakes()
    monkeypatch.setattr(api, "dense_search", fake.dense)
    monkeypatch.setattr(api, "sparse_search", fake.sparse)
    monkeypatch.setattr(api, "search", forbidden)
    monkeypatch.setattr(api, "build_index", forbidden)
    # RANKERS holds the functions it was imported with, so point it at the fakes too.
    monkeypatch.setattr(ablation, "RANKERS", (("dense", fake.dense), ("bm25", fake.sparse)))
    return fake


def run(tmp_path, *extra, rows=ROWS):
    cleaned, splits = write_dataset(tmp_path, rows)
    out = tmp_path / "ablation_rows.csv"
    argv = ["--cleaned", str(cleaned), "--splits", str(splits), "--rows", str(out), *extra]
    return main(argv), out


def prefixed(lines, prefix):
    return [
        line.replace(",oracle,", f",{prefix}oracle,")
        .replace(",on,", f",{prefix}on,")
        .replace(",off,", f",{prefix}off,")
        for line in lines
    ]


# BM25 ranks are the dense ranks plus one: the fake puts one unrelated id first.
BM25_DEV = [
    "r1,dev,bm25_oracle,1,2",
    "r2,dev,bm25_oracle,1,6",
    "r3,dev,bm25_oracle,1,8",
    "r5,dev,bm25_oracle,2,2;8",
    "r1,dev,bm25_on,1,2",
    "r3,dev,bm25_on,1,8",
    "r5,dev,bm25_on,2,2;8",
    "r1,dev,bm25_off,1,3",
    "r3,dev,bm25_off,1,2",
    "r5,dev,bm25_off,2,3;7",
]


def test_dev_rows_file_holds_six_modes_in_order_with_each_ranker_own_ranks(tmp_path, fakes):
    """Catches a wrong mode order or name, both rankers sharing one function, or a missing mode."""
    code, out = run(tmp_path, "--split", "dev")
    assert code == 0
    dense = prefixed(DEV_ROW_LINES, "dense_")
    assert out.read_bytes().decode("utf-8") == lf_join([ROWS_HEADER, *dense, *BM25_DEV])


def test_default_split_is_test(tmp_path, fakes):
    """Catches a default split of dev."""
    code, out = run(tmp_path)
    assert code == 0
    lines = out.read_text(encoding="utf-8").splitlines()[1:]
    assert lines[: len(TEST_ROW_LINES)] == prefixed(TEST_ROW_LINES, "dense_")
    assert {line.split(",")[1] for line in lines} == {"test"}


def test_dense_function_serves_dense_modes_and_sparse_serves_bm25_and_search_is_never_called(
    tmp_path, fakes
):
    """Catches swapped rankers, a hybrid search() call, or building the index."""
    run(tmp_path, "--split", "dev")
    on = [
        (question, (t,), 10)
        for question, t in [
            ("question r1", "AAA"),
            ("question r2", "AAA"),
            ("question r3", "BBB"),
            ("question r5", "AAA"),
        ]
    ]
    off = [(f"question {r}", None, 10) for r in ("r1", "r3", "r5")]
    expected = sorted(on + off, key=str)
    for who in ("dense", "bm25"):
        served = [call[1:] for call in fakes.calls if call[0] == who]
        assert sorted(served, key=str) == expected


def test_table_has_header_and_six_settings_with_hand_computed_means(tmp_path, fakes, capsys):
    """Catches a table of three settings, or means mixed up between the two rankers."""
    run(tmp_path, "--split", "dev")
    lines = table_lines(capsys.readouterr().out)
    assert lines[:2] == [HEADER, "|---|---|---|---|---|---|"]
    cells = [[c.strip() for c in line.strip("|").split("|")][1:] for line in lines[2:]]
    assert cells == [
        ["4", "0.375", "0.625", "1.000", "0.586"],
        ["3", "0.500", "0.500", "1.000", "0.714"],
        ["3", "0.333", "0.833", "1.000", "0.667"],
        ["4", "0.000", "0.375", "1.000", "0.323"],
        ["3", "0.000", "0.500", "1.000", "0.375"],
        ["3", "0.000", "0.833", "1.000", "0.389"],
    ]


def test_default_rows_path_is_rows_split_ablation_csv(tmp_path, fakes, monkeypatch):
    """Catches a wrong default rows file name or not creating its folder."""
    cleaned, splits = write_dataset(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert main(["--cleaned", str(cleaned), "--splits", str(splits)]) == 0
    assert (tmp_path / "evaluation" / "retrieval" / "rows_test_ablation.csv").is_file()


def test_missing_files_and_retrieval_error_print_one_line_and_exit_1(tmp_path, fakes, capsys):
    """Catches a traceback or a different message for a missing cleaned or split file."""
    cleaned, splits = write_dataset(tmp_path)
    assert main(["--cleaned", str(tmp_path / "none.parquet"), "--splits", str(splits)]) == 1
    assert capsys.readouterr().err.splitlines() == [api.CLEANED_MISSING]
    assert main(["--cleaned", str(cleaned), "--splits", str(tmp_path / "none.csv")]) == 1
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith(SPLITS_MISSING_PREFIX)


def test_retrieval_error_prints_its_message_exits_1_and_writes_no_rows(tmp_path, fakes, capsys):
    """Catches letting the error escape, or writing a partial rows file."""
    fakes.error = store.RetrievalError(RETRIEVAL_ERROR)
    code, out = run(tmp_path)
    assert code == 1
    assert capsys.readouterr().err.splitlines() == [RETRIEVAL_ERROR]
    assert not out.exists()


def test_unwritable_rows_path_prints_one_line_and_exits_1(tmp_path, fakes, capsys):
    """Catches a traceback when the rows file cannot be written."""
    cleaned, splits = write_dataset(tmp_path)
    argv = ["--cleaned", str(cleaned), "--splits", str(splits), "--rows", str(tmp_path)]
    assert main(argv) == 1
    assert capsys.readouterr().err.splitlines() == [ROWS_UNWRITABLE]


@pytest.mark.parametrize("value", ["-1", "nan", "inf"])
def test_invalid_pace_prints_the_one_line_exits_1_and_writes_nothing(
    tmp_path, fakes, capsys, value
):
    """Catches a missing --pace check, or work done before the check."""
    code, out = run(tmp_path, f"--pace={value}")
    assert code == 1
    assert capsys.readouterr().err.splitlines() == [PACE_INVALID]
    assert not out.exists()
    assert fakes.calls == []


def test_pace_wraps_the_run_in_paced(tmp_path, fakes, monkeypatch):
    """Catches ignoring --pace in the ablation run."""
    spy = PaceSpy()
    monkeypatch.setattr(ablation, "paced", spy)
    seen = []
    original = fakes.dense
    monkeypatch.setattr(
        ablation,
        "RANKERS",
        (("dense", lambda *a, **k: (seen.append(spy.active), original(*a, **k))[1]),),
    )
    code, _ = run(tmp_path, "--pace", "1.5")
    assert code == 0
    assert spy.intervals == [1.5]
    assert seen and all(seen)


def test_rankers_are_the_dense_and_the_bm25_only_api_functions_in_that_order():
    """Catches a ranker list that uses the hybrid search or lists BM25 first."""
    assert ablation.RANKERS == (("dense", api.dense_search), ("bm25", api.sparse_search))
