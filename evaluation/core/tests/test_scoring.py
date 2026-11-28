"""Tests for the per-row scoring rules and the group summaries (evaluation.core.scoring/report)."""

import importlib.util
import math
from dataclasses import fields
from pathlib import Path

import pytest

from evaluation.core import report, scoring

_SPEC = importlib.util.spec_from_file_location(
    "report_test_helpers", Path(__file__).with_name("test_report.py")
)
helpers = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(helpers)
make_q, make_row = helpers.make_q, helpers.make_row

SPEC_FIELDS = (
    "id kind arm question gold_answer gold_number outcome error answer cited_ids latency_ms "
    "latency_excl_429_ms numeric_match numeric_match_scale_blind token_f1 citation_present "
    "citation_correct answered_wrong lenient_match hedged cited_gold cited_n part_b_match "
    "part_b_cited overall list_precision list_recall total_correct route warnings"
).split()
HEDGE = "One source says $100 million, another source says $250 million."
LATE = "late_payments:T:"


def money_q(**kwargs):
    return make_q("t1", gold_number=1e8, gold_answer="$100 million", **kwargs)


def late_ids(n):
    return tuple(f"{LATE}v{i}" for i in range(n))


# --- field order ------------------------------------------------------------------------


def test_scored_fields_follow_the_spec_order_and_the_results_csv_header(tmp_path):
    """Fails if a Scored field is added, dropped or reordered against RESULT_COLUMNS."""
    names = [f.name for f in fields(scoring.Scored)]
    assert names == SPEC_FIELDS
    assert tuple(names) == report.RESULT_COLUMNS
    q = make_q("t1", gold_number=1.0, gold_answer="1")
    runs_path = tmp_path / "runs.csv"
    helpers.write_runs(runs_path, [make_row("t1", answer="1")])
    report.write_report([q], runs_path, tmp_path)
    header = (tmp_path / "results.csv").read_text(encoding="utf-8").splitlines()[0]
    assert header.split(",") == SPEC_FIELDS


# --- gold, hedge, lenient ---------------------------------------------------------------


def test_identifier_gold_has_no_strict_gold_but_stays_lenient():
    """Fails if the stored gold 1.0 is used as the strict gold (numeric_match would not be None)
    or lenient_match ignores the stored gold."""
    q = make_q("t1", gold_number=1.0, gold_answer="On page S-1")
    out = report.score(q, make_row("t1", answer="page S-1"))
    assert out.gold_number is None
    assert out.numeric_match is None
    assert out.hedged is None
    assert out.answered_wrong is None
    assert out.lenient_match is True


def test_tenk_gold_is_taken_from_the_gold_answer_not_the_stored_number():
    """Fails if the stored number (999) is scored for a 10-K row; lenient still uses it."""
    q = make_q("t1", gold_number=999.0, gold_answer="$5 million")
    out = report.score(q, make_row("t1", answer="999"))
    assert out.gold_number == 5e6
    assert out.numeric_match is False
    assert out.lenient_match is True


def test_non_tenk_gold_is_the_stored_number():
    """Fails if a sql row takes its gold from the gold answer text."""
    q = make_q("s1", kind="sql", gold_number=7.0, gold_answer="different 99")
    out = report.score(q, make_row("s1", kind="sql", answer="7"))
    assert out.gold_number == 7.0
    assert out.numeric_match is True


def test_hedged_answer_is_not_a_match_but_is_lenient():
    """Fails if a hedge still counts as a strict match, is not flagged, or is not wrong."""
    out = report.score(money_q(), make_row("t1", answer=HEDGE))
    assert out.hedged is True
    assert out.numeric_match is False
    assert out.answered_wrong is True
    assert out.lenient_match is True


def test_plain_answer_without_a_hedge_cue_is_a_match_and_not_hedged():
    out = report.score(money_q(), make_row("t1", answer="It was $100 million and $250 million."))
    assert (out.hedged, out.numeric_match, out.answered_wrong) == (False, True, False)


TEMPLATE = "The invoice was paid on 2023-10-18; amount 25431.38."


def test_a_number_inside_a_date_is_no_strict_match_but_stays_lenient():
    """Fails if the 18 of a date gives a 10-K gold of 18 a strict match, or the lenient rule
    stops reading it."""
    q = make_q("t1", gold_number=18.0, gold_answer="18")
    out = report.score(q, make_row("t1", answer=TEMPLATE))
    assert out.numeric_match is False
    assert out.lenient_match is True


def test_a_number_inside_a_date_is_no_part_b_match():
    """Fails if the 18 of a date matches a part B figure of 18."""
    out = report.score(two_q(part_b_number=18.0), two_row(f"$100 million. {TEMPLATE}"))
    assert out.part_b_match is False


def test_scale_blind_match_ignores_the_hedge():
    """Fails if the hedge rule is applied to the scale-blind match."""
    q = make_q("t1", gold_number=5e6, gold_answer="$5 million")
    out = report.score(q, make_row("t1", answer="One source says 5, another source says 9."))
    assert out.numeric_match_scale_blind is True


def test_errored_row_is_a_miss_in_every_rule():
    """Fails if an errored ask is None or True in a rate (spec: answered=False is a miss)."""
    q = money_q(gold_ids=("g",))
    out = report.score(q, make_row("t1", outcome="error", error="timeout", answer="$100 million"))
    assert (out.numeric_match, out.hedged, out.lenient_match) == (False, False, False)
    assert out.numeric_match_scale_blind is False
    assert (out.citation_correct, out.cited_gold, out.cited_n) == (False, 0, 0)


# --- citations --------------------------------------------------------------------------


def test_cited_counts_use_distinct_ids_and_drop_empty_ones():
    """Fails if a repeated id is counted twice or an empty id counts as cited."""
    q = make_q("t1", gold_ids=("a", "b"))
    out = report.score(q, make_row("t1", cited=("a", "a", "x", "")))
    assert (out.cited_gold, out.cited_n) == (1, 2)
    assert out.citation_correct is True


def test_group_citation_precision_pools_cited_ids_not_the_mean_of_ratios():
    """Fails if precision is the mean of 1.0 and 0.2 (0.6) instead of 2/6."""
    q1 = make_q("t1", gold_ids=("a",))
    q2 = make_q("t2", gold_ids=("a",))
    rows = [
        report.score(q1, make_row("t1", cited=("a",))),
        report.score(q2, make_row("t2", cited=("a", "b", "c", "d", "e"))),
    ]
    (summary,) = report.summarize(rows)
    assert summary.citation_precision == pytest.approx(2 / 6)


def test_group_citation_precision_is_nan_when_nothing_is_cited():
    rows = [report.score(make_q("t1", gold_ids=("a",)), make_row("t1"))]
    assert math.isnan(report.summarize(rows)[0].citation_precision)


# --- two-source rows --------------------------------------------------------------------


def two_q(**kwargs):
    base = {
        "gold_answer": "$100 million",
        "gold_number": 1e8,
        "gold_ids": ("a",),
        "part_b_number": 5000.0,
        "part_b_ids": ("b",),
    }
    return make_q("w1", kind="two_source", **{**base, **kwargs})


def two_row(answer, cited=("a", "b"), **kwargs):
    return make_row("w1", kind="two_source", answer=answer, cited=cited, **kwargs)


BOTH = "The 10-K reports $100 million; another source, the ERP records, shows $5,000."


def test_the_erp_figure_does_not_make_the_tenk_part_hedged_and_vice_versa():
    """Fails if the other part's gold is not passed as `others` to the hedge check, in either
    direction: both parts would then be flagged hedged and not matched."""
    out = report.score(two_q(), two_row(BOTH))
    assert out.hedged is False
    assert out.numeric_match is True
    assert out.part_b_match is True
    assert out.overall is True


def test_a_real_hedge_on_the_erp_part_is_not_a_part_b_match():
    """Fails if part_b_match skips the hedge check."""
    answer = "One source shows $100 million; another source shows $5,000 or $9,000."
    out = report.score(two_q(), two_row(answer))
    assert out.part_b_match is False
    assert out.overall is False


@pytest.mark.parametrize(
    ("answer", "cited"),
    [
        ("It was $5,000 only.", ("a", "b")),
        ("It was $100 million only.", ("a", "b")),
        (BOTH, ("b",)),
        (BOTH, ("a",)),
        (BOTH, ()),
    ],
)
def test_overall_needs_both_numbers_and_both_citations(answer, cited):
    """Fails if overall ignores one number or one citation."""
    out = report.score(two_q(), two_row(answer, cited=cited))
    assert out.overall is False


def test_two_source_part_fields_and_blind_gold():
    out = report.score(two_q(), two_row(BOTH, cited=("a",)))
    assert out.citation_correct is True
    assert out.part_b_cited is False
    assert out.numeric_match_scale_blind is True
    blind = report.score(
        two_q(gold_answer="$5 million", gold_number=5e6), two_row("It was 5.", cited=("a", "b"))
    )
    assert blind.numeric_match_scale_blind is True


def test_other_kinds_have_no_two_source_fields():
    """Fails if a plain 10-K row gets a part_b value or an overall."""
    out = report.score(money_q(part_b_number=5000.0, part_b_ids=("b",)), make_row("t1"))
    assert (out.part_b_match, out.part_b_cited, out.overall) == (None, None, None)


def test_two_source_summary_counts_numbers_and_citations_separately():
    """Fails if both_right needs the citations, overall does not, or arms are not in ARM_ORDER.

    both_right = both numbers only; overall = both right and both cited."""
    rows = [
        report.score(two_q(), two_row(BOTH, latency=1000, arm="baseline")),
        report.score(two_q(), two_row(BOTH, latency=1000)),
        report.score(two_q(), two_row(BOTH, cited=("a",), latency=2000)),
        report.score(two_q(), two_row("It was $5,000.", cited=("b",), latency=3000)),
        report.score(make_q("t1"), make_row("t1")),
    ]
    first, second = report.summarize_two_source(rows)
    assert (first.arm, second.arm) == ("system", "baseline")
    assert (first.n, first.part_a_right, first.part_a_cited) == (3, 2, 2)
    assert (first.part_b_right, first.part_b_cited, first.both_right, first.overall) == (3, 2, 2, 1)
    assert (first.p50_ms, first.p95_ms) == (2000.0, 2900.0)
    assert (second.n, second.both_right, second.overall) == (1, 1, 1)
    assert isinstance(first.p50_ms, float)
    assert all(isinstance(v, int) for v in (first.n, first.both_right, first.overall))


# --- list rows --------------------------------------------------------------------------


def list_q(n=4, kind="sql", **kwargs):
    return make_q("s1", kind=kind, gold_ids=late_ids(n), gold_answer="x", **kwargs)


def list_row(answer="", cited=(), **kwargs):
    return make_row("s1", kind="sql", answer=answer, cited=cited, **kwargs)


def test_list_precision_and_recall_use_cited_ids_only():
    """Fails if header/empty ids count as listed, or another ticker's id is not a wrong listing."""
    cited = (late_ids(4)[0], late_ids(4)[1], f"{LATE}header", f"{LATE}empty", "late_payments:X:v9")
    cited += ("company_overview:T",)
    out = report.score(list_q(), list_row(cited=cited))
    assert out.list_precision == pytest.approx(2 / 3)
    assert out.list_recall == pytest.approx(2 / 4)


def test_list_row_with_nothing_listed_has_no_precision_and_zero_recall():
    out = report.score(list_q(), list_row(cited=(f"{LATE}header",)))
    assert out.list_precision is None
    assert out.list_recall == 0.0


@pytest.mark.parametrize(
    ("answer", "ok"),
    [
        ("late_payments for T: 10 rows. Stray 40 elsewhere.", False),
        ("Late payments, showing 10 of 40 rows.", True),
        ("Showing 10 of 40 rows", True),
        ("There are 40 rows in total.", True),
        ("Forty payments were late.", False),
        ("Showing 10 of 40 rows, 10 rows are quoted.", False),
        ("Showing 10 of 40 rows, 40 rows in all.", True),
    ],
)
def test_total_correct_compares_every_stated_total_with_the_gold_total(answer, ok):
    """Fails if a stray number counts, the showing phrase is case sensitive, a 'showing' pair
    counts its first number, or one matching total is enough."""
    out = report.score(list_q(40), list_row(answer=answer))
    assert out.total_correct is ok


def test_total_correct_reads_thousands_separators():
    out = report.score(list_q(1240), list_row(answer="Showing 5 of 1,240 rows"))
    assert out.total_correct is True


def test_total_correct_is_false_on_a_row_that_did_not_answer():
    out = report.score(list_q(40), list_row(answer="Showing 10 of 40 rows", outcome="error"))
    assert out.total_correct is False


@pytest.mark.parametrize(
    "question",
    [
        list_q(kind="tenk"),
        list_q(kind="anomaly"),
        make_q("s1", kind="sql", gold_ids=(*late_ids(2), "top_transactions:T:1")),
        make_q("s1", kind="sql", gold_ids=("company_overview:T",)),
        make_q("s1", kind="sql", gold_ids=()),
    ],
)
def test_non_list_rows_have_no_list_scores(question):
    """Fails if a row that is not a late-payments list of a sql kind gets list scores."""
    out = report.score(question, make_row("s1", kind=question.kind, cited=late_ids(2)))
    assert (out.list_precision, out.list_recall, out.total_correct) == (None, None, None)


def test_heldout_sql_late_rows_are_list_rows():
    out = report.score(list_q(kind="heldout_sql"), list_row(answer="4 rows", cited=late_ids(4)))
    assert (out.list_precision, out.list_recall, out.total_correct) == (1.0, 1.0, True)


# --- group summary ----------------------------------------------------------------------


def test_group_summary_adds_lenient_hedged_and_list_fields():
    """Fails if lenient/hedged counts use the strict rows, list precision is averaged over rows
    without a value, or recall skips the rows that listed nothing."""
    qs = [make_q(f"s{i}", kind="sql", gold_ids=late_ids(4), gold_answer="x") for i in range(3)]
    rows = [
        make_row("s0", kind="sql", answer="Showing 4 of 4 rows", cited=(*late_ids(4)[:2],)),
        make_row("s1", kind="sql", answer="2 rows", cited=(late_ids(4)[0], "late_payments:X:v1")),
        make_row("s2", kind="sql", answer="none", cited=(f"{LATE}empty",)),
    ]
    scored = [report.score(q, r) for q, r in zip(qs, rows, strict=True)]
    (s,) = report.summarize(scored)
    assert (s.list_n, s.total_correct_n) == (3, 1)
    assert s.list_precision == pytest.approx((1.0 + 0.5) / 2)
    assert s.list_recall == pytest.approx((0.5 + 0.25 + 0.0) / 3)
    assert (s.lenient_n, s.hedged_n) == (0, 0)


def test_group_summary_lenient_rate_and_hedged_count():
    qs = [
        make_q("t1", gold_number=100.0, gold_answer="100"),
        make_q("t2", gold_number=1.0, gold_answer="On page S-1"),
        make_q("t3", gold_answer="No number here"),
    ]
    rows = [
        make_row("t1", answer="One source says 100, another source says 300."),
        make_row("t2", answer="page S-1"),
        make_row("t3", answer="5"),
    ]
    (s,) = report.summarize([report.score(q, r) for q, r in zip(qs, rows, strict=True)])
    assert s.lenient_n == 2
    assert s.lenient_match_rate == 1.0
    assert s.hedged_n == 1
    assert s.numeric_n == 1


def test_summaries_come_in_kinds_order_then_arm_order():
    """Fails if groups follow input order or put baseline after the ablation arms.

    Spec: kinds in KINDS order (tenk, sql, anomaly, two_source, heldout_sql, heldout_anomaly),
    arms in ARM_ORDER."""
    kinds = ("heldout_anomaly", "two_source", "anomaly", "heldout_sql", "sql", "tenk")
    scored = []
    for kind in kinds:
        q = make_q(f"{kind}-1", kind=kind)
        for arm in ("system_dense", "system_guard_off", "baseline", "system"):
            scored.append(report.score(q, make_row(q.id, arm=arm, kind=kind)))
    order = [(s.kind, s.arm) for s in report.summarize(scored)]
    spec_kinds = ("tenk", "sql", "anomaly", "two_source", "heldout_sql", "heldout_anomaly")
    arms = ("system", "baseline", "system_guard_off", "system_dense")
    assert order == [(k, a) for k in spec_kinds for a in arms]
