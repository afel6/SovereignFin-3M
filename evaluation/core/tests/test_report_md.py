"""Tests for how results.md is rendered: sections, method lines, tables, verdicts and notes."""

import importlib.util
import re
from pathlib import Path

import pytest

from evaluation.core import questions

_SPEC = importlib.util.spec_from_file_location(
    "report_test_helpers", Path(__file__).with_name("test_report.py")
)
helpers = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(helpers)
make_q, make_row = helpers.make_q, helpers.make_row
section_of, table_rows = helpers.section_of, helpers.table_rows
run_report, md_of, single = helpers.run_report, helpers.md_of, helpers.single
rich_dataset, target_dataset = helpers.rich_dataset, helpers.target_dataset
tenk_qs, ALL_ARMS, CORE_DIR = helpers.tenk_qs, helpers.ALL_ARMS, helpers.CORE_DIR
write_runs, score_rows = helpers.write_runs, helpers.score_rows
RUN_COLUMNS, CHART_NAMES, NAN_RE = helpers.RUN_COLUMNS, helpers.CHART_NAMES, helpers.NAN_RE
HEADING_ORDER = (
    "method",
    "10-k",
    "factor",
    "comparison",
    "scoring",
    "two-source",
    "database",
    "outcome",
    "target",
    "notes",
    "images",
)


def test_results_md_title_and_sections_come_in_the_spec_order(tmp_path):
    """Fails if a section is missing, renamed out of its topic or placed out of order."""
    qs, rows = rich_dataset()
    run_report(tmp_path, qs, rows)
    md = md_of(tmp_path)
    assert md.splitlines()[0] == "# Core benchmark: system, ablations and dense baseline"
    headings = [ln[3:].lower() for ln in md.splitlines() if ln.startswith("## ")]
    assert len(headings) == len(HEADING_ORDER)
    for heading, keyword in zip(headings, HEADING_ORDER, strict=True):
        assert keyword in heading


def test_results_md_has_the_tables_the_images_and_no_nan(tmp_path):
    qs, rows = rich_dataset()
    run_report(tmp_path, qs, rows)
    md = md_of(tmp_path)
    separators = [ln for ln in md.splitlines() if re.fullmatch(r"\|[\s:|-]+\|", ln.strip())]
    assert len(separators) >= 3
    for name in CHART_NAMES:
        assert f"![{name[:-4]}]({name})" in md
    assert "McNemar" in md
    assert not NAN_RE.search(md)
    assert "\r" not in md


def test_notes_md_is_not_read(tmp_path):
    """Fails if results.md still appends notes.md (spec: notes.md is not read)."""
    (tmp_path / "notes.md").write_text("Hand-written remark.\n", encoding="utf-8")
    run_report(tmp_path, [make_q("t1")], [make_row("t1")])
    assert "Hand-written remark" not in md_of(tmp_path)


def test_report_with_no_questions_and_no_rows_says_no_rows_yet(tmp_path):
    """Fails if an empty section raises or renders a header-only table instead of one line."""
    run_report(tmp_path, [], [])
    md = md_of(tmp_path)
    assert section_of(md, "two-source").strip() == "No rows yet."
    assert section_of(md, "10-K").strip() == "No rows yet."
    assert section_of(md, "comparison").strip() == "No rows yet."
    assert "No rows yet." in section_of(md, "database")
    for name in CHART_NAMES:
        assert (tmp_path / name).is_file()


def test_method_names_models_seed_versions_and_start_times(tmp_path):
    """Fails if a model, the question seed, a code version or the first/last start is missing."""
    qs = tenk_qs("t1", "t2", "t3")
    llm = "fastm|strongm"
    rows = [
        make_row("t1", answer="1", llm=llm, version="abc1234", started_at="2026-01-02"),
        make_row("t2", answer="1", llm=llm, version="def5678", started_at="2026-01-03"),
        make_row("t3", answer="1", llm=llm, version="abc1234", started_at="2026-01-01"),
    ]
    run_report(tmp_path, qs, rows)
    method = section_of(md_of(tmp_path), "method")
    for text in (str(questions.SEED), "fastm", "strongm", "abc1234", "def5678"):
        assert text in method
    (line,) = [ln for ln in method.splitlines() if "2026-01-01" in ln]
    assert line.index("2026-01-01") < line.index("2026-01-03")
    assert "2026-01-02" not in line


def test_method_totals_attempts_and_rate_limited_attempts_over_the_whole_log(tmp_path):
    """Fails if only the latest rows are summed (7 and 3 are over all four log rows)."""
    qs = tenk_qs("t1", "t2")
    rows = [
        make_row("t1", outcome="error", error="rate_limited", attempts=3, rate_limited=2),
        make_row("t1", answer="1", attempts=1, rate_limited=0),
        make_row("t2", outcome="error", error="rate_limited", attempts=2, rate_limited=1),
        make_row("t2", answer="1", attempts=1, rate_limited=0),
    ]
    run_report(tmp_path, qs, rows)
    (line,) = [ln for ln in section_of(md_of(tmp_path), "method").splitlines() if "ttempts" in ln]
    assert re.search(r"\b7\b", line)
    assert re.search(r"\b3\b", line)


def test_method_counts_errors_of_the_latest_row_per_ask(tmp_path):
    """Fails if an error that a later row replaced is still listed."""
    qs = tenk_qs("t1", "t2")
    rows = [
        make_row("t1", outcome="error", error="timeout"),
        make_row("t1", answer="1"),
        make_row("t2", outcome="error", error="http"),
    ]
    run_report(tmp_path, qs, rows)
    (line,) = [ln for ln in section_of(md_of(tmp_path), "method").splitlines() if "rror" in ln]
    assert "http" in line
    assert "timeout" not in line


def test_method_progress_counts_done_and_planned_per_arm(tmp_path):
    """Fails if a rate-limited latest row counts as done, an unknown id counts, or the planned
    asks are wrong (system plans every question, baseline tenk only, ablation arms tenk only).

    The spec says "planned/done"; the order of the two numbers is read either way."""
    qs = [make_q("t1", gold_number=1.0), make_q("t2", gold_number=1.0), make_q("s1", kind="sql")]
    rows = [
        make_row("t1", outcome="error", error="timeout"),
        make_row("t1", answer="1"),
        make_row("t1", arm="baseline", answer="1"),
        make_row("t2", outcome="error", error="rate_limited"),
        make_row("s1", kind="sql", answer="1"),
        make_row("ghost", answer="1"),
    ]
    run_report(tmp_path, qs, rows)
    (line,) = [ln for ln in section_of(md_of(tmp_path), "method").splitlines() if "rogress" in ln]
    expected = {"system": {2, 3}, "baseline": {1, 2}, "system_guard_off": {0, 2}}
    expected["system_dense"] = {0, 2}
    for arm, pair in expected.items():
        found = re.search(rf"\b{arm} (\d+)/(\d+)", line)
        assert found
        assert {int(found.group(1)), int(found.group(2))} == pair


def test_tenk_table_has_the_spec_columns_and_values(tmp_path):
    """Fails if a column is missing or reordered, or a rate uses another denominator.

    System rows: q1 right (cites c1 of 4 ids), q2 hedged, q3 identifier gold with no number."""
    qs = [
        make_q("q1", gold_number=100.0, gold_answer="100", gold_ids=("c1",)),
        make_q("q2", gold_number=200.0, gold_answer="200", gold_ids=("c2",)),
        make_q("q3", gold_number=1.0, gold_answer="On page S-1", gold_ids=("c3",)),
    ]
    hedge = "One source says 200, another source says 999."
    rows = [
        make_row("q1", answer="100 [1]", cited=("c1", "x", "y", "z"), latency=1000),
        make_row("q2", answer=hedge, cited=("c2",), latency=2000),
        make_row("q3", answer="unknown", latency=3000),
    ]
    run_report(tmp_path, qs, rows)
    row = table_rows(section_of(md_of(tmp_path), "10-K"))[0]
    keys = [k.lower() for k in row]
    order = ["arm", "n", "numeric n", "numeric match", "lenient match", "scale-blind", "hedged"]
    order += ["cite present", "cite correct", "cite precision", "not found", "wrong"]
    order += ["f1 text", "f1 all", "p50 ms", "p95 ms"]
    assert keys == order
    values = list(row.values())
    assert values[:6] == ["system", "3", "2", "0.500", "0.667", "1.000"]  # blind ignores the hedge
    assert values[6].startswith("1")
    assert values[7:12] == ["0.667", "0.667", "0.400", "0.000", "1"]
    assert values[14:] == ["2000", "2900"]


def test_all_four_arms_get_a_row_in_the_tenk_and_outcome_tables(tmp_path):
    """Fails with a KeyError or a missing row for system_guard_off / system_dense, or when the
    arms are not in ARM_ORDER."""
    qs = tenk_qs("t1")
    rows = [make_row("t1", arm=a, answer="1") for a in reversed(ALL_ARMS)]
    run_report(tmp_path, qs, rows)
    md = md_of(tmp_path)
    assert [r["arm"] for r in table_rows(section_of(md, "10-K"))] == list(ALL_ARMS)
    mix = table_rows(section_of(md, "outcome"))
    assert [(r["kind"], r["arm"]) for r in mix] == [("tenk", a) for a in ALL_ARMS]


def test_outcome_mix_counts_each_outcome_per_kind_and_arm(tmp_path):
    qs, rows = rich_dataset()
    run_report(tmp_path, qs, rows)
    mix = {(r["kind"], r["arm"]): r for r in table_rows(section_of(md_of(tmp_path), "outcome"))}
    system = mix[("tenk", "system")]
    counted = [system[o] for o in ("n", "answered", "not_found", "refused", "clarify", "error")]
    assert counted == ["5", "1", "1", "1", "1", "1"]
    assert mix[("tenk", "baseline")]["answered"] == "5"
    assert list(mix) == [
        ("tenk", "system"),
        ("tenk", "baseline"),
        ("sql", "system"),
        ("anomaly", "system"),
    ]


def factor_dataset():
    qs = [
        make_q(i, gold_number=100.0, gold_answer="100", gold_ids=("c1", "c2")) for i in ("t1", "t2")
    ]
    spec = {
        "system": (("100", "100"), (("c1",), ())),
        "baseline": (("100", "100"), ((), ())),
        "system_guard_off": (("100", "999"), (("c1",), ("c2",))),
        "system_dense": (("999", "999"), ((), ())),
    }
    rows = []
    for arm, (answers, cites) in spec.items():
        for qid, ans, cite in zip(("t1", "t2"), answers, cites, strict=True):
            rows.append(make_row(qid, arm=arm, answer=ans, cited=cite))
    return qs, rows


def test_factor_table_places_each_arm_in_its_cell(tmp_path):
    """Fails if an arm lands in the wrong cell, dense+check-off is not 'not run', or the plain
    dense baseline row is missing. Cells are 'numeric match / cite correct'."""
    qs, rows = factor_dataset()
    run_report(tmp_path, qs, rows)
    table = table_rows(section_of(md_of(tmp_path), "factor"))
    head = list(table[0])
    assert head[1:] == ["answer check on", "answer check off"]
    by_name = {r[head[0]]: r for r in table}
    hybrid = by_name["hybrid search + company filter"]
    dense = by_name["dense search + company filter"]
    assert (hybrid["answer check on"], hybrid["answer check off"]) == (
        "1.000 / 0.500",
        "0.500 / 1.000",
    )
    assert (dense["answer check on"], dense["answer check off"]) == ("0.000 / 0.000", "not run")
    plain = [n for n in by_name if n.startswith("dense RAG baseline")]
    assert len(plain) == 1
    assert "1.000 / 0.000" in by_name[plain[0]].values()
    assert "no company filter" in plain[0]


def test_comparison_verdict_uses_the_interval_and_shows_discordant_counts_and_p(tmp_path):
    """Fails if the verdict follows the p value, or says significant when the interval reaches 0.

    3 pairs system right/baseline wrong: interval 1 to 1 excludes 0 though p is 0.250."""
    qs = tenk_qs("t1", "t2", "t3")
    rows = [make_row(i, answer="1") for i in ("t1", "t2", "t3")]
    rows += [make_row(i, arm="baseline", answer="9") for i in ("t1", "t2", "t3")]
    run_report(tmp_path, qs, rows)
    found = table_rows(section_of(md_of(tmp_path), "comparison"))
    numeric = next(r for r in found if r["metric"] == "numeric_match")
    assert numeric["comparison"] == "system minus baseline"
    assert numeric["diff"] == "+1.000"
    assert numeric["95% CI"] == "+1.000 to +1.000"
    assert numeric["n"] == "3"
    discordant = numeric["only first right / only second right"]
    assert [c.strip() for c in discordant.split("/")] == ["3", "0"]
    assert numeric["McNemar p"] == "0.250"
    assert numeric["verdict"] == "significant at the 95% level"


@pytest.mark.parametrize(
    ("sys_answers", "base_answers"),
    [(("1", "9"), ("9", "9")), (("9", "9"), ("1", "9")), (("1", "1"), ("1", "1"))],
)
def test_comparison_verdict_is_not_significant_when_the_interval_reaches_zero(
    tmp_path, sys_answers, base_answers
):
    """Fails if an interval whose end is exactly 0 counts as excluding 0 (low >= 0 or high <= 0).

    Spec: significant only when low > 0 or high < 0; the intervals 0 to 1, -1 to 0 and 0 to 0
    are not significant."""
    qs = tenk_qs("t1", "t2")
    rows = [make_row(f"t{i + 1}", answer=a) for i, a in enumerate(sys_answers)]
    rows += [make_row(f"t{i + 1}", arm="baseline", answer=a) for i, a in enumerate(base_answers)]
    run_report(tmp_path, qs, rows)
    found = table_rows(section_of(md_of(tmp_path), "comparison"))
    numeric = next(r for r in found if r["metric"] == "numeric_match")
    assert numeric["verdict"] == "not significant"


def test_comparisons_list_system_against_every_other_arm_present_on_both_metrics(tmp_path):
    """Fails if an arm that has rows gets no comparison, an absent arm gets one, or the citation
    metric is missing."""
    qs = tenk_qs("t1")
    rows = [make_row("t1", arm=a, answer="1") for a in ("system", "baseline", "system_guard_off")]
    run_report(tmp_path, qs, rows)
    found = [
        (r["comparison"], r["metric"])
        for r in table_rows(section_of(md_of(tmp_path), "comparison"))
    ]
    assert found == [
        ("system minus baseline", "numeric_match"),
        ("system minus baseline", "citation_correct"),
        ("system minus system_guard_off", "numeric_match"),
        ("system minus system_guard_off", "citation_correct"),
    ]


def test_scoring_section_lists_identifier_golds_hedged_rows_and_explains_lenient(tmp_path):
    """Fails if identifier golds are not listed with gold answer and old stored number, hedged
    rows are listed under the wrong arm, or the lenient rate is not shown."""
    qs = [
        make_q("idq", gold_number=1.0, gold_answer="On page S-1"),
        make_q("hq", gold_number=100.0, gold_answer="100"),
    ]
    hedge = "One source says 100, another source says 999."
    rows = [
        make_row("idq", answer="page S-1"),
        make_row("hq", answer=hedge),
        make_row("idq", arm="baseline", answer="page S-1"),
        make_row("hq", arm="baseline", answer="100"),
    ]
    run_report(tmp_path, qs, rows)
    sec = section_of(md_of(tmp_path), "scoring")
    assert [list(r.values()) for r in table_rows(sec)] == [["idq", "On page S-1", "1"]]
    (hedged_line,) = [ln for ln in sec.splitlines() if "hedged" in ln and "hq" in ln]
    assert "system" in hedged_line
    assert "baseline" not in hedged_line
    assert "enient" in sec
    assert "1.000" in sec


def notes_dataset():
    ids = ("n0", "n1", "n2", "n3", "k0", "k1", "k2")
    qs = [make_q(i, gold_number=100.0, gold_answer="100", gold_ids=("g",)) for i in ids]
    system = [
        make_row("n0", answer="100", warnings="PRUNED"),
        make_row("n1", outcome="not_found", warnings="UNVERIFIED"),
        make_row("n2", answer="999", warnings="PRUNED;OTHER"),
        make_row("n3", outcome="not_found", warnings="OTHER"),
        make_row("k0", answer="100", route="kg"),
        make_row("k1", answer="999", route="rag;kg"),
        make_row("k2", answer="100", route="rag"),
    ]
    base = [
        make_row("n0", arm="baseline", answer="100"),
        make_row("n1", arm="baseline", answer="999"),
        make_row("n2", arm="baseline", answer="100"),
        make_row("n3", arm="baseline", answer="100"),
        make_row("k0", arm="baseline", answer="100", route="kg"),
    ]
    return qs, system + base


def notes_of(tmp_path) -> str:
    qs, rows = notes_dataset()
    run_report(tmp_path, qs, rows)
    return section_of(md_of(tmp_path), "notes")


def test_notes_report_where_the_answer_check_acted_and_the_baseline_on_those_rows(tmp_path):
    """Fails if rows with other warnings count (n3), not_found is counted over all rows, or the
    baseline outcome is taken over other questions.

    3 system rows acted (n0 n1 n2): 1/3 ended not found; the baseline answered 3/3, matched 2/3."""
    notes = notes_of(tmp_path)
    (line,) = [ln for ln in notes.splitlines() if "answer check" in ln]
    assert re.search(r"\b3\b", line)
    for text in ("1/3", "3/3", "2/3"):
        assert text in line


def test_notes_list_the_answered_wrong_ids_per_arm(tmp_path):
    """Fails if the ids of one arm are listed under the other."""
    notes = notes_of(tmp_path)
    system = [ln for ln in notes.splitlines() if "wrong" in ln and "system" in ln]
    baseline = [ln for ln in notes.splitlines() if "wrong" in ln and "baseline" in ln]
    assert len(system) == 1
    assert len(baseline) == 1
    assert "n2" in system[0]
    assert "k1" in system[0]
    assert "n1" not in system[0]
    assert "n1" in baseline[0]
    assert "n2" not in baseline[0]


def test_notes_count_system_tenk_rows_routed_through_the_knowledge_graph(tmp_path):
    """Fails if baseline kg rows count (3 would show), or the strict match over them is wrong.

    System rows k0 and k1 used the graph; 1/2 match."""
    notes = notes_of(tmp_path)
    (line,) = [ln for ln in notes.splitlines() if "knowledge graph" in ln]
    assert re.search(r"\b2\b", line)
    assert "1/2" in line


def test_notes_state_the_percentile_method(tmp_path):
    notes = notes_of(tmp_path)
    assert "numpy.percentile" in notes
    assert "linear" in notes
    assert "rough" in notes


def test_target_lines_carry_the_spec_thresholds(tmp_path):
    qs, rows = target_dataset(61)
    run_report(tmp_path, qs, rows)
    sec = section_of(md_of(tmp_path), "target")
    assert ">= 0.6" in sec
    assert "<= 15" in sec


# --- charts -----------------------------------------------------------------------------


def test_notes_count_the_baseline_match_over_rows_with_a_numeric_gold_only(tmp_path):
    """Fails if a text-gold row (no numeric gold) counts in the denominator of the baseline match.

    Acted rows a (numeric, matched), b (numeric, missed), t (text gold): the baseline answered 3/3
    and matched 1/2 of those with a numeric gold."""
    qs = [
        make_q("a", gold_number=100.0, gold_answer="100", gold_ids=("g",)),
        make_q("b", gold_number=100.0, gold_answer="100", gold_ids=("g",)),
        make_q("t", gold_answer="some text", gold_ids=("g",)),
    ]
    rows = [make_row(i, answer="100", warnings="PRUNED") for i in "abt"]
    rows += [
        make_row("a", arm="baseline", answer="100"),
        make_row("b", arm="baseline", answer="999"),
        make_row("t", arm="baseline", answer="text"),
    ]
    run_report(tmp_path, qs, rows)
    (line,) = [
        ln for ln in section_of(md_of(tmp_path), "notes").splitlines() if "answer check" in ln
    ]
    assert "3/3" in line
    assert "1/2" in line
    assert "numeric gold" in line
