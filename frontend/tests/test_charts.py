"""Integration tests for the dashboard chart panel."""

import json

import pytest

from frontend.tests.conftest import UNTRUSTED, chart_views, contrast, submit

NO_VALUES = "No plottable values. See the data table."
PIE_LEFT_OUT = "The pie shows only numbers above zero. See the data table for every row."
# Tooltip and mark description read one plain-text field, never a key built from a field name.
LABEL = {"field": "label", "type": "nominal"}
MARKS = {"bar": "bar", "line": "line", "pie": "arc"}
# Chart backgrounds of the light and dark colour schemes; marks need 3:1 on both (WCAG 1.4.11).
BACKGROUNDS = ("#ffffff", "#171614")
MIN_MARK_CONTRAST = 3
EXACT_NUMBER = {"type_config": {"type": "number", "format": "%g"}}


def mark_colours(layer):
    mark = layer["mark"]
    own = [mark["color"]] if isinstance(mark, dict) and "color" in mark else []
    return own + layer["encoding"].get("color", {}).get("scale", {}).get("range", [])


def assert_readable_marks(layer):
    colours = mark_colours(layer)
    assert colours
    assert all(contrast(c, bg) >= MIN_MARK_CONTRAST for c in colours for bg in BACKGROUNDS)


def mark_type(layer):
    mark = layer["mark"]
    return mark if isinstance(mark, str) else mark["type"]


def drawn_title(channel):
    # Streamlit sends a null legend title as " ", which draws no title either.
    title = channel["title"]
    return None if title == " " else title


def captions(at):
    return [item.value for item in at.caption]


def show(dashboard, **chart):
    at, _, reply = dashboard
    reply["chart"] = {"title": "Chart", "x_field": None, "y_fields": [], "data": [], **chart}
    submit(at.run())
    assert not at.exception
    return at


def plotted_rows(at, *keys):
    [(_, rows)] = chart_views(at)
    return [tuple(row[key] for key in keys) for row in rows]


@pytest.mark.parametrize("chart_type", ["bar", "line", "pie", "table"])
def test_chart_and_table(dashboard, chart_type):
    title = f"Chart {UNTRUSTED}"
    rows = [{"period.start": "Q1", "amount[USD]": 25, "note": UNTRUSTED}]
    at = show(
        dashboard,
        chart_type=chart_type,
        title=title,
        x_field="period.start",
        y_fields=["amount[USD]"],
        data=rows,
    )
    assert title in [item.value for item in at.text]
    assert all(title not in item.value for item in [*at.markdown, *at.subheader])
    assert len(at.dataframe) == 1
    assert at.dataframe[0].value.to_dict("records") == rows
    assert any(item.label == "Data table" for item in at.expander) == (chart_type != "table")
    assert PIE_LEFT_OUT not in captions(at)
    if chart_type == "table":
        assert not at.get("vega_lite_chart")
        return
    [(spec, plotted)] = chart_views(at)
    assert "name" in spec.get("data", {})
    encoding = spec["encoding"]
    assert mark_type(spec) == MARKS[chart_type]
    assert encoding["tooltip"] == LABEL and encoding["description"] == LABEL
    if chart_type == "pie":
        assert encoding["theta"]["field"] == "value"
        assert encoding["color"]["title"] == "period.start"
    else:
        assert (encoding["x"]["field"], encoding["y"]["field"]) == ("category", "value")
        assert (encoding["x"]["title"], encoding["y"]["title"]) == ("period.start", "amount[USD]")
    assert [(row["category"], row["value"], row["label"]) for row in plotted] == [
        ("Q1", 25, "period.start: Q1; Series: amount[USD]; Value: 25")
    ]
    assert_readable_marks(spec)


@pytest.mark.parametrize("chart_type", ["bar", "line", "pie"])
def test_two_series(dashboard, chart_type):
    rows = [
        {"quarter": "Q1", "revenue": 10, "cost": 4},
        {"quarter": "Q2", "revenue": 14, "cost": 6},
    ]
    at = show(
        dashboard, chart_type=chart_type, x_field="quarter", y_fields=["revenue", "cost"], data=rows
    )
    assert sorted(plotted_rows(at, "series", "category", "value")) == [
        ("cost", "Q1", 4),
        ("cost", "Q2", 6),
        ("revenue", "Q1", 10),
        ("revenue", "Q2", 14),
    ]
    [(spec, _)] = chart_views(at)
    layer = spec["vconcat"][0] if chart_type == "pie" else spec
    encoding = layer["encoding"]
    assert mark_type(layer) == MARKS[chart_type]
    assert encoding["tooltip"] == LABEL and encoding["description"] == LABEL
    assert_readable_marks(layer)
    assert len(encoding["color"]["scale"]["range"]) >= len(rows)
    if chart_type == "pie":
        assert [part["title"] for part in spec["vconcat"]] == ["revenue", "cost"]
        assert (encoding["color"]["field"], encoding["color"]["title"]) == ("category", "quarter")
        return
    assert (encoding["color"]["field"], encoding["color"]["title"]) == ("series", "Series")
    assert encoding["y"]["title"] == "Value"
    assert ("xOffset" in encoding) == (chart_type == "bar")


# Vega groups a pie facet or a line by the series name as an object key, so a series named
# "__proto__" would lose its marks; marks are grouped by the series position instead.
@pytest.mark.parametrize("chart_type", ["line", "pie"])
def test_series_named_like_an_object_property_draws(dashboard, chart_type):
    rows = [{"k": "A", "__proto__": 1, "b": 2, "c": 0}, {"k": "B", "__proto__": 3, "b": 1, "c": -1}]
    y_fields = ["__proto__", "b", "c"]
    at = show(dashboard, chart_type=chart_type, x_field="k", y_fields=y_fields, data=rows)
    plotted = sorted(plotted_rows(at, "series_position", "series", "category", "value"))
    drawn = [(1, "__proto__", "A", 1), (1, "__proto__", "B", 3), (2, "b", "A", 2), (2, "b", "B", 1)]
    [(spec, _)] = chart_views(at)
    if chart_type == "line":
        assert plotted == [*drawn, (3, "c", "A", 0), (3, "c", "B", -1)]
        assert spec["encoding"]["detail"] == {"field": "series_position", "type": "ordinal"}
        return
    assert plotted == drawn
    parts = spec["vconcat"]
    filters = [part["transform"] for part in parts]
    assert filters == [[{"filter": f"(datum.series_position === {n})"}] for n in (1, 2)]
    assert [part.get("title") for part in parts] == [None, "b"]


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
    assert NO_VALUES in captions(at)
    assert any(item.label == "Data table" for item in at.expander)


def test_pie_without_positive_values(dashboard):
    rows = [{"k": "A", "v": 0}, {"k": "B", "v": -3}]
    at = show(dashboard, chart_type="pie", x_field="k", y_fields=["v"], data=rows)
    assert not at.get("vega_lite_chart")
    assert NO_VALUES in captions(at) and PIE_LEFT_OUT not in captions(at)
    assert any(item.label == "Data table" for item in at.expander) and len(at.dataframe) == 1


def test_pie_notes_values_it_leaves_out(dashboard):
    rows = [{"k": "A", "v": 50}, {"k": "B", "v": -30}, {"k": "C", "v": 0}, {"k": "D", "v": "n/a"}]
    at = show(dashboard, chart_type="pie", x_field="k", y_fields=["v"], data=rows)
    assert plotted_rows(at, "category", "value") == [("A", 50)]
    assert PIE_LEFT_OUT in captions(at)


def test_same_chart_in_two_turns(dashboard):
    at, _, reply = dashboard
    rows = [{"quarter": "Q1", "revenue": 10}]
    reply["chart"] = dict(
        chart_type="bar", title="Revenue", x_field="quarter", y_fields=["revenue"], data=rows
    )
    submit(submit(at.run()))
    assert not at.exception
    assert len(chart_views(at)) == 2 and len(at.dataframe) == 2


def test_table_preserves_large_integers_and_mixed_cells(dashboard):
    edge = 9007199254740991  # the largest integer a browser number holds exactly
    rows = [
        {
            "balance": 9007199254740993,
            "reference": "pending",
            "rate": 10,
            "edge": edge,
            "big": 1e21,
            "_index": 0.987654321,
            "_pos:2": 0.5,
            "_pos:3": "text",
        },
        {"balance": None, "reference": 12, "rate": 2.5, "edge": -edge, "big": 12.5},
    ]
    at = show(dashboard, chart_type="table", title="Exact amounts", data=rows)
    table = at.dataframe[0]
    frame = table.value
    assert frame.iloc[0]["balance"] == "9007199254740993"
    assert frame.iloc[1]["reference"] == "12"
    assert frame["big"].tolist() == ["1e+21", "12.5"]
    assert str(frame["rate"].dtype) == "float64" and frame["rate"].tolist() == [10, 2.5]
    assert str(frame["edge"].dtype) == "int64" and frame["edge"].tolist() == [edge, -edge]
    # The grid applies no "_index" config to a data column and reads a "_pos:N" key as column N,
    # so number columns with those names are shown as text and no position key is sent.
    reserved = (frame.iloc[0]["_index"], frame.iloc[0]["_pos:2"], frame.iloc[0]["_pos:3"])
    assert reserved == ("0.987654321", "0.5", "text")
    columns = json.loads(table.proto.columns)
    exact = {name for name, config in columns.items() if config == EXACT_NUMBER}
    assert exact == {"rate", "edge"}


def test_categories_are_cell_text(dashboard):
    rows = [
        {"quarter": 9007199254740993, "revenue": 14},
        {"quarter": None, "revenue": 9},
        {"quarter": "Q3", "revenue": 17},
    ]
    at = show(dashboard, chart_type="bar", x_field="quarter", y_fields=["revenue"], data=rows)
    categories = [c if isinstance(c, str) else None for (c,) in plotted_rows(at, "category")]
    assert categories == ["9007199254740993", None, "Q3"]


# A row without the x field puts every row on its row number, so a row number never shares the
# axis with a cell value.
@pytest.mark.parametrize("x_field", [None, "quarter"])
def test_rows_without_x_field_use_row_numbers(dashboard, x_field):
    rows = [{"v": 3}, {"quarter": "1", "v": 5}]
    at = show(dashboard, chart_type="line", x_field=x_field, y_fields=["v"], data=rows)
    [(spec, _)] = chart_views(at)
    assert spec["encoding"]["x"]["title"] == "Row"
    assert plotted_rows(at, "category", "label") == [
        ("1", "Row: 1; Series: v; Value: 3"),
        ("2", "Row: 2; Series: v; Value: 5"),
    ]


def test_empty_x_field_names_its_column(dashboard):
    rows = [{"": "a", "v": 3}, {"": "b", "v": 5}]
    at = show(dashboard, chart_type="bar", x_field="", y_fields=["v"], data=rows)
    [(spec, _)] = chart_views(at)
    assert spec["encoding"]["x"]["title"] == ""
    assert plotted_rows(at, "category", "label") == [
        ("a", ": a; Series: v; Value: 3"),
        ("b", ": b; Series: v; Value: 5"),
    ]


@pytest.mark.parametrize("chart_type", ["bar", "line", "pie"])
def test_integers_beyond_browser_precision_still_draw(dashboard, chart_type):
    huge = 2**64
    rows = [{"x": huge, "y": huge}, {"x": 3, "y": -(2**63) - 1}, {"x": 4, "y": 10**400}]
    at = show(dashboard, chart_type=chart_type, x_field="x", y_fields=["y"], data=rows)
    assert at.text_input(key="question") is not None
    assert len(at.dataframe) == 1
    expected = [(str(huge), float(huge), f"x: {huge}; Series: y; Value: {huge}")]
    if chart_type != "pie":
        expected.append(("3", float(-(2**63) - 1), f"x: 3; Series: y; Value: {-(2**63) - 1}"))
    assert plotted_rows(at, "category", "value", "label") == expected


# Vega draws no constant text equal to an Object.prototype property name, so those field
# names get no axis or legend title; every other name is the title as sent.
@pytest.mark.parametrize(
    ("x_field", "title"),
    [
        ("image", "image"),
        ("title", "title"),
        ("x\\", "x\\"),
        ("Value", "Value"),
        ("__proto__", None),
        ("constructor", None),
    ],
)
@pytest.mark.parametrize("chart_type", ["bar", "pie"])
def test_field_names_stay_plain_text(dashboard, chart_type, x_field, title):
    cell = 'foo:" onerror="window.__xss=1'
    rows = [{x_field: cell, "v": 3}]
    at = show(dashboard, chart_type=chart_type, x_field=x_field, y_fields=["v"], data=rows)
    [(spec, _)] = chart_views(at)
    encoding = spec["encoding"]
    assert encoding["tooltip"] == LABEL and encoding["description"] == LABEL
    assert drawn_title(encoding["color" if chart_type == "pie" else "x"]) == title
    assert plotted_rows(at, "label") == [(f"{x_field}: {cell}; Series: v; Value: 3",)]


def test_value_axis_named_like_an_object_property_has_no_title(dashboard):
    rows = [{"valueOf": "Q1", "toString": 3}]
    at = show(dashboard, chart_type="bar", x_field="valueOf", y_fields=["toString"], data=rows)
    [(spec, _)] = chart_views(at)
    assert (spec["encoding"]["x"]["title"], spec["encoding"]["y"]["title"]) == (None, None)
    assert plotted_rows(at, "label") == [("valueOf: Q1; Series: toString; Value: 3",)]
