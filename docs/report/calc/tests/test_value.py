"""Cost-benefit: cash flows, discounting, NPV, ROI, payback and sensitivity."""

import copy

import pytest

from docs.report.calc import value
from docs.report.calc.files import CalcError, load_json
from docs.report.calc.tests.conftest import INPUTS

DATA = load_json(INPUTS / "value.json")


def test_year_zero_is_not_discounted():
    assert value.discount_factor(0.10, 0) == 1.0
    assert value.discount_factor(0.10, 1) == pytest.approx(1 / 1.1)
    assert value.discount_factor(0.10, 2) == pytest.approx(1 / 1.21)


def test_a_factor_too_small_for_a_float_is_zero():
    assert value.discount_factor(1e300, 5) == 0.0


def test_npv_discounts_year_one_once():
    assert value.npv([-100, 60, 60], 0.10) == pytest.approx(-100 + 60 / 1.1 + 60 / 1.21)


def test_roi_is_net_gain_over_cost():
    assert value.roi(150, 100) == pytest.approx(0.5)


def test_payback_interpolates_within_the_year():
    assert value.payback([-100, 30, 50, 40]) == pytest.approx(2.5)


def test_payback_on_a_year_boundary():
    assert value.payback([-100, 50, 50]) == pytest.approx(2.0)


def test_payback_not_reached_is_none():
    assert value.payback([-100, 10, 10]) is None


def test_cash_flows_follow_the_inputs():
    flows = value.cash_flows(DATA, development_cost=100_000.0)
    year0, year1, year2 = flows["rows"][:3]
    assert year0["costs"] == pytest.approx(100_000 + 1_500)
    assert year0["benefits"] == 0
    electricity = 120 * 8760 / 1000 * 0.1427
    llm = 24000 * 2 * (3000 * 0.75 + 400 * 4.5) / 1_000_000
    assert year1["costs"] == pytest.approx(15_000 + electricity + llm)
    analysts = 5 * 4 * 48 * 40.23
    fraud = 2 * (150_000 - 70_000) * 0.5
    assert year2["benefits"] == pytest.approx(analysts + fraud)
    assert year1["benefits"] == pytest.approx(0.5 * (analysts + fraud))
    assert year1["pv"] == pytest.approx((year1["benefits"] - year1["costs"]) / 1.0934)
    assert len(flows["rows"]) == 6


def test_analyse_does_not_change_its_input():
    data = copy.deepcopy(DATA)
    value.analyse(data, {"fpa": 10.0, "measured": 20.0})
    assert data == DATA


def test_analyse_headline_matches_its_rows():
    result = value.analyse(DATA, {"fpa": 10.0, "measured": 20.0})
    rows = result["base"]["rows"]
    assert result["base"]["npv"] == pytest.approx(sum(r["pv"] for r in rows))
    benefits = sum(r["benefits"] for r in rows)
    costs = sum(r["costs"] for r in rows)
    assert result["base"]["roi"] == pytest.approx((benefits - costs) / costs)
    assert result["development_cost"] == pytest.approx(10.0 * 135_980 / 12)


def test_sensitivity_lowers_npv_when_benefits_fall():
    result = value.analyse(DATA, {"fpa": 10.0, "measured": 20.0})
    cells = {(c["basis"], c["rate"], c["factor"]): c["npv"] for c in result["sensitivity"]}
    assert cells[("fpa", 0.0934, 0.7)] < cells[("fpa", 0.0934, 1.0)]
    assert cells[("fpa", 0.15, 1.0)] < cells[("fpa", 0.05, 1.0)]
    assert cells[("fpa", 0.0934, 1.0)] == pytest.approx(result["base"]["npv"])


def test_break_even_cases_give_npv_zero():
    result = value.analyse(DATA, {"fpa": 10.0, "measured": 20.0})
    cases = result["break_even_cases"]
    changed = copy.deepcopy(DATA)
    changed["benefits"]["fraud_cases_per_year"]["value"] = cases
    again = value.analyse(changed, {"fpa": 10.0, "measured": 20.0})
    assert again["base"]["npv"] == pytest.approx(0.0, abs=1e-6)


def test_analyse_refuses_an_unknown_effort_basis():
    data = copy.deepcopy(DATA)
    data["development"]["effort_basis"]["value"] = "guess"
    with pytest.raises(CalcError):
        value.analyse(data, {"fpa": 10.0, "measured": 20.0})


def test_analyse_refuses_a_realisation_list_of_the_wrong_length():
    data = copy.deepcopy(DATA)
    data["realisation"]["value"] = [1, 1]
    with pytest.raises(CalcError):
        value.analyse(data, {"fpa": 10.0, "measured": 20.0})


def test_render_shows_formulas_and_the_payback_reading():
    text = value.render(value.analyse(DATA, {"fpa": 10.0, "measured": 20.0}))
    assert "NPV = Σ" in text
    assert "each term is rounded to the dollar; the total adds the unrounded terms" in text
    assert "ROI = (total benefits − total costs) / total costs" in text
    assert "Payback" in text
    assert "USD" in text


def test_no_break_even_when_cases_do_not_change_npv():
    data = copy.deepcopy(DATA)
    data["benefits"]["attribution"]["value"] = 0
    result = value.analyse(data, {"fpa": 10.0, "measured": 20.0})
    assert result["break_even_cases"] is None
    assert "no break-even" in value.render(result)


def test_stress_cases_use_the_lowest_benefit_and_the_other_basis():
    result = value.analyse(DATA, {"fpa": 10.0, "measured": 20.0})
    cost = value.development_cost(DATA, 20.0)
    assert result["other_basis"] == {
        "basis": "measured",
        "npv": value.cash_flows(DATA, cost)["npv"],
    }
    low = value.cash_flows(DATA, result["development_cost"], factor=0.7)["npv"]
    assert result["benefit_stress"] == {"factor": 0.7, "npv": pytest.approx(low)}


def test_roi_on_present_values_discounts_each_year():
    flows = value.cash_flows(DATA, development_cost=100_000.0)
    df = [1 / 1.0934**t for t in range(len(flows["rows"]))]
    pv_benefits = sum(r["benefits"] * d for r, d in zip(flows["rows"], df, strict=True))
    pv_costs = sum(r["costs"] * d for r, d in zip(flows["rows"], df, strict=True))
    assert flows["roi_pv"] == pytest.approx((pv_benefits - pv_costs) / pv_costs)


def test_npv_is_the_sum_of_the_discounted_net_flows():
    flows = value.cash_flows(DATA, development_cost=100_000.0)
    nets = [r["benefits"] - r["costs"] for r in flows["rows"]]
    assert flows["npv"] == pytest.approx(sum(n / 1.0934**t for t, n in enumerate(nets)))


def _rows(nets):
    rows, total = [], 0.0
    for flow in nets:
        total += flow
        rows.append({"net": flow, "cumulative": total})
    return rows


def test_payback_steps_on_a_year_boundary():
    nets = [-100.0, 50.0, 50.0]
    line = value.payback_steps(_rows(nets), value.payback(nets))
    assert line == (
        "Payback = 1 + |cumulative net at year 1| / net cash flow of year 2 = "
        "1 + 50 / 50 = 2.00 years."
    )


def test_payback_steps_within_a_year_and_after_a_dip():
    nets = [-100.0, 150.0, -100.0, 30.0]
    line = value.payback_steps(_rows(nets), value.payback(nets))
    assert line.startswith("Payback = 0 + |cumulative net at year 0| / net cash flow of year 1")
    assert line.endswith("= 0 + 100 / 150 = 0.67 years.")


def test_payback_steps_when_year_zero_is_not_negative():
    nets = [0.0, 10.0]
    line = value.payback_steps(_rows(nets), value.payback(nets))
    assert line == "Payback = 0.00 years: the net cash flow of year 0 is not negative."


def test_years_is_an_assumption_with_a_source():
    assert DATA["years"]["value"] == 5 and DATA["years"]["source"].startswith("team estimate")
    text = value.render(value.analyse(DATA, {"fpa": 10.0, "measured": 20.0}))
    assert "| years | 5 | years |" in text


@pytest.mark.parametrize("years", [5, {"value": 0}, {"value": 2.5}, {"value": True}])
def test_a_bad_horizon_is_refused(years):
    with pytest.raises(CalcError, match="years"):
        value.analyse({**DATA, "years": years}, {"fpa": 10.0, "measured": 20.0})


def test_a_negative_sensitivity_rate_is_refused():
    data = copy.deepcopy(DATA)
    data["sensitivity"]["discount_rates"]["value"] = [0.05, -1]
    with pytest.raises(CalcError, match="discount_rates"):
        value.analyse(data, {"fpa": 10.0, "measured": 20.0})


def test_zero_total_costs_are_refused():
    data = copy.deepcopy(DATA)
    data["development"]["annual_salary"]["value"] = 0
    for key in ("hardware", "power"):
        data[key]["value"] = 0
    data["llm"]["questions_per_year"]["value"] = 0
    with pytest.raises(CalcError, match="costs"):
        value.analyse(data, {"fpa": 10.0, "measured": 20.0})


def test_render_reads_the_stress_case_and_shows_the_cost_operands():
    data = copy.deepcopy(DATA)
    data["sensitivity"]["benefit_factors"]["value"] = [1.0, 0.8]
    text = value.render(value.analyse(data, {"fpa": 10.0, "measured": 20.0}))
    assert "Benefit 80 % is the stress case with benefits 20 % lower." in text
    assert "Development cost = 10.00000 PM × 11,331.67 = 113,317 USD" in text
