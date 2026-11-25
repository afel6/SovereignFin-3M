"""Pure-function tests of the chart builder and the table view."""

import json
import math

from frontend.fallback import charts
from frontend.fallback.tests.conftest import chart
from orchestrator.api_contract import ChartSpec


def spec(chart_type: str = "bar", **overrides) -> ChartSpec:
    return ChartSpec.model_validate(chart(chart_type, **overrides))


def plotted(built) -> list:
    return built.data[charts.VALUE].tolist()


def test_string_cell_charts_as_a_gap():
    """Catches a numeric string being plotted as a number."""
    built = charts.build_chart(spec(data=[{"vendor_name": "A", "late_count": "3.5"}]))
    assert math.isnan(plotted(built)[0])


def test_huge_integer_charts_as_a_gap_and_the_table_keeps_its_digits():
    """Catches an OverflowError, or digits lost in the table."""
    huge = 10**400
    one = spec(data=[{"vendor_name": "A", "late_count": huge}])
    assert math.isnan(plotted(charts.build_chart(one))[0])
    assert charts.table_frame(one)["late_count"].tolist() == [str(huge)]


def test_integer_charts_as_a_float():
    built = charts.build_chart(spec(data=[{"vendor_name": "A", "late_count": 3}]))
    assert plotted(built) == [3.0]


def test_null_category_gives_an_empty_label():
    built = charts.build_chart(spec(data=[{"vendor_name": None, "late_count": 1}]))
    assert built.data[charts.LABEL].tolist() == [""]


def test_two_series_line_chart_has_color_by_series():
    data = [{"vendor_name": "A", "late_count": 3, "paid_count": 9}]
    built = charts.build_chart(spec("line", y_fields=["late_count", "paid_count"], data=data))
    encoding = json.loads(built.to_json())["encoding"]
    assert encoding["color"]["field"] == charts.SERIES


def test_pie_uses_only_the_first_value_field():
    data = [{"vendor_name": "A", "late_count": 3, "paid_count": 9}]
    built = charts.build_chart(spec("pie", y_fields=["late_count", "paid_count"], data=data))
    assert set(built.data[charts.SERIES]) == {"late_count"}
    assert plotted(built) == [3.0]
