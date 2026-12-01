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
INDEX_KEY = "_index"
POSITION_KEY_PREFIX = "_pos:"
# Vega cannot draw a constant text equal to an Object.prototype property name: the chart stays
# blank, or shows "[object Object]". Such a field name gets no axis, legend or pie title; the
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


def config_key(position: int, name: str) -> int | str:
    """The grid's column config key: the name, or the position for a name the grid reserves."""
    # The grid applies no "_index" key to a data column and reads a "_pos:N" key as column N
    # (the hidden index is 0). Known limit: a text column named "_pos:N" still takes the
    # format when column N is a number column with such a reserved name.
    return position if name == INDEX_KEY or name.startswith(POSITION_KEY_PREFIX) else name


def show_table(rows: list[dict[str, ChartValue]]) -> None:
    frame = pd.DataFrame(rows, dtype=object)
    numbers = {}
    for position, (name, column) in enumerate(frame.items(), start=1):
        values = column.dropna()
        types = {type(value) for value in values}
        mixes_text = str in types and len(types) > 1
        if mixes_text or any(beyond_browser_precision(value) for value in values):
            # Keep mixed cells and exact large numbers readable through Arrow and the grid.
            frame[name] = column.astype("string")
        elif types and str not in types:
            # Show the number as sent, not the grid's default of 4 decimals.
            numbers[config_key(position, name)] = st.column_config.NumberColumn(format=EXACT_NUMBER)
    st.dataframe(frame, hide_index=True, width="stretch", column_config=numbers)


def uses_row_numbers(spec: ChartSpec) -> bool:
    """Whether rows sit on their row numbers: no x field, or a row without it."""
    return spec.x_field is None or any(spec.x_field not in row for row in spec.data)


def x_title(spec: ChartSpec) -> str:
    return ROW_TITLE if uses_row_numbers(spec) else spec.x_field


def guide_title(name: str) -> str | None:
    """An axis or legend title as sent, or None when Vega cannot draw it."""
    return None if name in UNDRAWABLE_TITLES else name


def categories(spec: ChartSpec) -> list[str | None]:
    """Each row's x category: its x cell as text, or its row number."""
    if uses_row_numbers(spec):
        return [str(position) for position in range(1, len(spec.data) + 1)]
    return [None if row[spec.x_field] is None else str(row[spec.x_field]) for row in spec.data]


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
    for position, (row, category) in enumerate(
        zip(spec.data, categories(spec), strict=True), start=1
    ):
        shown = "null" if category is None else category
        for series_position, field in enumerate(spec.y_fields, start=1):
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
                    "series_position": series_position,
                    "value": value,
                    "label": label,
                }
            )
    return records


def pie_per_series(
    spec: ChartSpec, pie: alt.Chart, records: list[dict[str, ChartValue]]
) -> alt.VConcatChart:
    # Vega groups a facet by the series name as an object key, so a series named "__proto__"
    # would lose its slices; each pie picks its series by position instead.
    parts = []
    for position in sorted({record["series_position"] for record in records}):
        part = pie.transform_filter(alt.datum.series_position == position)
        title = guide_title(spec.y_fields[position - 1])
        parts.append(part if title is None else part.properties(title=title))
    return alt.vconcat(*parts)


def build_chart(spec: ChartSpec, records: list[dict[str, ChartValue]]) -> alt.TopLevelMixin:
    base = alt.Chart(pd.DataFrame(records)).encode(tooltip="label:N", description="label:N")
    several = len(spec.y_fields) > 1
    if spec.chart_type == "pie":
        chart = base.mark_arc(innerRadius=PIE_INNER_RADIUS).encode(
            theta=alt.Theta("value:Q", stack=True),
            color=alt.Color("category:N", title=guide_title(x_title(spec)), scale=COLOUR_SCALE),
        )
        return pie_per_series(spec, chart, records) if several else chart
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
    # Each line is grouped by its series position, never by the name (see pie_per_series).
    return chart.mark_line(point=True, color=MARK_COLOURS[0]).encode(
        order="position:Q", detail="series_position:O"
    )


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
