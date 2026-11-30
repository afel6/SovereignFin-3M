"""Chart building: one chart per cited tool result, validated against the reply contract."""

import pytest

from orchestrator import chart
from orchestrator.api_contract import MAX_CHART_ROWS, ChartSpec

KIND_SPECS = [
    (
        "late_payments",
        "bar",
        "vendor_name",
        "late_count",
        "Late payments by vendor (synthetic ERP data)",
    ),
    (
        "vendor_payments",
        "bar",
        "vendor_name",
        "total_amount",
        "Payments by vendor (synthetic ERP data)",
    ),
    ("top_transactions", "table", None, "amount", "Largest transactions (synthetic ERP data)"),
    ("company_overview", "table", None, "total_amount", "Company overview (synthetic ERP data)"),
    (
        "anomaly_summary",
        "table",
        None,
        "flagged_count",
        "Flagged transactions by model (synthetic ERP data)",
    ),
    ("anomaly", "table", None, "score", "Highest anomaly scores (synthetic ERP data)"),
]


def result(kind: str | None, rows: list, evidence_ids: tuple[str, ...] = ("e1",)) -> dict:
    """A tool result of the given kind holding evidence items with those ids."""
    return {
        "evidence": [
            {"id": i, "source": "sql", "ticker": "AAPL", "text": "t"} for i in evidence_ids
        ],
        "rows": rows,
        "chart_kind": kind,
        "warnings": [],
    }


ROWS = [{"vendor_name": "Northwind", "late_count": 4, "total_amount": 1.5, "amount": 2}]


@pytest.mark.parametrize(
    ("kind", "chart_type", "x_field", "y_field", "title"),
    KIND_SPECS,
    ids=[spec[0] for spec in KIND_SPECS],
)
def test_each_kind_builds_its_chart(kind, chart_type, x_field, y_field, title):
    """Every kind gives its own type, axes and title, and the rows as data."""
    out = chart.build([result(kind, ROWS)], {"e1"})
    assert out == {
        "chart_type": chart_type,
        "title": title,
        "x_field": x_field,
        "y_fields": [y_field],
        "data": ROWS,
    }


def test_charts_table_covers_exactly_the_six_kinds():
    """The CHARTS table has no kind beyond the six named ones."""
    assert set(chart.CHARTS) == {spec[0] for spec in KIND_SPECS}


@pytest.mark.parametrize("kind", [spec[0] for spec in KIND_SPECS])
def test_built_chart_validates_as_chart_spec(kind):
    """A built chart is accepted by the reply contract's ChartSpec."""
    out = chart.build([result(kind, ROWS)], {"e1"})
    assert ChartSpec(**out).chart_type == out["chart_type"]


@pytest.mark.parametrize("kind", [spec[0] for spec in KIND_SPECS])
def test_titles_have_no_digit(kind):
    """digit_in_title: a title with a digit would trip the answer's number check."""
    assert not any(ch.isdigit() for ch in chart.CHARTS[kind][3])
    out = chart.build([result(kind, ROWS)], {"e1"})
    assert not any(ch.isdigit() for ch in out["title"])


def test_no_chart_when_nothing_is_cited():
    """chart_from_uncited_result: an empty citation set gives no chart."""
    assert chart.build([result("late_payments", ROWS)], set()) is None


def test_no_chart_when_cited_id_belongs_to_another_result():
    """A cited id that is not in the result's evidence gives no chart."""
    assert chart.build([result("late_payments", ROWS)], {"other"}) is None


def test_any_evidence_item_of_the_result_counts_as_cited():
    """Citing one of several evidence items of the result is enough."""
    res = result("late_payments", ROWS, ("h", "r1", "r2"))
    assert chart.build([res], frozenset({"r2"}))["chart_type"] == "bar"


def test_no_chart_for_no_results():
    """Empty and all-None inputs give None."""
    assert chart.build([], {"e1"}) is None
    assert chart.build([None, None], {"e1"}) is None


def test_no_chart_when_rows_are_empty():
    """A result without rows never makes a chart."""
    assert chart.build([result("late_payments", [])], {"e1"}) is None


def test_first_cited_result_wins():
    """first_not_best: with two cited results the earlier one is charted."""
    sql = result("late_payments", ROWS, ("s1",))
    anomaly = result("anomaly", [{"score": 0.9}], ("a1",))
    assert chart.build([sql, anomaly], {"s1", "a1"})["title"].startswith("Late payments")


def test_uncited_first_result_is_skipped_for_a_cited_later_one():
    """chart_from_uncited_result: only the cited result is charted."""
    sql = result("late_payments", ROWS, ("s1",))
    anomaly = result("anomaly", [{"score": 0.9}], ("a1",))
    out = chart.build([sql, anomaly], {"a1"})
    assert out["title"] == "Highest anomaly scores (synthetic ERP data)"
    assert out["data"] == [{"score": 0.9}]


def test_none_first_result_is_skipped():
    """A missing first result does not stop the search."""
    out = chart.build([None, result("anomaly", [{"score": 0.9}])], {"e1"})
    assert out["y_fields"] == ["score"]


@pytest.mark.parametrize("kind", [None, "unknown_kind"])
def test_result_without_a_known_kind_is_skipped(kind):
    """Results with no chart kind (rag, kg) or an unknown one are passed over."""
    later = result("anomaly", [{"score": 0.9}], ("a1",))
    out = chart.build([result(kind, ROWS, ("r1",)), later], {"r1", "a1"})
    assert out["y_fields"] == ["score"]
    assert chart.build([result(kind, ROWS, ("r1",))], {"r1"}) is None


def test_empty_first_result_is_skipped_for_a_later_one():
    """A cited result with no rows is passed over for the next cited one."""
    empty = result("late_payments", [], ("s1",))
    later = result("anomaly", [{"score": 0.9}], ("a1",))
    assert chart.build([empty, later], {"s1", "a1"})["y_fields"] == ["score"]


@pytest.mark.parametrize(("count", "expected"), [(499, 499), (500, 500), (600, 500)])
def test_rows_capped_at_500(count, expected):
    """no_chart_row_cap: more than 500 rows are cut to the first 500."""
    rows = [{"vendor_name": f"v{i}", "late_count": i} for i in range(count)]
    out = chart.build([result("late_payments", rows)], {"e1"})
    assert len(out["data"]) == expected
    assert out["data"] == rows[:MAX_CHART_ROWS]
    assert ChartSpec(**out)
