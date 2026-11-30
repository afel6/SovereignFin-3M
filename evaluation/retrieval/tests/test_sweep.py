"""Command-line behaviour of the retrieval sweep, with every search replaced by a fake."""

import csv
import math
import re
from collections import Counter, namedtuple
from contextlib import contextmanager

import pytest

from evaluation.retrieval import sweep
from evaluation.retrieval.__main__ import REPORT_UNWRITABLE
from evaluation.retrieval.rows import RankRow, write_rows
from evaluation.retrieval.tests.test_cli import (
    PACE_INVALID,
    ROWS_HEADER,
    ROWS_UNWRITABLE,
    SPLITS_MISSING_PREFIX,
    lf_join,
    passages,
    question,
    rows_text,
    write_dataset,
)
from rag_engine import api, embedding, store

BGE = "Represent this sentence for searching relevant passages: "
SHIPPED_MIN = 0.65
SHIPPED_INSTRUCTION = ""
SCORES_HEADER = "row_id,ticker,right_top,wrong_ticker,wrong_top"
SCORES_UNWRITABLE = (
    "The scores file cannot be written: choose a --scores file in a writable folder."
)
SCORES_UNREADABLE = "A scores file cannot be read: check the --scores file."

# (row_id, ticker, qgroup, context_id, mentions_company, split). Tickers of the whole dataset
# sorted: AAA, BBB, CCC (a test row only), DDD. So wrong(BBB) = CCC (not DDD), wrong(DDD) = AAA.
ROWS = [
    ("d1", "AAA", "g1", "c1", True, "dev"),
    ("d2", "BBB", "g2", "c2", True, "dev"),
    ("d3", "DDD", "g3", "c3", True, "dev"),
    ("t1", "CCC", "g4", "c4", True, "test"),
]
DEV_TICKERS = [("d1", "AAA"), ("d2", "BBB"), ("d3", "DDD")]
DEV_IDS = ("d1", "d2", "d3")
CONTEXT = {question(r[0]): r[3] for r in ROWS}
# Rank of the only relevant context per query, by how the fake ranks it.
RIGHT = {"d1": 1, "d2": 3, "d3": 8, "t1": 1}
WRONG = {"d1": 9, "d2": 2, "d3": 9, "t1": 1}
UNFILTERED = {"d1": 6, "d2": 7, "d3": 5, "t1": 1}
HYBRID_RANK, DENSE_RANK, BM25_RANK, INSTRUCTION_RANK = 1, 2, 3, 7
# Best dense cosine per (question, filter ticker); a pair that is absent has no result.
TOPS = {
    (question("d1"), "AAA"): 0.72,
    (question("d1"), "BBB"): 0.55,
    (question("d2"), "BBB"): 0.62,
    (question("d2"), "CCC"): 0.75,
    (question("d3"), "AAA"): 0.65,
    (question("t1"), "CCC"): 0.9,
    (question("t1"), "DDD"): 0.1,
}

Call = namedtuple("Call", "fn query tickers k state")


def scored(score, ticker="AAA"):
    return api.Passage(context_id="x", ticker=ticker, filing="f", text="t", score=score, row_ids=[])


class Fakes:
    def __init__(self):
        self.calls = []
        self.builds = []
        self.fail = None

    def state(self):
        low, instruction = api.MIN_FILTERED_DENSE_SCORE, embedding.QUERY_INSTRUCTION
        if instruction == BGE and low == -math.inf:
            return "C"
        if instruction == SHIPPED_INSTRUCTION and low == -math.inf:
            return "B"
        if instruction == SHIPPED_INSTRUCTION and low == SHIPPED_MIN:
            return "A"
        return f"unexpected {low} {instruction!r}"

    def rank(self, call):
        row = call.query.split()[-1]
        own = next(r[1] for r in ROWS if r[0] == row)
        if call.fn == "dense_search":
            return DENSE_RANK
        if call.fn == "sparse_search":
            return BM25_RANK
        if call.state == "A":
            return HYBRID_RANK
        if call.state == "C":
            return INSTRUCTION_RANK
        if call.tickers is None:
            return UNFILTERED[row]
        return RIGHT[row] if call.tickers == (own,) else WRONG[row]

    def make(self, fn):
        def search(query, tickers=None, k=5):
            call = Call(fn, query, tuple(tickers) if tickers else None, k, self.state())
            self.calls.append(call)
            if self.fail is not None and self.fail(call):
                raise store.RetrievalError(store.QDRANT_DOWN)
            if fn == "dense_search" and k == 1:
                top = TOPS.get((query, call.tickers[0]))
                # like dense_search: an empty filter falls back to an unfiltered passage
                return [scored(0.9, "OTHER")] if top is None else [scored(top, call.tickers[0])]
            filler = [f"f{i}" for i in range(self.rank(call) - 1)]
            return passages(*filler, CONTEXT[query])

        return search

    def build_index(self, cleaned_parquet):
        self.builds.append(cleaned_parquet)
        return 1

    def in_state(self, state):
        return Counter((c.fn, c.query, c.tickers, c.k) for c in self.calls if c.state == state)


@pytest.fixture
def fakes(monkeypatch):
    fake = Fakes()
    for fn in ("search", "dense_search", "sparse_search"):
        monkeypatch.setattr(api, fn, fake.make(fn))
    monkeypatch.setattr(api, "build_index", fake.build_index)
    monkeypatch.setattr(api, "MIN_FILTERED_DENSE_SCORE", SHIPPED_MIN)
    monkeypatch.setattr(embedding, "QUERY_INSTRUCTION", SHIPPED_INSTRUCTION)
    return fake


def run_sweep(tmp_path, *extra, rows=ROWS):
    cleaned, splits = write_dataset(tmp_path, rows)
    paths = {name: tmp_path / f"{name}.out" for name in ("rows", "scores", "out")}
    argv = ["--cleaned", str(cleaned), "--splits", str(splits)]
    for name, path in paths.items():
        argv += [f"--{name}", str(path)]
    return sweep.main([*argv, *extra]), paths


def dev(mode, ranks):
    return [f"{r},dev,{mode},1,{ranks[r]}" for r in DEV_IDS]


EXPECTED_ROWS = [
    *dev("hybrid", dict.fromkeys(RIGHT, HYBRID_RANK)),
    *dev("dense", dict.fromkeys(RIGHT, DENSE_RANK)),
    *dev("bm25", dict.fromkeys(RIGHT, BM25_RANK)),
    *dev("nofallback_right", RIGHT),
    *dev("nofallback_wrong", WRONG),
    *dev("unfiltered", UNFILTERED),
    *dev("instruction_nofallback", dict.fromkeys(RIGHT, INSTRUCTION_RANK)),
]
EXPECTED_SCORES = [
    SCORES_HEADER,
    "d1,AAA,0.72,BBB,0.55",
    "d2,BBB,0.62,CCC,0.75",
    "d3,DDD,nan,AAA,0.65",
]


def test_run_writes_the_seven_modes_in_order_and_the_scores_file(tmp_path, fakes):
    """Catches a wrong mode order, a mislabelled mode, a wrong rank per mode, a rotation from
    the split's tickers only (BBB would go to DDD), no wrap of the last ticker, a nan that is
    dropped or written other than repr, a rounded float, or CRLF."""
    code, paths = run_sweep(tmp_path)
    assert code == 0
    assert rows_text(paths["rows"]) == lf_join([ROWS_HEADER, *EXPECTED_ROWS])
    assert paths["scores"].read_bytes().decode("utf-8") == lf_join(EXPECTED_SCORES)


def test_pass_a_searches_every_ranker_with_the_dataset_ticker_and_k_10(tmp_path, fakes):
    """Catches a ranker missing from the shipped pass, the wrong ticker, or a k other than 10."""
    run_sweep(tmp_path)
    expected = Counter()
    for r, t in DEV_TICKERS:
        for fn in ("search", "dense_search", "sparse_search"):
            expected[(fn, question(r), (t,), 10)] += 1
    assert fakes.in_state("A") == expected


def test_pass_b_runs_with_no_fallback_and_uses_right_wrong_and_no_filter(tmp_path, fakes):
    """Catches pass B running under the shipped threshold, a wrong ticker that is not the next
    one, an unfiltered search that still filters, and a top score read with a k other than 1."""
    run_sweep(tmp_path)
    expected = Counter()
    for r, right, wrong in (("d1", "AAA", "BBB"), ("d2", "BBB", "CCC"), ("d3", "DDD", "AAA")):
        expected[("search", question(r), (right,), 10)] += 1
        expected[("dense_search", question(r), (right,), 1)] += 1
        expected[("search", question(r), (wrong,), 10)] += 1
        expected[("dense_search", question(r), (wrong,), 1)] += 1
        expected[("search", question(r), None, 10)] += 1
    assert fakes.in_state("B") == expected


def test_pass_c_runs_with_no_fallback_and_the_bge_instruction(tmp_path, fakes):
    """Catches the instruction set in the wrong pass, or only one of the two settings changed."""
    run_sweep(tmp_path)
    expected = Counter(("search", question(r), (t,), 10) for r, t in DEV_TICKERS)
    assert fakes.in_state("C") == expected
    assert not [c for c in fakes.calls if c.state.startswith("unexpected")]


def test_shipped_settings_are_back_after_the_run(tmp_path, fakes):
    """Catches a threshold or an instruction left changed after the passes."""
    run_sweep(tmp_path)
    assert api.MIN_FILTERED_DENSE_SCORE == SHIPPED_MIN
    assert embedding.QUERY_INSTRUCTION == SHIPPED_INSTRUCTION


@pytest.mark.parametrize("failing", ["B", "C"])
def test_shipped_settings_are_back_after_a_search_fails(tmp_path, fakes, capsys, failing):
    """Catches a restore that is skipped when a search raises inside pass B or C."""
    fakes.fail = lambda call: call.state == failing
    code, _ = run_sweep(tmp_path)
    assert code == 1
    assert capsys.readouterr().err.splitlines() == [store.QDRANT_DOWN]
    assert api.MIN_FILTERED_DENSE_SCORE == SHIPPED_MIN
    assert embedding.QUERY_INSTRUCTION == SHIPPED_INSTRUCTION


def test_split_test_searches_only_test_rows(tmp_path, fakes):
    """Catches ignoring --split (dev queries searched, a dev label) or a wrong rotation for a
    ticker (CCC) whose next ticker exists only in the dataset."""
    code, paths = run_sweep(tmp_path, "--split", "test")
    assert code == 0
    assert {c.query for c in fakes.calls} == {question("t1")}
    assert rows_text(paths["rows"]).splitlines()[1] == "t1,test,hybrid,1,1"
    assert paths["scores"].read_text(encoding="utf-8").splitlines()[1] == "t1,CCC,0.9,DDD,0.1"
    first = paths["out"].read_text(encoding="utf-8").splitlines()[0]
    assert first == "# Retrieval tuning sweep: test split"


def test_run_never_builds_the_index(tmp_path, fakes):
    """Catches building the index before searching."""
    run_sweep(tmp_path)
    assert fakes.builds == []


def test_pace_is_applied_around_the_searches(tmp_path, fakes, monkeypatch):
    """Catches --pace parsed but never passed on, or applied after the searches."""
    seen = []

    @contextmanager
    def recording(interval):
        seen.append(("enter", interval, len(fakes.calls)))
        yield
        seen.append(("exit", interval, len(fakes.calls)))

    monkeypatch.setattr(sweep, "paced", recording)
    run_sweep(tmp_path, "--pace", "0.5")
    assert seen == [("enter", 0.5, 0), ("exit", 0.5, len(fakes.calls))]


@pytest.mark.parametrize("value", ["-1", "nan", "inf", "abc"])
def test_invalid_pace_prints_one_line_and_returns_1(tmp_path, fakes, capsys, value):
    """Catches a negative, nan or infinite pace accepted, or a traceback for text."""
    code, _ = run_sweep(tmp_path, "--pace", value)
    assert code == 1
    assert capsys.readouterr().err.splitlines() == [PACE_INVALID]
    assert fakes.calls == []


# Report inputs built by hand: ranks per mode of the dev queries d1, d2, d3.
REPORT_RANKS = {
    "hybrid": dict.fromkeys(DEV_IDS, HYBRID_RANK),
    "dense": dict.fromkeys(DEV_IDS, DENSE_RANK),
    "bm25": dict.fromkeys(DEV_IDS, BM25_RANK),
    "nofallback_right": RIGHT,
    "nofallback_wrong": WRONG,
    "unfiltered": UNFILTERED,
    "instruction_nofallback": dict.fromkeys(DEV_IDS, INSTRUCTION_RANK),
}


def write_inputs(tmp_path, scores=EXPECTED_SCORES):
    rows = [
        RankRow(r, mode, 1, (ranks[r],)) for mode, ranks in REPORT_RANKS.items() for r in DEV_IDS
    ]
    rows_path, scores_path = tmp_path / "rows.csv", tmp_path / "scores.csv"
    write_rows(rows_path, "dev", rows)
    scores_path.write_text("\n".join(scores) + "\n", encoding="utf-8")
    return rows_path, scores_path


def report_only(tmp_path, *extra, scores=EXPECTED_SCORES):
    rows_path, scores_path = write_inputs(tmp_path, scores)
    out = tmp_path / "report.md"
    argv = ["--report-only", "--rows", str(rows_path), "--scores", str(scores_path)]
    code = sweep.main([*argv, "--out", str(out), *extra])
    return code, out, rows_path, scores_path


def section(text, title):
    lines = text.splitlines()
    start = lines.index(title) + 1
    end = next((i for i in range(start, len(lines)) if lines[i].startswith("## ")), len(lines))
    return [line for line in lines[start:end] if line]


def test_report_only_renders_from_the_files_without_any_search(tmp_path, fakes, capsys):
    """Catches a report-only run that searches, builds, or needs the cleaned and split files."""
    code, out, _, _ = report_only(tmp_path)
    assert code == 0
    assert fakes.calls == [] and fakes.builds == []
    assert out.is_file()
    assert capsys.readouterr().out.strip() == f"Sweep report written to {out.as_posix()}"


def test_report_of_a_run_equals_report_only_of_its_files(tmp_path, fakes):
    """Catches a report that uses numbers held in memory instead of the two files."""
    _, paths = run_sweep(tmp_path)
    first = paths["out"].read_bytes()
    fakes.fail = lambda call: True
    again = tmp_path / "again.md"
    argv = ["--report-only", "--rows", str(paths["rows"]), "--scores", str(paths["scores"])]
    assert sweep.main([*argv, "--out", str(again)]) == 0
    assert again.read_bytes() == first


def test_report_title_intro_and_sources_line(tmp_path, fakes):
    """Catches a hard-coded split in the title, an intro without the two dates, a ranker
    comparison presented as a choice, or a Sources line without the paths as given."""
    for split in ("dev", "test"):
        code, out, rows_path, scores_path = report_only(tmp_path, "--split", split)
        assert code == 0
        text = out.read_text(encoding="utf-8")
        assert text.splitlines()[0] == f"# Retrieval tuning sweep: {split} split"
        other = "test" if split == "dev" else "dev"
        assert f"repeats on the {split} split" in text
        assert f"queries of the {split} split were used" in text
        assert f"the {other} split" not in text
        assert "never swept on data" in text and "only data on it" in text
    assert "2026-11-25" in text and "2026-11-26" in text
    assert "0.65" in text and "no query instruction" in text
    assert "chose nothing" in text
    assert text.splitlines()[-1] == (
        f"Rows: {rows_path.as_posix()}; dense top cosines: {scores_path.as_posix()}."
    )


def test_dev_report_has_no_test_split_wording_beyond_the_intro(tmp_path, fakes):
    """Catches a report that names the test split or its results outside the intro sentence."""
    _, out, _, _ = report_only(tmp_path)
    body = out.read_text(encoding="utf-8").splitlines()[:-1]
    text = "\n".join(body).lower().replace("test-split numbers", "").replace("test-split query", "")
    assert "test" not in text


def test_rankers_table_has_the_five_modes_labels_and_hand_computed_means(tmp_path, fakes):
    """Catches a missing or reordered mode, a wrong label, nofallback_wrong or unfiltered shown
    in the table, or a mean computed with another k."""
    _, out, _, _ = report_only(tmp_path)
    lines = section(out.read_text(encoding="utf-8"), "## Rankers and query instruction")
    one, zero = "1.000 [1.000, 1.000]", "0.000 [0.000, 0.000]"
    assert lines[:2] == [
        "| Ranker | Setting | Queries | Recall@1 | Recall@5 | Recall@10 | MRR@10 |",
        "|---|---|---|---|---|---|---|",
    ]
    head = "| hybrid (RRF) | threshold 0.65 (shipped) | 3 |"
    assert lines[2] == f"{head} {one} | {one} | {one} | {one} |"
    mrr = "0.500 [0.500, 0.500]"
    assert lines[3] == f"| dense | threshold 0.65 | 3 | {zero} | {one} | {one} | {mrr} |"
    mrr = "0.333 [0.333, 0.333]"
    assert lines[4] == f"| BM25 | threshold 0.65 | 3 | {zero} | {one} | {one} | {mrr} |"
    assert lines[5].startswith("| hybrid (RRF) | no fallback, no instruction | 3 | ")
    # ranks 1, 3, 8: Recall@1 1/3, Recall@5 2/3, Recall@10 1, MRR (1 + 1/3 + 1/8) / 3.
    assert re.findall(r"(\d\.\d{3}) \[", lines[5]) == ["0.333", "0.667", "1.000", "0.486"]
    head = "| hybrid (RRF) | no fallback, BGE query instruction | 3 |"
    assert lines[6] == f"{head} {zero} | {zero} | {one} | 0.143 [0.143, 0.143] |"
    assert len(lines) == 7


def test_threshold_table_matches_hand_computed_shares_and_recall(tmp_path, fakes):
    """Catches `>` instead of `>=` at the threshold (the 0.65 and 0.75 wrong-ticker tops sit on
    it), a nan top that does not fall back, fallback ranks taken from the wrong mode, a wrong
    grid, a missing shipped label, and Recall@5 of the right and wrong columns swapped."""
    _, out, _, _ = report_only(tmp_path)
    lines = section(out.read_text(encoding="utf-8"), "## Fallback threshold")
    assert lines[:7] == [
        "| Threshold | Right-ticker fallback | Wrong-ticker fallback | Recall@5 right ticker "
        "| Recall@5 wrong ticker |",
        "|---|---|---|---|---|",
        "| 0.50 | 0.333 | 0.000 | 1.000 | 0.333 |",
        "| 0.60 | 0.333 | 0.333 | 1.000 | 0.333 |",
        "| 0.65 (shipped) | 0.667 | 0.333 | 0.667 | 0.333 |",
        "| 0.70 | 0.667 | 0.667 | 0.667 | 0.667 |",
        "| 0.75 | 1.000 | 0.667 | 0.333 | 0.667 |",
    ]


def test_percentile_line_has_the_p1_to_p99_points_of_the_finite_tops(tmp_path, fakes):
    """Catches percentiles that include nan, other percentile points, swapped right and wrong
    tickers, or a different rounding."""
    _, out, _, _ = report_only(tmp_path)
    lines = section(out.read_text(encoding="utf-8"), "## Fallback threshold")
    line = next(
        x for x in lines if not x.startswith("|") and "right ticker" in x and "wrong ticker" in x
    )
    # right tops 0.62, 0.72 (the nan is left out): p1 0.621, p5 0.625, p10 0.63, p50 0.67.
    # wrong tops 0.55, 0.65, 0.75: p50 0.65, p90 0.73, p95 0.74, p99 0.748.
    expected = ["0.621", "0.625", "0.630", "0.670", "0.650", "0.730", "0.740", "0.748"]
    assert re.findall(r"\d\.\d{3}", line) == expected
    assert line.index("right ticker") < line.index("wrong ticker")
    assert re.findall(r"p\d+", line) == ["p1", "p5", "p10", "p50", "p50", "p90", "p95", "p99"]


def test_scores_row_missing_from_the_rows_prints_one_line_and_returns_1(tmp_path, fakes, capsys):
    """Catches a KeyError traceback for a scores row_id that the rows file lacks."""
    code, _, _, _ = report_only(tmp_path, scores=[*EXPECTED_SCORES, "zz,AAA,0.5,BBB,0.5"])
    assert code == 1
    err = capsys.readouterr().err
    assert len(err.splitlines()) == 1 and "Traceback" not in err


def test_missing_rows_file_in_report_only_prints_one_line_and_returns_1(tmp_path, fakes, capsys):
    """Catches a traceback for a rows file that does not exist."""
    _, scores_path = write_inputs(tmp_path)
    argv = ["--report-only", "--rows", str(tmp_path / "none.csv"), "--scores", str(scores_path)]
    assert sweep.main([*argv, "--out", str(tmp_path / "o.md")]) == 1
    err = capsys.readouterr().err.splitlines()
    assert len(err) == 1 and err[0].startswith("A rows file cannot be read")


def test_missing_scores_file_in_report_only_prints_one_line_and_returns_1(tmp_path, fakes, capsys):
    """Catches a traceback for a scores file that does not exist or is not a scores file."""
    rows_path, _ = write_inputs(tmp_path)
    for scores in (tmp_path / "none.csv", rows_path):
        argv = ["--report-only", "--rows", str(rows_path), "--scores", str(scores)]
        assert sweep.main([*argv, "--out", str(tmp_path / "o.md")]) == 1
        assert capsys.readouterr().err.splitlines() == [SCORES_UNREADABLE]


def test_missing_cleaned_and_splits_files_print_one_line_and_return_1(tmp_path, fakes, capsys):
    """Catches a traceback or another message for a missing input of a run."""
    cleaned, splits = write_dataset(tmp_path, ROWS)
    assert sweep.main(["--cleaned", str(tmp_path / "none"), "--splits", str(splits)]) == 1
    assert capsys.readouterr().err.splitlines() == [api.CLEANED_MISSING]
    assert sweep.main(["--cleaned", str(cleaned), "--splits", str(tmp_path / "none")]) == 1
    err = capsys.readouterr().err.splitlines()
    assert len(err) == 1 and err[0].startswith(SPLITS_MISSING_PREFIX)
    assert fakes.calls == []


def test_retrieval_error_prints_its_message_and_writes_no_files(tmp_path, fakes, capsys):
    """Catches a RetrievalError that escapes, or files written from a half-finished run."""
    fakes.fail = lambda call: True
    code, paths = run_sweep(tmp_path)
    assert code == 1
    assert capsys.readouterr().err.splitlines() == [store.QDRANT_DOWN]
    assert not any(p.exists() for p in paths.values())


@pytest.mark.parametrize(
    ("name", "message"),
    [("rows", ROWS_UNWRITABLE), ("scores", SCORES_UNWRITABLE), ("out", REPORT_UNWRITABLE)],
)
def test_unwritable_output_prints_its_one_line_and_returns_1(
    tmp_path, fakes, capsys, name, message
):
    """Catches a traceback, or the message of another output, for an output that is a folder."""
    cleaned, splits = write_dataset(tmp_path, ROWS)
    argv = ["--cleaned", str(cleaned), "--splits", str(splits)]
    for other in ("rows", "scores", "out"):
        target = tmp_path if other == name else tmp_path / f"{other}.out"
        argv += [f"--{other}", str(target)]
    assert sweep.main(argv) == 1
    err = capsys.readouterr().err
    assert err.splitlines() == [message]
    assert "Traceback" not in err


def test_scores_field_over_the_csv_limit_prints_one_line_and_returns_1(tmp_path, fakes, capsys):
    """Catches a csv.Error traceback for a scores field longer than the csv field limit."""
    long_field = "x" * (csv.field_size_limit() + 1)
    scores = [SCORES_HEADER, f"d1,AAA,{long_field},BBB,0.5"]
    code, _, _, _ = report_only(tmp_path, scores=scores)
    assert code == 1
    assert capsys.readouterr().err.splitlines() == [SCORES_UNREADABLE]


@pytest.mark.parametrize("bad", ["0,", "1,0"])
def test_rows_with_a_zero_relevant_count_or_rank_give_one_line_in_report_only(
    tmp_path, fakes, capsys, bad
):
    """Catches a ZeroDivisionError traceback for a rows file with relevant 0 or a rank 0."""
    rows_path, scores_path = write_inputs(tmp_path)
    lines = rows_path.read_text(encoding="utf-8").splitlines()
    lines[1] = f"d1,dev,hybrid,{bad}"
    rows_path.write_text(lf_join(lines), encoding="utf-8")
    argv = ["--report-only", "--rows", str(rows_path), "--scores", str(scores_path)]
    assert sweep.main([*argv, "--out", str(tmp_path / "o.md")]) == 1
    err = capsys.readouterr().err
    assert len(err.splitlines()) == 1 and err.startswith("A rows file cannot be read")
