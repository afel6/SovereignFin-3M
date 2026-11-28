"""Tests for the two-source and database sections of results.md and the held-out exclusions."""

import importlib.util
from pathlib import Path

from evaluation.core import metrics, sets

_SPEC = importlib.util.spec_from_file_location(
    "report_test_helpers", Path(__file__).with_name("test_report.py")
)
helpers = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(helpers)
make_q, make_row = helpers.make_q, helpers.make_row
section_of, table_rows = helpers.section_of, helpers.table_rows

_SCORING_SPEC = importlib.util.spec_from_file_location(
    "scoring_test_helpers", Path(__file__).with_name("test_scoring.py")
)
scoring_helpers = importlib.util.module_from_spec(_SCORING_SPEC)
_SCORING_SPEC.loader.exec_module(scoring_helpers)
LATE, late_ids = scoring_helpers.LATE, scoring_helpers.late_ids

BASELINE_SENTENCE = (
    "The dense baseline searches 10-K passages only and has no route to the ERP database: its ERP "
    "part can be right only by chance, so its two-source score is a floor for single-source "
    "retrieval, not a competitor."
)
IN_SAMPLE_SENTENCE = (
    "The 15 SQL and 15 anomaly questions of questions.csv are the questions the routing rules were "
    "written on; the anomaly routing and answer change was made after the first run missed 5 of "
    "these 15: their scores are in-sample."
)
BOTH = "The 10-K reports $100 million; another source, the ERP records, shows $5,000."
ONLY_TENK = "It was $100 million."


def ci_text(hits, n):
    low, high = metrics.wilson(hits, n)
    return f"{hits}/{n}", f"{low:.3f}", f"{high:.3f}"


# --- two-source section -----------------------------------------------------------------


def two_source_dataset():
    core = [make_q(c, gold_number=100.0, gold_answer="100", gold_ids=("g",)) for c in ("c1", "c2")]
    two = [
        make_q(
            w,
            kind="two_source",
            source=src,
            gold_number=1e8,
            gold_answer="$100 million",
            gold_ids=("a",),
            part_b_number=5000.0,
            part_b_ids=("b",),
        )
        for w, src in (("w1", "c1"), ("w2", "c2"), ("w3", "c1"))
    ]
    system = [
        make_row("c1", answer="100"),
        make_row("c2", answer="999"),
        make_row("w1", kind="two_source", answer=BOTH, cited=("a", "b"), latency=1000),
        make_row("w2", kind="two_source", answer=BOTH, cited=("a",), latency=2000),
        make_row("w3", kind="two_source", answer=ONLY_TENK, cited=("a", "b"), latency=3000),
    ]
    baseline = [
        make_row("c1", arm="baseline", answer="100"),
        make_row("w1", arm="baseline", kind="two_source", answer=ONLY_TENK, cited=("a",)),
    ]
    return core + two, system + baseline


def test_two_source_table_counts_each_part_per_arm(tmp_path):
    """Fails if a column counts another part, both right needs the citations, or the 'both right
    and cited' cell lacks its k/n and Wilson interval."""
    qs, rows = two_source_dataset()
    helpers.run_report(tmp_path, qs, rows)
    sec = section_of(helpers.md_of(tmp_path), "two-source")
    system, baseline = table_rows(sec)
    assert [system["arm"], baseline["arm"]] == ["system", "baseline"]
    assert list(system) == [
        "arm",
        "n",
        "10-K part right",
        "10-K part cited",
        "ERP part right",
        "ERP part cited",
        "both right",
        "both right and cited",
        "p50 ms",
        "p95 ms",
    ]
    assert list(system.values())[:7] == ["system", "3", "3/3", "3/3", "2/3", "2/3", "2/3"]
    kn, low, high = ci_text(1, 3)
    assert system["both right and cited"].startswith(kn)
    assert low in system["both right and cited"]
    assert high in system["both right and cited"]
    assert (system["p50 ms"], system["p95 ms"]) == ("2000", "2900")
    assert list(baseline.values())[:7] == ["baseline", "1", "1/1", "1/1", "0/1", "0/1", "0/1"]
    assert baseline["both right and cited"].startswith("0/1")


def test_baseline_sentence_is_printed_exactly_and_only_with_baseline_rows(tmp_path):
    """Fails if the sentence is reworded, always printed, or never printed."""
    qs, rows = two_source_dataset()
    helpers.run_report(tmp_path, qs, rows)
    assert BASELINE_SENTENCE in section_of(helpers.md_of(tmp_path), "two-source")
    system_only = [r for r in rows if r["arm"] == "system"]
    helpers.run_report(tmp_path, qs, system_only)
    assert BASELINE_SENTENCE not in helpers.md_of(tmp_path)


def test_tenk_part_alone_is_set_against_the_same_part_inside_the_two_source_question(tmp_path):
    """Fails if the two counts are swapped, taken from the wrong arm or over other questions.

    System: core c1 right, c2 wrong -> alone over (w1,w2,w3) = c1,c2,c1 = 2/3; inside = 3/3."""
    qs, rows = two_source_dataset()
    helpers.run_report(tmp_path, qs, rows)
    sec = section_of(helpers.md_of(tmp_path), "two-source")
    lines = [ln for ln in sec.splitlines() if ln.startswith("- ")]
    system = next(ln for ln in lines if "system" in ln and "baseline" not in ln)
    baseline = next(ln for ln in lines if "baseline" in ln)
    assert system.index("2/3") < system.index("3/3")
    assert baseline.count("1/1") == 2


def test_without_two_source_rows_the_section_says_no_rows_yet(tmp_path):
    qs = [make_q("t1", gold_number=1.0, gold_answer="1")]
    helpers.run_report(tmp_path, qs, [make_row("t1", answer="1")])
    assert section_of(helpers.md_of(tmp_path), "two-source").strip() == "No rows yet."


# --- database section -------------------------------------------------------------------


def database_dataset():
    sql = [make_q(f"s{i}", kind="sql", gold_ids=late_ids(4), gold_answer="x") for i in range(3)]
    anomaly = [
        make_q("a1", kind="anomaly", gold_number=9.0, gold_answer="9", gold_ids=("x1",)),
        make_q("a2", kind="anomaly", gold_ids=("y1", "y2", "y3")),
    ]
    held = [
        make_q("h1", kind="heldout_sql", ticker="ZZH", gold_ids=late_ids(10), gold_answer="x"),
        make_q("h2", kind="heldout_anomaly", ticker="ZZH2", gold_ids=("z1",)),
    ]
    rows = [
        make_row(
            "s0", kind="sql", answer="Showing 4 of 4 rows", cited=late_ids(4)[:2], latency=1000
        ),
        make_row(
            "s1",
            kind="sql",
            answer="2 rows",
            cited=(late_ids(4)[0], "late_payments:X:v1"),
            latency=2000,
        ),
        make_row("s2", kind="sql", answer="none", cited=(f"{LATE}empty",), latency=3000),
        make_row("s0", arm="baseline", kind="sql", answer="x", cited=late_ids(4)),
        make_row("a1", kind="anomaly", answer="9", cited=("x1",)),
        make_row("a2", kind="anomaly", answer="n", cited=("q",)),
        make_row("h1", kind="heldout_sql", answer="Showing 5 of 10 rows", cited=late_ids(10)[:5]),
        make_row("h2", kind="heldout_anomaly", answer="n", cited=("z1",)),
    ]
    return sql + anomaly + held, rows


def db_rows(tmp_path):
    qs, rows = database_dataset()
    helpers.run_report(tmp_path, qs, rows)
    sec = section_of(helpers.md_of(tmp_path), "database")
    return sec, {r["kind"]: r for r in table_rows(sec)}


def test_database_table_has_one_system_row_per_kind_in_order(tmp_path):
    """Fails if a kind is missing, baseline rows enter a count, or kinds are out of order."""
    sec, by_kind = db_rows(tmp_path)
    assert list(by_kind) == ["sql", "anomaly", "heldout_sql", "heldout_anomaly"]
    head = list(by_kind["sql"])
    assert head == [
        "kind",
        "n",
        "numeric n",
        "numeric match",
        "cite correct",
        "list n",
        "list precision",
        "list recall",
        "total correct",
        "p50 ms",
        "p95 ms",
    ]
    assert by_kind["sql"]["n"] == "3"


def test_sql_list_row_values_precision_recall_total_and_wilson(tmp_path):
    """Fails if precision is averaged over rows with nothing listed, recall skips them, the total
    is counted over all rows, or the cite cell lacks k/n or the interval.

    Rows: precision 1.0 and 0.5 (third lists nothing); recall 0.5, 0.25, 0; totals 1/3."""
    _, by_kind = db_rows(tmp_path)
    sql = by_kind["sql"]
    assert (sql["numeric n"], sql["numeric match"]) == ("0", "n/a")
    kn, low, high = ci_text(2, 3)
    assert sql["cite correct"].startswith(kn)
    assert low in sql["cite correct"]
    assert high in sql["cite correct"]
    assert (sql["list n"], sql["list precision"], sql["list recall"]) == ("3", "0.750", "0.250")
    assert sql["total correct"] == "1/3"
    assert (sql["p50 ms"], sql["p95 ms"]) == ("2000", "2900")


def test_anomaly_and_heldout_rows(tmp_path):
    _, by_kind = db_rows(tmp_path)
    anomaly = by_kind["anomaly"]
    assert (anomaly["n"], anomaly["numeric n"], anomaly["numeric match"]) == ("2", "1", "1.000")
    assert anomaly["cite correct"].startswith("1/2")
    assert anomaly["list n"] == "0"
    held = by_kind["heldout_sql"]
    assert (held["list n"], held["list precision"], held["list recall"]) == ("1", "1.000", "0.500")
    assert held["total correct"] == "1/1"
    assert by_kind["heldout_anomaly"]["cite correct"].startswith("1/1")


def test_in_sample_note_is_printed_exactly_for_the_core_database_questions(tmp_path):
    """Fails if the sentence is reworded, or printed when only held-out questions exist."""
    sec, _ = db_rows(tmp_path)
    assert IN_SAMPLE_SENTENCE in sec
    held = [make_q("h1", kind="heldout_sql", ticker="ZZH", gold_ids=late_ids(2), gold_answer="x")]
    helpers.run_report(tmp_path, held, [make_row("h1", kind="heldout_sql")])
    assert IN_SAMPLE_SENTENCE not in helpers.md_of(tmp_path)


def test_held_out_note_lists_the_held_out_tickers_and_every_excluded_company(tmp_path):
    """Fails if the note lists the core tickers, drops an excluded ticker or the wording claim."""
    sec, _ = db_rows(tmp_path)
    (line,) = [ln for ln in sec.splitlines() if "ZZH" in ln]
    assert "ZZH2" in line
    assert "AAA" not in line
    assert "without access to the routing rules or prompts" in line
    for ticker in sets.HELDOUT_EXCLUDED:
        assert ticker in line
    assert "No rows yet." not in sec


def test_held_out_note_says_no_rows_yet_without_held_out_questions(tmp_path):
    q = make_q("s0", kind="sql", gold_ids=late_ids(2), gold_answer="x")
    helpers.run_report(tmp_path, [q], [make_row("s0", kind="sql")])
    sec = section_of(helpers.md_of(tmp_path), "database")
    assert "No rows yet." in sec


def test_list_recall_bound_is_the_mean_of_min_five_and_total_over_total(tmp_path):
    """Fails if the bound uses min(5, T)/5, a plain 0.5, or skips the held-out list row.

    List rows have totals 4, 4, 4 (bound 1.0 each) and 10 (bound 0.5): mean 0.875."""
    sec, _ = db_rows(tmp_path)
    (line,) = [ln for ln in sec.splitlines() if "0.875" in ln]
    assert "5 rows" in line


def test_anomaly_tie_note_gives_the_min_and_max_tie_size(tmp_path):
    """Fails if the sizes are not the gold id counts (1 to 3 here)."""
    sec, _ = db_rows(tmp_path)
    assert any("1-3" in ln and "tie" in ln for ln in sec.splitlines())
