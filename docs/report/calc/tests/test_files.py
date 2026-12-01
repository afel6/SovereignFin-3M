"""Input shape checks: one CalcError line that names the field, never a Python error."""

import re

import pytest

from docs.report.calc.files import (
    ANY,
    NUMBER,
    POSITIVE,
    STR,
    TEXT,
    CalcError,
    check,
    number,
    whole,
)

SCHEMA = {
    "name": TEXT,
    "note?": STR,
    "size": POSITIVE,
    "items": [{"id": TEXT, "x": NUMBER}],
    "table": {"*": {"k": ANY}},
}
GOOD = {"name": "n", "size": 2, "items": [{"id": "a", "x": -1.5}], "table": {"r": {"k": None}}}


def test_a_matching_value_passes():
    check(GOOD, SCHEMA, "f.json")
    check({**GOOD, "note": ""}, SCHEMA, "f.json")


@pytest.mark.parametrize(
    ("change", "where"),
    [
        ({"name": ""}, "f.json.name"),
        ({"name": 5}, "f.json.name"),
        ({"note": 5}, "f.json.note"),
        ({"size": 0}, "f.json.size"),
        ({"size": True}, "f.json.size"),
        ({"size": float("inf")}, "f.json.size"),
        ({"size": 10**400}, "f.json.size"),
        ({"items": {"id": "a"}}, "f.json.items"),
        ({"items": [{"id": "a", "x": float("nan")}]}, "f.json.items[0].x"),
        ({"items": [{"id": "a"}]}, "f.json.items[0]"),
        ({"table": {"r": 3}}, "f.json.table.r"),
        ({"table": {"r": {}}}, "f.json.table.r"),
    ],
    ids=[
        "empty-text",
        "number-for-text",
        "number-for-str",
        "zero-for-positive",
        "bool-for-number",
        "infinity",
        "too-large",
        "object-for-list",
        "nan",
        "missing-field",
        "scalar-for-object",
        "missing-field-under-star",
    ],
)
def test_a_wrong_value_names_its_place(change, where):
    with pytest.raises(CalcError, match="^" + re.escape(where) + ":"):
        check({**GOOD, **change}, SCHEMA, "f.json")


def test_an_absent_optional_field_passes_and_a_missing_one_is_named():
    check({k: v for k, v in GOOD.items() if k != "note"}, SCHEMA, "f.json")
    with pytest.raises(CalcError, match="missing field 'size'"):
        check({k: v for k, v in GOOD.items() if k != "size"}, SCHEMA, "f.json")


@pytest.mark.parametrize(
    ("value", "high", "ok"),
    [(1, None, True), (0, None, False), (2.0, None, False), (True, None, False), (5, 5, True)]
    + [(6, 5, False), ("3", None, False)],
)
def test_whole_accepts_only_whole_numbers_in_range(value, high, ok):
    if ok:
        assert whole(value, "f.json n", 1, high) == value
    else:
        with pytest.raises(CalcError, match="^f.json n must be a whole number"):
            whole(value, "f.json n", 1, high)


@pytest.mark.parametrize("raw", [float("inf"), float("nan"), 10**400])
def test_number_refuses_values_that_are_not_finite(raw):
    with pytest.raises(CalcError):
        number({"k": {"value": raw}}, "k", "f.json")
