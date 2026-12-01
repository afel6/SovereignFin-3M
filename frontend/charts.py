"""Render approved chart types with a tabular view of the original rows."""

import altair as alt
import pandas as pd
import streamlit as st

from orchestrator.api_contract import ChartSpec, ChartValue

MAX_SAFE_BROWSER_INTEGER = (1 << 53) - 1
ROW_TITLE = "Row"
CHART_ALT = "Chart. The data table lists the source rows."
NO_VALUES = "No plottable values. See the data table."
PIE_LEFT_OUT = "The pie shows only numbers above zero. See the data table for every row."
# Each colour has at least 3:1 contrast on the light and the dark chart background.
MARK_COLOURS = ["#138a7c", "#3d6fe0", "#c45f0e", "#9a5ccf", "#d0457f", "#5e8a1a"]
COLOUR_SCALE = alt.Scale(range=MARK_COLOURS)
PIE_INNER_RADIUS = 44
X_LABEL_ANGLE = -25
X_LABEL_LIMIT = 115
# sprintf-js prints the browser's shortest text for the number; "plain" rounds some floats.
EXACT_NUMBER = "%g"
# Vega cannot draw a constant text equal to an Object.prototype property name: the chart stays
# blank, or shows "[object Object]". Such a field name gets no axis or legend title; the
# tooltip, the mark description and the data table still show it.
UNDRAWABLE_TITLES = frozenset(
    {
        "__defineGetter__",
        "__defineSetter__",
        "__lookupGetter__",
        "__lookupSetter__",
        "__proto__",
        "constructor",
        "hasOwnProperty",
        "isPrototypeOf",
        "propertyIsEnumerable",
        "toLocaleString",
        "toString",
        "valueOf",
    }
)


def beyond_browser_precision(value: ChartValue) -> bool:
    """Whether a number cell is larger than a browser number holds exactly."""
    return isinstance(value, (int, float)) and abs(value) > MAX_SAFE_BROWSER_INTEGER


def show_table(rows: list[dict[str, ChartValue]]) -> None:
    frame = pd.DataFrame(rows, dtype=object)
    numbers = {}
    for name, column in frame.items():
        values = column.dropna()
        types = {type(value) for value in values}
        mixes_text = str in types and len(types) > 1
        if mixes_text or any(beyond_browser_precision(value) for value in values):
            # Keep mixed cells and exact large numbers readable through Arrow and the grid.
            frame[name] = column.astype("string")
        elif types and str not in types:
            # Show the number as sent, not the grid's default of 4 decimals.
            numbers[name] = st.column_config.NumberColumn(format=EXACT_NUMBER)
    st.dataframe(frame, hide_index=True, width="stretch", column_config=numbers)


def x_title(spec: ChartSpec) -> str:
    return ROW_TITLE if spec.x_field is None else spec.x_field


def guide_title(name: str) -> str | None:
    """An axis or legend title as sent, or None when Vega cannot draw it."""
    return None if name in UNDRAWABLE_TITLES else name


def category_of(spec: ChartSpec, row: dict[str, ChartValue], position: int) -> str | None:
    if spec.x_field is None or spec.x_field not in row:
        return str(position)
    cell = row[spec.x_field]
    return None if cell is None else str(cell)


def plot_value(cell: ChartValue) -> int | float | None:
    """The number a browser can draw for a cell, or None when it draws nothing."""
    if not isinstance(cell, (int, float)):
        return None
    if not beyond_browser_precision(cell):
        return cell
    try:
        return float(cell)
    except OverflowError:  # beyond the largest float: only the data table shows it
        return None


def chart_records(spec: ChartSpec) -> list[dict[str, ChartValue]]:
    # Internal field names keep dots, brackets and colons in API keys literal; the label is
    # the one plain-text field the tooltip and the mark description read.
    title = x_title(spec)
    records = []
    for position, row in enumerate(spec.data, start=1):
        category = category_of(spec, row, position)
        shown = "null" if category is None else category
        for field in spec.y_fields:
            cell = row.get(field)
            value = plot_value(cell)
            if value is None or (spec.chart_type == "pie" and value <= 0):
                continue
            label = f"{title}: {shown}; Series: {field}; Value: {cell}"
            records.append(
                {
                    "category": category,
                    "position": position,
                    "series": field,
                    "value": value,
                    "label": label,
                }
            )
    return records


def build_chart(spec: ChartSpec, records: list[dict[str, ChartValue]]) -> alt.TopLevelMixin:
    base = alt.Chart(pd.DataFrame(records)).encode(tooltip="label:N", description="label:N")
    several = len(spec.y_fields) > 1
    if spec.chart_type == "pie":
        chart = base.mark_arc(innerRadius=PIE_INNER_RADIUS).encode(
            theta=alt.Theta("value:Q", stack=True),
            color=alt.Color("category:N", title=guide_title(x_title(spec)), scale=COLOUR_SCALE),
        )
        return chart.facet(row=alt.Row("series:N", title=None)) if several else chart
    chart = base.encode(
        x=alt.X(
            "category:N",
            title=guide_title(x_title(spec)),
            sort=alt.SortField("position"),
            axis=alt.Axis(labelAngle=X_LABEL_ANGLE, labelLimit=X_LABEL_LIMIT),
        ),
        y=alt.Y("value:Q", title="Value" if several else guide_title(spec.y_fields[0])),
    )
    if several:
        chart = chart.encode(color=alt.Color("series:N", title="Series", scale=COLOUR_SCALE))
    if spec.chart_type == "bar":
        chart = chart.mark_bar(color=MARK_COLOURS[0])
        return chart.encode(xOffset="series:N") if several else chart
    return chart.mark_line(point=True, color=MARK_COLOURS[0]).encode(order="position:Q")


def show_chart(spec: ChartSpec) -> None:
    st.text(spec.title)
    if spec.chart_type == "table":
        show_table(spec.data)
        return

    records = chart_records(spec)
    if records:
        st.altair_chart(build_chart(spec, records), width="stretch", alt=CHART_ALT)
        if spec.chart_type == "pie" and len(records) < len(spec.data) * len(spec.y_fields):
            st.caption(PIE_LEFT_OUT)
    else:
        st.caption(NO_VALUES)
    with st.expander("Data table"):
        show_table(spec.data)
