"""Function point analysis: IFPUG complexity bands, weights, VAF and AFP."""

import pytest

from docs.report.calc import fpa
from docs.report.calc.files import CalcError

GSC_ALL_THREE = [{"id": f"GSC-{n}", "name": "x", "rating": 3, "reason": "r"} for n in range(1, 15)]


@pytest.mark.parametrize(
    ("kind", "size", "det", "level"),
    [
        ("ILF", 1, 19, "Low"),
        ("ILF", 1, 50, "Low"),
        ("ILF", 1, 51, "Average"),
        ("ILF", 2, 19, "Low"),
        ("ILF", 2, 20, "Average"),
        ("ILF", 5, 51, "High"),
        ("ILF", 6, 19, "Average"),
        ("ILF", 6, 20, "High"),
        ("EIF", 3, 20, "Average"),
        ("EI", 0, 1, "Low"),
        ("EI", 1, 15, "Low"),
        ("EI", 1, 16, "Average"),
        ("EI", 2, 4, "Low"),
        ("EI", 2, 5, "Average"),
        ("EI", 2, 16, "High"),
        ("EI", 3, 4, "Average"),
        ("EI", 3, 5, "High"),
        ("EO", 1, 19, "Low"),
        ("EO", 1, 20, "Average"),
        ("EO", 2, 5, "Low"),
        ("EO", 3, 6, "Average"),
        ("EO", 3, 20, "High"),
        ("EO", 4, 5, "Average"),
        ("EO", 4, 6, "High"),
        ("EQ", 4, 6, "High"),
        ("EQ", 3, 6, "Average"),
        ("EQ", 1, 8, "Low"),
    ],
)
def test_complexity_follows_the_ifpug_bands(kind, size, det, level):
    assert fpa.complexity(kind, det, size) == level


IFPUG_WEIGHTS = {
    "ILF": (7, 10, 15),
    "EIF": (5, 7, 10),
    "EI": (3, 4, 6),
    "EO": (4, 5, 7),
    "EQ": (3, 4, 6),
}


@pytest.mark.parametrize(
    ("kind", "level", "points"),
    [
        (kind, level, points)
        for kind, row in IFPUG_WEIGHTS.items()
        for level, points in zip(("Low", "Average", "High"), row, strict=True)
    ],
)
def test_weights_are_the_ifpug_weights(kind, level, points):
    assert fpa.weight(kind, level) == points


def test_vaf_adds_one_hundredth_of_tdi_to_065():
    assert fpa.vaf(39) == pytest.approx(1.04)
    assert fpa.vaf(0) == pytest.approx(0.65)
    assert fpa.vaf(70) == pytest.approx(1.35)


def _data(items, gsc=GSC_ALL_THREE):
    return {"items": items, "gsc": gsc}


def _item(item_id, kind, det, **size):
    return {"id": item_id, "kind": kind, "name": item_id, "from": ["x"], "det": det, **size}


def test_count_sums_weights_and_applies_vaf():
    items = [_item("ILF-1", "ILF", 13, ret=1), _item("EO-1", "EO", 21, ftr=9)]
    result = fpa.count(_data(items))
    assert result["ufp"] == 7 + 7
    assert result["tdi"] == 42
    assert result["vaf"] == pytest.approx(1.07)
    assert result["afp"] == pytest.approx(14 * 1.07)


def test_count_does_not_change_its_input():
    items = [_item("EQ-1", "EQ", 8, ftr=1)]
    data = _data(items)
    fpa.count(data)
    assert "level" not in data["items"][0]


@pytest.mark.parametrize(
    "gsc",
    [
        GSC_ALL_THREE[:13],
        [*GSC_ALL_THREE[:13], {"id": "GSC-14", "name": "x", "rating": 6, "reason": "r"}],
        [*GSC_ALL_THREE[:13], {"id": "GSC-14", "name": "x", "rating": 2.5, "reason": "r"}],
        [*GSC_ALL_THREE[:13], {"id": "GSC-14", "name": "x", "rating": 3, "reason": ""}],
    ],
    ids=["13-ratings", "rating-6", "rating-not-integer", "no-reason"],
)
def test_count_refuses_bad_gsc(gsc):
    with pytest.raises(CalcError):
        fpa.count(_data([_item("EQ-1", "EQ", 8, ftr=1)], gsc))


@pytest.mark.parametrize(
    "items",
    [
        [_item("EX-1", "EX", 3, ftr=1)],
        [_item("EQ-1", "EQ", 0, ftr=1)],
        [_item("ILF-1", "ILF", 5, ret=0)],
        [_item("EQ-1", "EQ", 3, ftr=1), _item("EQ-1", "EQ", 3, ftr=1)],
        [_item("EQ-1", "EQ", 3)],
        [{**_item("EQ-1", "EQ", 3, ftr=1), "from": []}],
        [],
        [{**_item("EQ-1", "EQ", 3, ftr=1), "name": 5}],
        [_item("EQ-1", ["EQ"], 3, ftr=1)],
    ],
    ids=["unknown-kind", "det-0", "ret-0", "duplicate-id", "no-ftr", "no-source"]
    + ["no-items", "name-number", "kind-list"],
)
def test_count_refuses_bad_items(items):
    with pytest.raises(CalcError):
        fpa.count(_data(items))


def test_render_shows_every_step():
    result = fpa.count(_data([_item("ILF-1", "ILF", 13, ret=1)]))
    text = fpa.render(result)
    assert "| ILF-1 | ILF | ILF-1 | `x` |" in text
    assert "TDI = 3 + 3 + 3" in text
    assert "VAF = 0.65 + 0.01 × 42 = 1.07" in text
    assert "AFP = UFP × VAF = 7 × 1.07 = 7.49" in text


def test_render_sums_ufp_from_the_type_totals():
    items = [_item("ILF-1", "ILF", 13, ret=1), _item("EO-1", "EO", 21, ftr=9)]
    text = fpa.render(fpa.count(_data(items)))
    assert "| EO | 0 | 0 | 1 | 0 × 4 + 0 × 5 + 1 × 7 = 7 |" in text
    assert "UFP = 7 + 0 + 0 + 7 + 0 = 14" in text


def test_render_shows_each_source_as_code_on_its_own_line():
    item = {**_item("ILF-1", "ILF", 13, ret=1), "from": ["a.py:1", "b.md#c"]}
    text = fpa.render(fpa.count(_data([item])))
    assert "| ILF-1 | ILF | ILF-1 | `a.py:1`<br>`b.md#c` |" in text
