"""Turns a chart spec from the API into an Altair chart and a plain-text table."""

import altair as alt
import pandas as pd

from orchestrator.api_contract import ChartSpec

LABEL = "label"
SERIES = "series"
VALUE = "value"
DEFAULT_X_TITLE = "Row"
DEFAULT_VALUE_TITLE = "Value"


def table_frame(chart: ChartSpec) -> pd.DataFrame:
    """One row per data row; every cell is text, missing cells are empty."""
    keys = list(dict.fromkeys(key for row in chart.data for key in row))
    columns = {
        key: [None if row.get(key) is None else str(row[key]) for row in chart.data] for key in keys
    }
    return pd.DataFrame(columns, dtype="string")


def _number(cell: object) -> float | None:
    if not isinstance(cell, int | float):
        return None
    try:
        return float(cell)
    except OverflowError:
        return None


def _long_frame(chart: ChartSpec, fields: list[str]) -> pd.DataFrame:
    labels: list[str] = []
    series: list[str] = []
    values: list[float | None] = []
    for number, row in enumerate(chart.data, start=1):
        if chart.x_field is None:
            label = str(number)
        else:
            cell = row.get(chart.x_field)
            label = "" if cell is None else str(cell)
        for field in fields:
            labels.append(label)
            series.append(field)
            values.append(_number(row.get(field)))
    return pd.DataFrame(
        {
            LABEL: pd.Series(labels, dtype="object"),
            SERIES: pd.Series(series, dtype="object"),
            VALUE: pd.Series(values, dtype="float64"),
        }
    )


def _x_title(chart: ChartSpec) -> str:
    return chart.x_field or DEFAULT_X_TITLE


def _value_title(chart: ChartSpec) -> str:
    return chart.y_fields[0] if len(chart.y_fields) == 1 else DEFAULT_VALUE_TITLE


def _bar(data: pd.DataFrame, chart: ChartSpec) -> alt.Chart:
    encodings = {
        "y": alt.Y(field=LABEL, type="nominal", sort=None, title=_x_title(chart)),
        "x": alt.X(field=VALUE, type="quantitative", title=_value_title(chart)),
    }
    if len(chart.y_fields) > 1:
        encodings["color"] = alt.Color(field=SERIES, type="nominal", title=None)
        encodings["yOffset"] = alt.YOffset(field=SERIES, type="nominal")
    return alt.Chart(data).mark_bar().encode(**encodings)


def _line(data: pd.DataFrame, chart: ChartSpec) -> alt.Chart:
    encodings = {
        "x": alt.X(field=LABEL, type="ordinal", sort=None, title=_x_title(chart)),
        "y": alt.Y(field=VALUE, type="quantitative", title=_value_title(chart)),
    }
    if len(chart.y_fields) > 1:
        encodings["color"] = alt.Color(field=SERIES, type="nominal", title=None)
    return alt.Chart(data).mark_line(point=True).encode(**encodings)


def _pie(data: pd.DataFrame, chart: ChartSpec) -> alt.Chart:
    return (
        alt.Chart(data)
        .mark_arc()
        .encode(
            theta=alt.Theta(field=VALUE, type="quantitative"),
            color=alt.Color(field=LABEL, type="nominal", sort=None, title=_x_title(chart)),
        )
    )


def build_chart(chart: ChartSpec) -> alt.Chart | None:
    """The Altair chart, or None when the spec is a table or has no value fields."""
    if chart.chart_type == "table" or not chart.y_fields:
        return None
    if chart.chart_type == "pie":
        return _pie(_long_frame(chart, chart.y_fields[:1]), chart)
    data = _long_frame(chart, chart.y_fields)
    return _bar(data, chart) if chart.chart_type == "bar" else _line(data, chart)
