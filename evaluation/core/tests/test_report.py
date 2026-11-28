"""Tests for the core benchmark report: scoring, summaries, results.csv, results.md and charts."""

import csv
import re
from pathlib import Path

import pytest

from evaluation.core import metrics, questions, report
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
    ticker="AAA",
    source="test",
    part_b_answer="",
    part_b_number=None,
    part_b_ids=(),
) -> questions.Question:
    return questions.Question(
        id=qid,
        kind=kind,
        question=f"Question {qid}?",
        ticker=ticker,
        gold_answer=gold_answer,
        gold_number=gold_number,
        gold_ids=tuple(gold_ids),
        source=source,
        db_snapshot="" if kind in ("tenk", "two_source") else "model@snap",
        part_b_answer=part_b_answer,
        part_b_number=part_b_number,
        part_b_ids=tuple(part_b_ids),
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
    route="",
    warnings="",
    started_at="",
    attempts=1,
    rate_limited=0,
) -> dict[str, str]:
    return {
        "id": qid,
        "kind": kind,
        "arm": arm,
        "outcome": outcome,
        "error": error,
        "answer": answer,
        "cited_ids": ";".join(cited),
        "route": route,
        "warnings": warnings,
        "latency_ms": str(latency),
        "backoff_429_ms": str(backoff),
        "llm_attempts": str(attempts),
        "rate_limited_attempts": str(rate_limited),
        "llm": llm,
        "started_at": started_at,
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


# --- compare / bootstrap (new tests are appended below) -----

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


def test_infinite_number_in_runs_is_a_friendly_error(tmp_path):
    runs_path = tmp_path / "runs.csv"
    write_runs(runs_path, [make_row("t1", latency="inf")])
    with pytest.raises(ValueError, match="cannot be read"):
        report.write_report([make_q("t1")], runs_path, tmp_path)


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


# --- compare / bootstrap ----------------------------------------------------------------

CORE_DIR = Path(__file__).resolve().parents[1]
ALL_ARMS = ("system", "baseline", "system_guard_off", "system_dense")


def score_rows(qs, rows):
    by_id = {q.id: q for q in qs}
    return [report.score(by_id[r["id"]], r) for r in rows]


def tenk_qs(*ids, gold="1"):
    return [make_q(i, gold_number=float(gold), gold_answer=gold, gold_ids=("g",)) for i in ids]


def test_compare_pairs_only_ids_with_both_arms_and_counts_discordants():
    """Fails if pairs are the union of ids, or only_a/only_b/p_value are mixed up or recomputed.

    A pair = a question id with a row in both arms; only_a/only_b = discordant
    counts; p_value = metrics.mcnemar_exact; sql and two_source rows are not 10-K pairs."""
    qs = tenk_qs("t1", "t2", "t3", "t4", "t5", "t6", "t7")
    qs += [
        make_q("s1", kind="sql", gold_number=1.0, gold_answer="1"),
        make_q("w1", kind="two_source", gold_answer="1"),
    ]
    sys_answers = {"t1": "1", "t2": "1", "t3": "1", "t4": "1", "t5": "9", "t6": "1"}
    base_answers = {"t1": "1", "t2": "9", "t3": "9", "t4": "9", "t5": "1", "t7": "1"}
    rows = [make_row(i, answer=a) for i, a in sys_answers.items()]
    rows += [make_row(i, arm="baseline", answer=a) for i, a in base_answers.items()]
    for extra, kind in (("s1", "sql"), ("w1", "two_source")):
        rows += [make_row(extra, kind=kind, answer="1")]
        rows += [make_row(extra, arm="baseline", kind=kind, answer="9")]
    result = report.compare(score_rows(qs, rows), "system", "baseline", "numeric_match")
    a = [True, True, True, True, False]
    b = [True, False, False, False, True]
    assert (result.only_a, result.only_b) == (3, 1)
    assert result.p_value == pytest.approx(0.625)
    assert result.boot == metrics.paired_bootstrap(a, b)
    assert result.boot.n == 5
    assert (result.metric, result.arm_a, result.arm_b) == ("numeric_match", "system", "baseline")


def test_compare_numeric_skips_pairs_without_a_strict_gold_but_citation_keeps_them():
    """Fails if numeric_match pairs include rows whose strict gold is None, or if the
    citation_correct metric drops them (spec: citation correct over all 10-K pairs)."""
    qs = tenk_qs("t1")
    qs.append(make_q("t2", gold_number=1.0, gold_answer="On page S-1", gold_ids=("g",)))
    rows = [make_row(i, answer="1", cited=("g",)) for i in ("t1", "t2")]
    rows += [make_row(i, arm="baseline", answer="1") for i in ("t1", "t2")]
    scored = score_rows(qs, rows)
    numeric = report.compare(scored, "system", "baseline", "numeric_match")
    citation = report.compare(scored, "system", "baseline", "citation_correct")
    assert numeric.boot.n == 1
    assert (citation.boot.n, citation.only_a, citation.only_b) == (2, 2, 0)


@pytest.mark.parametrize("arm_b", ["baseline", "system_guard_off", "system_dense"])
def test_compare_counts_an_errored_ask_as_a_miss_for_every_arm(arm_b):
    """Fails if an errored ask is dropped from the pairs (n would be 1) or counted as a hit.

    An errored ask is a miss in every paired bootstrap."""
    qs = tenk_qs("t1", "t2", "t3")
    rows = [make_row("t1", answer="1"), make_row("t1", arm=arm_b, answer="1")]
    rows += [make_row("t2", answer="1"), make_row("t2", arm=arm_b, outcome="error", error="http")]
    rows += [
        make_row("t3", outcome="error", error="timeout"),
        make_row("t3", arm=arm_b, answer="1"),
    ]
    result = report.compare(score_rows(qs, rows), "system", arm_b, "numeric_match")
    assert result.boot.n == 3
    assert (result.only_a, result.only_b) == (1, 1)
    assert result.boot.diff == pytest.approx(0.0)


def test_bootstrap_numeric_equals_the_system_baseline_numeric_comparison():
    """Fails if bootstrap_numeric uses other pairs than compare(system, baseline, numeric).

    Also an errored ask counts as a miss: pairs t1,t2,t5,t6 (t4 has no strict gold, s1 is sql)."""
    qs = [make_q(f"t{i}", gold_number=1.0, gold_answer="1") for i in (1, 2, 3, 5, 6)]
    qs += [make_q("t4"), make_q("s1", kind="sql", gold_number=1.0, gold_answer="1")]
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
    scored = score_rows(qs, rows)
    result = report.bootstrap_numeric(scored)
    assert result == report.compare(scored, "system", "baseline", "numeric_match").boot
    assert result.n == 4
    assert result.diff == pytest.approx(0.75 - 0.5)


def test_bootstrap_numeric_without_pairs_is_empty():
    result = report.bootstrap_numeric([])
    assert result.n == 0


# --- results.md structure and generated content -----------------------------------------


def section_of(md: str, keyword: str) -> str:
    for part in re.split(r"(?m)^## ", md)[1:]:
        title, _, body = part.partition("\n")
        if keyword.lower() in title.lower():
            return body
    raise AssertionError(f"no section named like {keyword!r}")


def table_rows(text: str) -> list[dict[str, str]]:
    lines = [ln for ln in text.splitlines() if ln.startswith("|")]
    lines = [ln for ln in lines if not re.fullmatch(r"\|[\s:|-]+\|", ln)]
    split = [[c.strip() for c in ln.strip("|").split("|")] for ln in lines]
    return [dict(zip(split[0], row, strict=True)) for row in split[1:]] if split else []


def test_arm_colors_are_the_four_spec_colors():
    from evaluation.core import charts

    assert charts.ARM_COLORS == {
        "system": "#2a78d6",
        "baseline": "#eb6834",
        "system_guard_off": "#1baf7a",
        "system_dense": "#eda100",
    }


def test_charts_draw_all_four_arms_and_six_kinds_without_a_key_error(tmp_path):
    """Fails with a KeyError (or a missing PNG) when a chart meets the new arms and kinds."""
    from evaluation.core import charts

    kinds = ("tenk", "two_source", "sql", "anomaly", "heldout_sql", "heldout_anomaly")
    qs = [make_q(f"{k}-1", kind=k, gold_number=1.0, gold_answer="1") for k in kinds]
    rows = [make_row(q.id, arm=a, kind=q.kind, answer="1") for q in qs for a in ALL_ARMS]
    scored = score_rows(qs, rows)
    paths = charts.draw(report.summarize(scored), scored, tmp_path)
    assert [Path(p).name for p in paths] == list(CHART_NAMES)
    for path in paths:
        assert Path(path).read_bytes().startswith(PNG_SIGNATURE)


# --- committed rows (read only) ---------------------------------------------------------


@pytest.fixture(scope="module")
def committed():
    from evaluation.core import runner

    qs = questions.read_questions(CORE_DIR / "questions.csv")
    scored = report.score_all(qs, runner.read_runs(CORE_DIR / "runs.csv"))
    tenk = {s.arm: s for s in report.summarize(scored) if s.kind == "tenk"}
    return scored, tenk


def test_committed_tenk_lenient_match_reproduces_the_published_rates(committed):
    """Fails if the lenient rule changes (identifier golds dropped, hedges rejected)."""
    _, tenk = committed
    assert f"{tenk['system'].lenient_match_rate:.3f}" == "0.925"
    assert f"{tenk['baseline'].lenient_match_rate:.3f}" == "0.887"


def test_committed_tenk_citation_precision_is_the_pooled_ratio(committed):
    """Fails if precision is a mean of per-row ratios instead of sum(cited_gold)/sum(cited_n)."""
    scored, tenk = committed
    for arm, hits, cited in (("system", 108, 151), ("baseline", 99, 130)):
        rows = [s for s in scored if s.kind == "tenk" and s.arm == arm]
        assert (sum(r.cited_gold for r in rows), sum(r.cited_n for r in rows)) == (hits, cited)
        assert tenk[arm].citation_precision == pytest.approx(hits / cited)


def test_committed_strict_numeric_n_and_the_only_hedged_row(committed):
    """Fails if the identifier golds keep a strict gold (n above 75) or another row is hedged."""
    scored, tenk = committed
    assert tenk["system"].numeric_n == 75
    assert tenk["baseline"].numeric_n == 75
    hedged = {(s.arm, s.id) for s in scored if s.hedged}
    assert hedged == {("system", "tenk-3187-036ca17011e0")}
