"""COCOMO 81: basic and intermediate effort, schedule, staff and the cost drivers."""

import pytest

from docs.report.calc import cocomo
from docs.report.calc.files import CalcError, load_json
from docs.report.calc.tests.conftest import INPUTS

DATA = load_json(INPUTS / "cocomo.json")
ALL_NOMINAL = [{"id": d, "rating": "Nominal"} for d in DATA["multipliers"] if d != "DATA"] + [
    {"id": "DATA", "rating": "Nominal"}
]


def test_textbook_organic_32_kloc():
    result = cocomo.basic(32, DATA["basic"]["organic"])
    assert round(result["effort"], 2) == 91.33
    assert result["tdev"] == pytest.approx(2.5 * 91.33**0.38, rel=1e-4)
    assert result["staff"] == pytest.approx(result["effort"] / result["tdev"])


def test_basic_uses_the_mode_coefficients():
    result = cocomo.basic(10, DATA["basic"]["semi-detached"])
    assert result["effort"] == pytest.approx(3.0 * 10**1.12)
    assert result["tdev"] == pytest.approx(2.5 * (3.0 * 10**1.12) ** 0.35)


def test_coefficient_tables_are_boehms():
    assert DATA["basic"] == {
        "organic": {"a": 2.4, "b": 1.05, "c": 2.5, "d": 0.38},
        "semi-detached": {"a": 3.0, "b": 1.12, "c": 2.5, "d": 0.35},
        "embedded": {"a": 3.6, "b": 1.20, "c": 2.5, "d": 0.32},
    }
    assert DATA["intermediate"] == {
        "organic": {"a": 3.2, "b": 1.05},
        "semi-detached": {"a": 3.0, "b": 1.12},
        "embedded": {"a": 2.8, "b": 1.20},
    }


def test_intermediate_multiplies_nominal_effort_by_eaf():
    result = cocomo.intermediate(
        10, DATA["intermediate"]["semi-detached"], 1.2, DATA["basic"]["semi-detached"]
    )
    nominal = 3.0 * 10**1.12
    assert result["nominal"] == pytest.approx(nominal)
    assert result["effort"] == pytest.approx(nominal * 1.2)
    assert result["tdev"] == pytest.approx(2.5 * (nominal * 1.2) ** 0.35)
    assert result["staff"] == pytest.approx(result["effort"] / result["tdev"])


def test_eaf_is_one_when_every_driver_is_nominal():
    factor, rows = cocomo.eaf(ALL_NOMINAL, DATA["multipliers"])
    assert factor == pytest.approx(1.0)
    assert len(rows) == 15


def test_eaf_is_the_product_of_the_multipliers():
    drivers = [
        {"id": d["id"], "rating": {"RELY": "High", "SCED": "Very Low"}.get(d["id"], "Nominal")}
        for d in ALL_NOMINAL
    ]
    factor, _ = cocomo.eaf(drivers, DATA["multipliers"])
    assert factor == pytest.approx(1.15 * 1.23)


@pytest.mark.parametrize(
    "drivers",
    [
        [*ALL_NOMINAL[:-1], {"id": "DATA", "rating": "Very Low"}],
        [*ALL_NOMINAL[:-1], {"id": "XXXX", "rating": "Nominal"}],
        ALL_NOMINAL[:-1],
        [*ALL_NOMINAL, {"id": "DATA", "rating": "High"}],
    ],
    ids=["undefined-rating", "unknown-driver", "14-drivers", "duplicate-driver"],
)
def test_eaf_refuses_bad_ratings(drivers):
    with pytest.raises(CalcError):
        cocomo.eaf(drivers, DATA["multipliers"])


def test_kloc_from_function_points():
    assert cocomo.kloc_from_fp(146.64, 24) == pytest.approx(3.51936)


def test_estimate_gives_both_size_bases():
    result = cocomo.estimate(DATA, afp=100.0, measured_sloc=5000)
    assert result["kloc"] == {"fpa": pytest.approx(2.4), "measured": pytest.approx(5.0)}
    semi = DATA["basic"]["semi-detached"]
    assert result["basic"]["fpa"]["effort"] == pytest.approx(semi["a"] * 2.4 ** semi["b"])
    adjusted = result["intermediate"]["measured"]["effort"]
    assert adjusted == pytest.approx(3.0 * 5.0**1.12 * result["eaf"])


def test_estimate_refuses_an_unknown_mode():
    data = {**DATA, "mode": {"value": "organicish", "reason": "r"}}
    with pytest.raises(CalcError):
        cocomo.estimate(data, afp=100.0, measured_sloc=5000)


def test_render_shows_formulas_with_numbers():
    text = cocomo.render(cocomo.estimate(DATA, afp=100.0, measured_sloc=5000), 100.0)
    assert "E = a × KLOC^b" in text
    assert "EAF =" in text
    assert "| SCED |" in text


BOEHM_1981 = {
    "RELY": [0.75, 0.88, 1.00, 1.15, 1.40, None],
    "DATA": [None, 0.94, 1.00, 1.08, 1.16, None],
    "CPLX": [0.70, 0.85, 1.00, 1.15, 1.30, 1.65],
    "TIME": [None, None, 1.00, 1.11, 1.30, 1.66],
    "STOR": [None, None, 1.00, 1.06, 1.21, 1.56],
    "VIRT": [None, 0.87, 1.00, 1.15, 1.30, None],
    "TURN": [None, 0.87, 1.00, 1.07, 1.15, None],
    "ACAP": [1.46, 1.19, 1.00, 0.86, 0.71, None],
    "AEXP": [1.29, 1.13, 1.00, 0.91, 0.82, None],
    "PCAP": [1.42, 1.17, 1.00, 0.86, 0.70, None],
    "VEXP": [1.21, 1.10, 1.00, 0.90, None, None],
    "LEXP": [1.14, 1.07, 1.00, 0.95, None, None],
    "MODP": [1.24, 1.10, 1.00, 0.91, 0.82, None],
    "TOOL": [1.24, 1.10, 1.00, 0.91, 0.83, None],
    "SCED": [1.23, 1.08, 1.00, 1.04, 1.10, None],
}
RATINGS = ("Very Low", "Low", "Nominal", "High", "Very High", "Extra High")


@pytest.mark.parametrize("driver", list(BOEHM_1981))
def test_every_multiplier_is_boehms(driver):
    expected = {r: m for r, m in zip(RATINGS, BOEHM_1981[driver], strict=True) if m is not None}
    assert DATA["multipliers"][driver] == expected


@pytest.mark.parametrize(
    "change",
    [
        {"mode": {"value": "semi-detached"}},
        {"basic": {**DATA["basic"], "semi-detached": {"a": 0, "b": 1.12, "c": 2.5, "d": 0.35}}},
        {"loc_per_fp": {"value": 0}},
        {"multipliers": {**DATA["multipliers"], "RELY": {"Nominal": -1.0}}},
        {"drivers": [{**d, "name": None} for d in DATA["drivers"]]},
        {"basic": {**DATA["basic"], "semi-detached": {"a": 3.0, "b": 1e9, "c": 2.5, "d": 0.35}}},
        {"loc_per_fp": {"value": 1e300}},
        {"loc_per_fp": {"value": 1e-300}},
        {
            "loc_per_fp": {"value": 1e-300},
            "basic": {**DATA["basic"], "semi-detached": {"a": 3.0, "b": 1.12, "c": 2.5, "d": 0}},
        },
    ],
    ids=["no-mode-reason", "coefficient-0", "loc-per-fp-0", "negative-multiplier", "driver-name"]
    + ["exponent-too-large", "size-too-large", "size-too-small", "zero-effort-without-division"],
)
def test_estimate_refuses_a_bad_cocomo_file_in_one_line(change):
    with pytest.raises(CalcError, match="cocomo.json"):
        cocomo.estimate({**DATA, **change}, afp=100.0, measured_sloc=5000)
