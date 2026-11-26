"""Tests for the core benchmark report: scoring, summaries, results.csv, results.md and charts."""

import csv
import re
from pathlib import Path

import pytest

from evaluation.core import questions, report
from evaluation.core.runner import RUN_COLUMNS

PNG_SIGNATURE = b"\x89PNG"
CHART_NAMES = ("accuracy.png", "latency.png", "outcomes.png")
VERDICT_RE = re.compile(r"\b(PASS|FAIL)\b")
NAN_RE = re.compile(r"\bnan\b", re.IGNORECASE)


def make_q(
    qid,
    kind="tenk",
    gold_number=None,
    gold_answer="",
    gold_ids=(),
) -> questions.Question:
    return questions.Question(
        id=qid,
        kind=kind,
        question=f"Question {qid}?",
        ticker="AAA",
        gold_answer=gold_answer,
        gold_number=gold_number,
        gold_ids=tuple(gold_ids),
        source="test",
        db_snapshot="" if kind == "tenk" else "model@snap",
    )


def make_row(
    qid,
    arm="system",
    kind="tenk",
    outcome="answered",
    error="",
    answer="",
    cited=(),
    latency=1000,
    backoff=0,
    llm="fm|sm",
    version="abc1234",
) -> dict[str, str]:
    return {
        "id": qid,
        "kind": kind,
        "arm": arm,
        "outcome": outcome,
        "error": error,
        "answer": answer,
        "cited_ids": ";".join(cited),
        "route": "",
        "warnings": "",
        "latency_ms": str(latency),
        "backoff_429_ms": str(backoff),
        "llm_attempts": "1",
        "rate_limited_attempts": "0",
        "llm": llm,
        "started_at": "",
        "code_version": version,
    }


def write_runs(path: Path, rows) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=RUN_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def run_report(tmp_path, qs, rows) -> dict[tuple[str, str], dict[str, str]]:
    runs_path = tmp_path / "runs.csv"
    write_runs(runs_path, rows)
    report.write_report(qs, runs_path, tmp_path)
    with (tmp_path / "results.csv").open(encoding="utf-8", newline="") as handle:
        return {(r["id"], r["arm"]): r for r in csv.DictReader(handle)}


def md_of(tmp_path) -> str:
    return (tmp_path / "results.md").read_text(encoding="utf-8")


def single(tmp_path, q, row) -> dict[str, str]:
    return run_report(tmp_path, [q], [row])[(q.id, row["arm"])]


# --- latest / results.csv shape ---------------------------------------------------------


def test_latest_keeps_last_row_per_id_and_arm():
    rows = [
        make_row("t1", outcome="error", error="timeout"),
        make_row("t1", arm="baseline"),
        make_row("t1", outcome="answered", answer="second"),
    ]
    result = report.latest(rows)
    assert set(result) == {("t1", "system"), ("t1", "baseline")}
    assert result[("t1", "system")]["answer"] == "second"


def test_results_csv_header_and_last_row_wins_and_unknown_id_ignored(tmp_path):
    qs = [make_q("t1", gold_number=100.0, gold_answer="100")]
    rows = [
        make_row("t1", outcome="answered", answer="100"),
        make_row("t1", outcome="not_found", answer=""),
        make_row("ghost", outcome="answered", answer="1"),
    ]
    results = run_report(tmp_path, qs, rows)
    assert set(results) == {("t1", "system")}
    assert results[("t1", "system")]["outcome"] == "not_found"
    header = (tmp_path / "results.csv").read_text(encoding="utf-8").splitlines()[0]
    assert tuple(header.split(",")) == report.RESULT_COLUMNS
    assert "\r" not in (tmp_path / "results.csv").read_text(encoding="utf-8")


def test_write_report_leaves_runs_csv_untouched(tmp_path):
    qs = [make_q("t1", gold_number=100.0)]
    runs_path = tmp_path / "runs.csv"
    write_runs(runs_path, [make_row("t1", answer="100")])
    before = runs_path.read_bytes()
    report.write_report(qs, runs_path, tmp_path)
    assert runs_path.read_bytes() == before


# --- scoring ----------------------------------------------------------------------------


def test_not_found_row_is_not_a_numeric_match_and_gets_no_f1_from_its_text(tmp_path):
    q = make_q("t1", gold_number=100.0, gold_answer="100 dollars")
    out = single(tmp_path, q, make_row("t1", outcome="not_found", answer="100 dollars"))
    assert out["numeric_match"] == "false"
    assert out["numeric_match_scale_blind"] == "false"
    assert out["answered_wrong"] == "false"
    assert float(out["token_f1"]) == 0.0


def test_numeric_match_wrong_number_and_tolerance(tmp_path):
    qs = [make_q(f"t{i}", gold_number=200.0, gold_answer="200") for i in range(3)]
    rows = [
        make_row("t0", answer="201.5"),
        make_row("t1", answer="203"),
        make_row("t2", answer="no figure given"),
    ]
    results = run_report(tmp_path, qs, rows)
    assert results[("t0", "system")]["numeric_match"] == "true"
    assert results[("t0", "system")]["answered_wrong"] == "false"
    assert results[("t1", "system")]["numeric_match"] == "false"
    assert results[("t1", "system")]["answered_wrong"] == "true"
    assert results[("t2", "system")]["answered_wrong"] == "true"


def test_rows_without_gold_number_have_empty_numeric_fields(tmp_path):
    q = make_q("t1", gold_answer="Demand grew")
    out = single(tmp_path, q, make_row("t1", answer="Demand grew 5"))
    assert out["gold_number"] == ""
    assert out["numeric_match"] == ""
    assert out["numeric_match_scale_blind"] == ""
    assert out["answered_wrong"] == ""


def test_citation_markers_are_not_numbers_in_the_answer(tmp_path):
    q = make_q("t1", gold_number=1.0, gold_answer="1")
    out = single(tmp_path, q, make_row("t1", answer="Net sales rose [E1]."))
    assert out["numeric_match"] == "false"


def test_scale_blind_uses_gold_answer_for_tenk_and_gold_number_for_others(tmp_path):
    tenk = make_q("t1", gold_number=5e6, gold_answer="$5 million")
    sql = make_q("s1", kind="sql", gold_number=5e6, gold_answer="5 million")
    rows = [
        make_row("t1", answer="5"),
        make_row("s1", kind="sql", answer="5"),
    ]
    results = run_report(tmp_path, [tenk, sql], rows)
    assert results[("t1", "system")]["numeric_match"] == "false"
    assert results[("t1", "system")]["numeric_match_scale_blind"] == "true"
    assert results[("s1", "system")]["numeric_match"] == "false"
    assert results[("s1", "system")]["numeric_match_scale_blind"] == "false"


def test_token_f1_against_gold_answer(tmp_path):
    q = make_q("t1", gold_answer="revenue 100 dollars")
    out = single(tmp_path, q, make_row("t1", answer="Revenue 100"))
    assert float(out["token_f1"]) == pytest.approx(0.8)


@pytest.mark.parametrize(
    ("cited", "present", "correct"),
    [
        (("x", "b"), "true", "true"),
        (("x", "y"), "true", "false"),
        ((), "false", "false"),
    ],
)
def test_citation_present_and_correct_need_only_one_gold_id(tmp_path, cited, present, correct):
    q = make_q("t1", gold_ids=("b", "c"))
    out = single(tmp_path, q, make_row("t1", cited=cited))
    assert out["citation_present"] == present
    assert out["citation_correct"] == correct
    assert out["cited_ids"] == ";".join(cited)


def test_latency_excluding_429_subtracts_the_backoff(tmp_path):
    q = make_q("t1")
    out = single(tmp_path, q, make_row("t1", latency=5000, backoff=2000))
    assert int(out["latency_ms"]) == 5000
    assert int(out["latency_excl_429_ms"]) == 3000


# --- bootstrap --------------------------------------------------------------------------


def test_bootstrap_numeric_counts_an_errored_ask_as_a_miss_in_every_tenk_numeric_pair():
    qs = {
        "t1": make_q("t1", gold_number=1.0),
        "t2": make_q("t2", gold_number=1.0),
        "t3": make_q("t3", gold_number=1.0),
        "t4": make_q("t4"),
        "t5": make_q("t5", gold_number=1.0),
        "t6": make_q("t6", gold_number=1.0),
        "s1": make_q("s1", kind="sql", gold_number=1.0),
    }
    rows = [
        make_row("t1", answer="1"),
        make_row("t1", arm="baseline", answer="1"),
        make_row("t2", answer="1"),
        make_row("t2", arm="baseline", outcome="error", error="timeout"),
        make_row("t3", answer="1"),
        make_row("t4", answer="1"),
        make_row("t4", arm="baseline", answer="1"),
        make_row("t5", answer="1"),
        make_row("t5", arm="baseline", outcome="not_found"),
        make_row("t6", outcome="error", error="timeout"),
        make_row("t6", arm="baseline", answer="1"),
        make_row("s1", kind="sql", answer="1"),
        make_row("s1", arm="baseline", kind="sql", answer="1"),
    ]
    scored = [report.score(qs[r["id"]], r) for r in rows]
    result = report.bootstrap_numeric(scored)
    # pairs t1, t2, t5, t6: system 1,1,1,0 (t6 errored) and baseline 1,0,0,1 (t2 errored)
    assert result.n == 4
    assert result.diff == pytest.approx(0.75 - 0.5)


def test_bootstrap_numeric_without_pairs_is_empty():
    result = report.bootstrap_numeric([])
    assert result.n == 0


# --- results.md -------------------------------------------------------------------------


def target_dataset(n_match, total=100):
    qs = [make_q(f"t{i:03d}", gold_number=100.0, gold_answer="100") for i in range(total)]
    qs.extend(make_q(f"s{i}", kind="sql", gold_number=5.0, gold_answer="5") for i in range(10))
    rows = []
    for i in range(total):
        answer = "100" if i < n_match else "999"
        rows.append(make_row(f"t{i:03d}", answer=answer))
        rows.append(make_row(f"t{i:03d}", arm="baseline", answer="100"))
    rows.extend(make_row(f"s{i}", kind="sql", answer="999") for i in range(10))
    return qs, rows


@pytest.mark.parametrize(("matches", "verdict"), [(59, "FAIL"), (61, "PASS")])
def test_numeric_target_verdict_uses_system_tenk_numeric_rows(tmp_path, matches, verdict):
    qs, rows = target_dataset(matches)
    run_report(tmp_path, qs, rows)
    lines = [
        ln
        for ln in md_of(tmp_path).splitlines()
        if "numeric" in ln.lower() and VERDICT_RE.search(ln)
    ]
    assert lines
    other = "PASS" if verdict == "FAIL" else "FAIL"
    for line in lines:
        assert verdict in line
        assert other not in line


@pytest.mark.parametrize(
    ("latency", "backoff", "verdict"), [(20000, 10000, "PASS"), (20000, 0, "FAIL")]
)
def test_p95_target_is_system_only_and_excludes_backoff(tmp_path, latency, backoff, verdict):
    qs = [make_q(f"t{i}", gold_number=1.0) for i in range(20)]
    qs.append(make_q("s1", kind="sql", gold_number=1.0))
    rows = [make_row(f"t{i}", answer="1", latency=latency, backoff=backoff) for i in range(20)]
    rows.append(make_row("s1", kind="sql", answer="1", latency=latency, backoff=backoff))
    rows.extend(make_row(f"t{i}", arm="baseline", answer="1", latency=100000) for i in range(20))
    run_report(tmp_path, qs, rows)
    lines = [
        ln
        for ln in md_of(tmp_path).splitlines()
        if VERDICT_RE.search(ln) and "numeric" not in ln.lower()
    ]
    assert lines
    other = "PASS" if verdict == "FAIL" else "FAIL"
    for line in lines:
        assert verdict in line
        assert other not in line


def test_empty_rates_show_n_a_not_nan(tmp_path):
    q = make_q("t1", gold_answer="Net sales increased due to demand")
    run_report(tmp_path, [q], [make_row("t1", answer="Demand grew")])
    md = md_of(tmp_path)
    assert "n/a" in md
    assert not NAN_RE.search(md)


def test_method_section_names_seed_models_and_every_code_version(tmp_path):
    qs = [make_q("t1", gold_number=1.0), make_q("t2", gold_number=1.0)]
    rows = [
        make_row("t1", answer="1", llm="fastm|strongm", version="abc1234"),
        make_row("t2", answer="1", llm="fastm|strongm", version="def5678"),
    ]
    run_report(tmp_path, qs, rows)
    md = md_of(tmp_path)
    for text in ("20261125", "fastm|strongm", "abc1234", "def5678"):
        assert text in md


def test_progress_line_counts_latest_rows_of_planned_asks(tmp_path):
    qs = [make_q("t1", gold_number=1.0), make_q("t2", gold_number=1.0), make_q("s1", kind="sql")]
    rows = [
        make_row("t1", outcome="error", error="timeout"),
        make_row("t1", answer="1"),
        make_row("t1", arm="baseline", answer="1"),
        make_row("s1", kind="sql", answer="1"),
        make_row("ghost", answer="1"),
    ]
    run_report(tmp_path, qs, rows)
    lines = [ln for ln in md_of(tmp_path).splitlines() if "progress" in ln.lower()]
    assert any(re.search(r"\b3\b", ln) and re.search(r"\b5\b", ln) for ln in lines)


def test_rate_limited_rows_are_counted_in_the_whole_log(tmp_path):
    qs = [make_q("t1", gold_number=1.0), make_q("t2", gold_number=1.0)]
    rows = [
        make_row("t1", outcome="error", error="rate_limited"),
        make_row("t1", answer="1"),
        make_row("t2", outcome="error", error="rate_limited"),
        make_row("t2", answer="1"),
    ]
    run_report(tmp_path, qs, rows)
    lines = [ln for ln in md_of(tmp_path).splitlines() if re.search(r"rate.limited", ln, re.I)]
    assert any(re.search(r"\b2\b", ln) for ln in lines)


def test_latest_rate_limited_row_is_not_counted_as_done(tmp_path):
    qs = [make_q("t1", gold_number=1.0), make_q("t2", gold_number=1.0)]
    rows = [make_row("t1", answer="1"), make_row("t2", outcome="error", error="rate_limited")]
    run_report(tmp_path, qs, rows)
    lines = [ln for ln in md_of(tmp_path).splitlines() if "Progress" in ln]
    assert "1 of 4 planned" in lines[0]


def test_note_says_equals_when_the_difference_is_exactly_zero(tmp_path):
    qs = [make_q(f"t{i}", gold_number=100.0, gold_answer="100") for i in range(4)]
    rows = []
    for i in range(4):
        rows.append(make_row(f"t{i}", answer="100"))
        rows.append(make_row(f"t{i}", arm="baseline", answer="100"))
    run_report(tmp_path, qs, rows)
    text = md_of(tmp_path)
    assert "System numeric match equals the baseline (1.000)" in text
    assert "equal than" not in text


def test_infinite_number_in_runs_is_a_friendly_error(tmp_path):
    runs_path = tmp_path / "runs.csv"
    write_runs(runs_path, [make_row("t1", latency="inf")])
    with pytest.raises(ValueError, match="cannot be read"):
        report.write_report([make_q("t1")], runs_path, tmp_path)


def test_notes_md_is_appended_under_reading_the_rows(tmp_path):
    (tmp_path / "notes.md").write_text("\n  Hand-written remark.  \n\n", encoding="utf-8")
    run_report(tmp_path, [make_q("t1")], [make_row("t1")])
    text = md_of(tmp_path)
    assert "## Reading the rows\n\nHand-written remark.\n" in text
    assert text.index("## Notes") < text.index("## Reading the rows")


def test_no_notes_md_means_no_reading_heading(tmp_path):
    run_report(tmp_path, [make_q("t1")], [make_row("t1")])
    assert "Reading the rows" not in md_of(tmp_path)


def test_note_trades_recall_when_system_has_fewer_wrong_and_more_not_found(tmp_path):
    qs = [make_q(f"t{i}", gold_number=100.0, gold_answer="100") for i in range(4)]
    rows = []
    for i in range(4):
        sys_row = (
            make_row(f"t{i}", answer="100") if i < 2 else make_row(f"t{i}", outcome="not_found")
        )
        base_row = make_row(f"t{i}", arm="baseline", answer="100" if i < 2 else "999")
        rows.extend([sys_row, base_row])
    run_report(tmp_path, qs, rows)
    assert "trades recall for fewer wrong numbers" in md_of(tmp_path)


def test_note_has_no_recall_trade_when_system_is_not_safer(tmp_path):
    qs = [make_q(f"t{i}", gold_number=100.0, gold_answer="100") for i in range(4)]
    rows = []
    for i in range(4):
        rows.append(make_row(f"t{i}", answer="999"))
        rows.append(make_row(f"t{i}", arm="baseline", answer="100"))
    run_report(tmp_path, qs, rows)
    assert "trades recall" not in md_of(tmp_path)


def test_note_says_whether_the_interval_excludes_zero(tmp_path):
    qs = [make_q(f"t{i}", gold_number=100.0, gold_answer="100") for i in range(30)]
    clear = []
    same = []
    for i in range(30):
        clear.append(make_row(f"t{i}", answer="100"))
        clear.append(make_row(f"t{i}", arm="baseline", answer="999"))
        same.append(make_row(f"t{i}", answer="100"))
        same.append(make_row(f"t{i}", arm="baseline", answer="100"))
    run_report(tmp_path, qs, clear)
    assert "excludes 0" in md_of(tmp_path)
    run_report(tmp_path, qs, same)
    assert "excludes 0" not in md_of(tmp_path)


def rich_dataset():
    qs = [make_q(f"t{i}", gold_number=100.0, gold_answer="100", gold_ids=("c1",)) for i in range(5)]
    qs.append(make_q("s1", kind="sql", gold_number=3.0, gold_answer="3", gold_ids=("g",)))
    qs.append(make_q("a1", kind="anomaly", gold_number=9.0, gold_answer="9", gold_ids=("x",)))
    outcomes = ["answered", "not_found", "refused", "clarify", "error"]
    rows = []
    for i, outcome in enumerate(outcomes):
        error = "timeout" if outcome == "error" else ""
        rows.append(make_row(f"t{i}", outcome=outcome, error=error, answer="100", cited=("c1",)))
        rows.append(make_row(f"t{i}", arm="baseline", answer="999", latency=2000 + i))
    rows.append(make_row("s1", kind="sql", answer="3", cited=("g",), latency=4000, backoff=500))
    rows.append(make_row("a1", kind="anomaly", answer="9", latency=7000))
    return qs, rows


def test_results_md_has_three_tables_and_the_three_images(tmp_path):
    qs, rows = rich_dataset()
    run_report(tmp_path, qs, rows)
    md = md_of(tmp_path)
    separators = [ln for ln in md.splitlines() if re.fullmatch(r"\|[\s:|-]+\|", ln.strip())]
    assert len(separators) >= 3
    for name in CHART_NAMES:
        assert name in md
    assert re.search(r"bootstrap", md, re.I)
    assert not NAN_RE.search(md)
    assert "\r" not in md


def test_write_report_writes_files_and_three_png_charts(tmp_path):
    qs, rows = rich_dataset()
    runs_path = tmp_path / "runs.csv"
    write_runs(runs_path, rows)
    paths = report.write_report(qs, runs_path, tmp_path)
    names = {Path(p).name for p in paths}
    assert set(CHART_NAMES) <= names
    for name in ("results.csv", "results.md", *CHART_NAMES):
        assert (tmp_path / name).is_file()
    for name in CHART_NAMES:
        assert (tmp_path / name).read_bytes().startswith(PNG_SIGNATURE)


def test_only_system_sql_rows_still_produce_report_and_charts(tmp_path):
    qs = [make_q("s1", kind="sql", gold_number=3.0, gold_answer="3")]
    run_report(tmp_path, qs, [make_row("s1", kind="sql", answer="3")])
    for name in CHART_NAMES:
        assert (tmp_path / name).read_bytes().startswith(PNG_SIGNATURE)
    assert "n/a" in md_of(tmp_path)
