"""Render approved chart types with a tabular view of the original rows."""

import altair as alt
import pandas as pd
import streamlit as st

from orchestrator.api_contract import ChartSpec, ChartValue

MAX_SAFE_BROWSER_INTEGER = (1 << 53) - 1


def show_table(rows: list[dict[str, ChartValue]]) -> None:
    frame = pd.DataFrame(rows, dtype=object)
    for name, column in frame.items():
        values = column.dropna()
        types = {type(value) for value in values}
        large_integer = any(
            isinstance(value, int) and abs(value) > MAX_SAFE_BROWSER_INTEGER for value in values
        )
        if len(types) > 1 or large_integer:
            # Keep mixed cells and exact integers readable through Arrow and the browser grid.
            frame[name] = column.astype("string")
    st.dataframe(frame, hide_index=True, width="stretch")


def chart_records(spec: ChartSpec) -> list[dict[str, ChartValue]]:
    # Use internal field names so dots, brackets, and colons in API keys stay literal.
    records = []
    for index, row in enumerate(spec.data, start=1):
        category = row.get(spec.x_field) if spec.x_field is not None else index
        for field in spec.y_fields:
            value = row.get(field)
            if isinstance(value, (int, float)) and (spec.chart_type != "pie" or value > 0):
                records.append(
                    {
                        "category": category,
                        "position": index,
                        "series": field,
                        "value": value,
                    }
                )
    return records


def show_chart(spec: ChartSpec) -> None:
    st.text(spec.title)
    if spec.chart_type == "table":
        show_table(spec.data)
        return

    records = chart_records(spec)
    if records:
        base = alt.Chart(alt.Data(values=records)).encode(
            tooltip=[
                alt.Tooltip("category:N", title=spec.x_field or "Row"),
                alt.Tooltip("series:N", title="Series"),
                alt.Tooltip("value:Q", title="Value"),
            ]
        )
        if spec.chart_type == "pie":
            chart = base.mark_arc(innerRadius=44).encode(
                theta=alt.Theta("value:Q", stack=True),
                color=alt.Color("category:N", title=spec.x_field or "Row"),
            )
            if len(spec.y_fields) > 1:
                chart = chart.facet(row=alt.Row("series:N", title=None))
        else:
            chart = base.encode(
                x=alt.X(
                    "category:N",
                    title=spec.x_field or "Row",
                    sort=alt.SortField("position"),
                    axis=alt.Axis(labelAngle=-25, labelLimit=115),
                ),
                y=alt.Y("value:Q", title=spec.y_fields[0] if len(spec.y_fields) == 1 else "Value"),
            )
            if len(spec.y_fields) > 1:
                chart = chart.encode(color=alt.Color("series:N", title="Series"))
            if spec.chart_type == "bar":
                chart = chart.mark_bar(color="#39c9b3")
                if len(spec.y_fields) > 1:
                    chart = chart.encode(xOffset="series:N")
            else:
                chart = chart.mark_line(point=True, color="#39c9b3").encode(order="position:Q")
        st.altair_chart(chart, width="stretch", alt="Chart. The data table lists the source rows.")
    else:
        st.caption("No plottable values. See the data table.")
    with st.expander("Data table"):
        show_table(spec.data)
