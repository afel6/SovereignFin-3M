"""Integration tests for the dashboard chart panel."""

import pytest

from frontend.tests.conftest import UNTRUSTED, submit


@pytest.mark.parametrize("chart_type", ["bar", "line", "pie", "table"])
def test_chart_and_table(dashboard, chart_type):
    at, _, reply = dashboard
    rows = [{"period.start": "Q1", "amount[USD]": 25, "note": UNTRUSTED}]
    reply["chart"] = {
        "chart_type": chart_type,
        "title": UNTRUSTED,
        "x_field": "period.start",
        "y_fields": ["amount[USD]"],
        "data": rows,
    }
    submit(at.run())
    assert not at.exception
    assert UNTRUSTED in [item.value for item in at.text]
    assert all(UNTRUSTED not in item.value for item in [*at.markdown, *at.subheader])
    assert len(at.dataframe) == 1
    assert at.dataframe[0].value.to_dict("records") == rows
    assert len(at.get("vega_lite_chart")) == (chart_type != "table")
    assert any(item.label == "Data table" for item in at.expander) == (chart_type != "table")


def test_absent_and_empty_chart(dashboard):
    at, _, reply = dashboard
    submit(at.run())
    assert not at.dataframe and not at.get("vega_lite_chart")
    reply["chart"] = {
        "chart_type": "line",
        "title": "Empty series",
        "x_field": None,
        "y_fields": ["net"],
        "data": [],
    }
    submit(at)
    assert not at.exception and len(at.dataframe) == 1 and not at.get("vega_lite_chart")
    assert "Empty series" in [item.value for item in at.text]


def test_table_preserves_large_integers_and_mixed_cells(dashboard):
    at, _, reply = dashboard
    reply["chart"] = {
        "chart_type": "table",
        "title": "Exact amounts",
        "x_field": None,
        "y_fields": [],
        "data": [
            {"balance": 9007199254740993, "reference": "pending"},
            {"balance": None, "reference": 12},
        ],
    }
    submit(at.run())
    assert not at.exception
    rows = at.dataframe[0].value
    assert rows.iloc[0]["balance"] == "9007199254740993"
    assert rows.iloc[1]["reference"] == "12"
