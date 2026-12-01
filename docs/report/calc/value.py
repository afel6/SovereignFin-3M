"""Five-year cost-benefit: cash flows, discount factors, NPV, ROI, payback and sensitivity."""

from docs.report.calc.files import (
    ANY,
    NUMBER,
    TEXT,
    CalcError,
    check,
    md_table,
    need,
    num,
    number,
    whole,
)

MONTHS_PER_YEAR = 12
WATTS_PER_KILOWATT = 1000
TOKENS_PER_PRICE_UNIT = 1_000_000
BASES = ("fpa", "measured")
SLOPE_FLOOR = 1e-9
# The fields not read through number(), which checks each number where it is read.
SCHEMA = {
    "currency": TEXT,
    "reference_organisation": TEXT,
    "years": {"value": ANY},
    "development": {"effort_basis": {"value": TEXT, "reason": TEXT}},
    "llm": {"free_tier": {"value": NUMBER}, "base_case_reason": TEXT},
    "realisation": {"value": [NUMBER]},
    "intangible": [TEXT],
    "sensitivity": {"discount_rates": {"value": [NUMBER]}, "benefit_factors": {"value": [NUMBER]}},
}


def discount_factor(rate: float, year: int) -> float:
    """1 / (1 + r)^t; year 0 is not discounted, and a factor too small for a float is 0."""
    try:
        return 1 / (1 + rate) ** year
    except OverflowError:
        return 0.0


def npv(flows: list[float], rate: float) -> float:
    """Σ flow_t / (1 + r)^t for t = 0 .. n."""
    return sum(flow * discount_factor(rate, year) for year, flow in enumerate(flows))


def roi(benefits: float, costs: float) -> float:
    """(total benefits - total costs) / total costs."""
    return (benefits - costs) / costs


def payback(net: list[float]) -> float | None:
    """Years until the cumulative net cash flow reaches 0, interpolated within the year."""
    if net[0] >= 0:
        return 0.0
    cumulative = net[0]
    for year, flow in enumerate(net[1:], start=1):
        before, cumulative = cumulative, cumulative + flow
        if cumulative >= 0:
            return year - 1 + -before / flow
    return None


def parts(data: dict, cases: float | None = None) -> dict:
    """The yearly operating costs and full-use benefits, each from its inputs."""
    llm = need(data, "llm", "value.json")
    ben = need(data, "benefits", "value.json")
    kwh = (
        number(data, "power", "value")
        * number(data, "hours_per_year", "value")
        / WATTS_PER_KILOWATT
    )
    tokens = number(llm, "input_tokens", "llm") * number(llm, "input_price", "llm")
    tokens += number(llm, "output_tokens", "llm") * number(llm, "output_price", "llm")
    calls = number(llm, "questions_per_year", "llm") * number(llm, "calls_per_question", "llm")
    hours = number(ben, "analysts", "benefits") * number(ben, "hours_saved_per_week", "benefits")
    hours *= number(ben, "weeks_per_year", "benefits")
    loss_cut = number(ben, "median_loss_without_monitoring", "benefits")
    loss_cut -= number(ben, "median_loss_with_monitoring", "benefits")
    case_count = number(ben, "fraud_cases_per_year", "benefits") if cases is None else cases
    return {
        "kwh": kwh,
        "electricity": kwh * number(data, "electricity_price", "value"),
        "llm": calls * tokens / TOKENS_PER_PRICE_UNIT,
        "hours": hours,
        "analyst": hours * number(ben, "hourly_rate", "benefits"),
        "fraud": case_count * loss_cut * number(ben, "attribution", "benefits"),
    }


def _realisation(data: dict, years: int) -> list[float]:
    shares = need(need(data, "realisation", "value.json"), "value", "realisation")
    if len(shares) != years:
        raise CalcError(f"value.json realisation: give one share for each of the {years} years")
    return shares


def _row(year: int, costs: dict, benefits: dict, rate: float) -> dict:
    total_cost, total_benefit = sum(costs.values()), sum(benefits.values())
    df = discount_factor(rate, year)
    net = total_benefit - total_cost
    totals = {"costs": total_cost, "benefits": total_benefit, "net": net, "df": df, "pv": net * df}
    return {"year": year, **costs, **benefits, **totals}


def cash_flows(
    data: dict,
    development_cost: float,
    rate: float | None = None,
    factor: float = 1.0,
    cases: float | None = None,
) -> dict:
    """Year 0 to n rows, then NPV, ROI (plain and on present values) and payback."""
    horizon = need(need(data, "years", "value.json"), "value", "value.json years")
    years = whole(horizon, "value.json years", 1)
    rate = number(data, "discount_rate", "value") if rate is None else rate
    shares, p = _realisation(data, years), parts(data, cases)
    maintenance = development_cost * number(data, "maintenance_share", "value")
    first = {"development": development_cost, "hardware": number(data, "hardware", "value")}
    zero = {"maintenance": 0.0, "electricity": 0.0, "llm": 0.0}
    rows = [_row(0, first | zero, {"analyst": 0.0, "fraud": 0.0}, rate)]
    yearly = {"development": 0.0, "hardware": 0.0, "maintenance": maintenance}
    yearly |= {"electricity": p["electricity"], "llm": p["llm"]}
    for year, share in enumerate(shares, start=1):
        gain = {k: p[k] * share * factor for k in ("analyst", "fraud")}
        rows.append(_row(year, yearly, gain, rate))
    rows = _with_cumulative(rows)
    benefits, costs = sum(r["benefits"] for r in rows), sum(r["costs"] for r in rows)
    if costs == 0:
        raise CalcError("value.json: the total costs are 0, so ROI is undefined")
    pv_benefits = sum(r["benefits"] * r["df"] for r in rows)
    pv_costs = sum(r["costs"] * r["df"] for r in rows)
    return {
        "rows": rows,
        "parts": p,
        "rate": rate,
        "npv": npv([r["net"] for r in rows], rate),
        "roi": roi(benefits, costs),
        "roi_pv": roi(pv_benefits, pv_costs),
        "payback": payback([r["net"] for r in rows]),
        "totals": {
            "benefits": benefits,
            "costs": costs,
            "pv_benefits": pv_benefits,
            "pv_costs": pv_costs,
        },
    }


def _with_cumulative(rows: list[dict]) -> list[dict]:
    out, running = [], 0.0
    for row in rows:
        running += row["net"]
        out.append({**row, "cumulative": running})
    return out


def development_cost(data: dict, effort: float) -> float:
    """Effort in person-months × (annual salary / 12)."""
    salary = number(need(data, "development", "value.json"), "annual_salary", "development")
    return effort * salary / MONTHS_PER_YEAR


def _basis(data: dict, efforts: dict) -> str:
    basis = need(
        need(need(data, "development", "value.json"), "effort_basis", "development"),
        "value",
        "effort_basis",
    )
    if basis not in efforts:
        raise CalcError(f"value.json effort_basis: '{basis}' must be one of {', '.join(BASES)}")
    return basis


def _grid(data: dict, key: str) -> list[float]:
    sens = need(data, "sensitivity", "value.json")
    values = need(need(sens, key, "sensitivity"), "value", key)
    if not values or any(v < 0 for v in values):
        raise CalcError(f"value.json sensitivity.{key}: give one or more numbers of at least 0")
    return values


def _sensitivity(data: dict, efforts: dict) -> list[dict]:
    rates, factors = _grid(data, "discount_rates"), _grid(data, "benefit_factors")
    cells = []
    for basis in BASES:
        cost = development_cost(data, efforts[basis])
        for rate in rates:
            for factor in factors:
                flows = cash_flows(data, cost, rate, factor)
                cells.append(
                    {
                        "basis": basis,
                        "rate": rate,
                        "factor": factor,
                        "npv": flows["npv"],
                        "roi": flows["roi"],
                        "payback": flows["payback"],
                    }
                )
    return cells


def analyse(data: dict, efforts: dict) -> dict:
    """Base case on the chosen effort basis, the sensitivity grid and the break-even case count."""
    check(data, SCHEMA, "value.json")
    basis = _basis(data, efforts)
    cost = development_cost(data, efforts[basis])
    base = cash_flows(data, cost)
    npv_zero = cash_flows(data, cost, cases=0.0)["npv"]
    slope = cash_flows(data, cost, cases=1.0)["npv"] - npv_zero
    low = min(_grid(data, "benefit_factors"))
    other = next(b for b in BASES if b != basis)
    other_npv = cash_flows(data, development_cost(data, efforts[other]))["npv"]
    return {
        "data": data,
        "basis": basis,
        "effort": efforts[basis],
        "efforts": efforts,
        "development_cost": cost,
        "base": base,
        "sensitivity": _sensitivity(data, efforts),
        "break_even_cases": None if abs(slope) < SLOPE_FLOOR else -npv_zero / slope,
        "benefit_stress": {"factor": low, "npv": cash_flows(data, cost, factor=low)["npv"]},
        "other_basis": {"basis": other, "npv": other_npv},
    }


def _usd(amount: float) -> str:
    return num(amount, 0)


def _assumption_rows(data: dict) -> list[list[object]]:
    groups = [data, data["development"], data["llm"], data["benefits"], data["sensitivity"]]
    rows = []
    for group in groups:
        for key, entry in group.items():
            if isinstance(entry, dict) and "value" in entry and "source" in entry:
                rows.append([key, entry["value"], entry.get("unit", ""), entry["source"]])
    return rows


def _payback_text(years: float | None, horizon: int) -> str:
    return f"not reached in {horizon} years" if years is None else f"{num(years)} years"


def _flow_rows(rows: list[dict]) -> list[list[object]]:
    keys = ["development", "hardware", "maintenance", "electricity", "llm", "costs"]
    keys += ["analyst", "fraud", "benefits", "net"]
    return [
        [
            r["year"],
            *(_usd(r[k]) for k in keys),
            num(r["df"], 4),
            _usd(r["pv"]),
            _usd(r["cumulative"]),
        ]
        for r in rows
    ]


def _cost_lines(result: dict) -> list[str]:
    data, p = result["data"], result["base"]["parts"]
    salary = data["development"]["annual_salary"]["value"]
    llm = data["llm"]
    maintenance = result["base"]["rows"][1]["maintenance"]
    return [
        f"Effort basis: {result['basis']} ({data['development']['effort_basis']['reason']}).",
        f"Monthly rate = {_usd(salary)} / 12 = {num(salary / MONTHS_PER_YEAR)} USD.",
        f"Development cost = {num(result['effort'], 5)} PM × {num(salary / MONTHS_PER_YEAR)} = "
        f"{_usd(result['development_cost'])} USD (year 0), plus hardware "
        f"{_usd(data['hardware']['value'])} USD.",
        f"Maintenance = {data['maintenance_share']['value']} × "
        f"{_usd(result['development_cost'])} = "
        f"{_usd(maintenance)} USD a year.",
        f"Electricity = {data['power']['value']} W × {data['hours_per_year']['value']} h / 1000 × "
        f"{data['electricity_price']['value']} = {num(p['kwh'], 1)} kWh × "
        f"{data['electricity_price']['value']} = {num(p['electricity'])} USD a year.",
        f"LLM API = {llm['questions_per_year']['value']} questions × "
        f"{llm['calls_per_question']['value']}"
        f" calls × ({llm['input_tokens']['value']} × {llm['input_price']['value']} + "
        f"{llm['output_tokens']['value']} × {llm['output_price']['value']}) / 1,000,000 = "
        f"{num(p['llm'])} USD a year at the paid fallback price (free tier: "
        f"{llm['free_tier']['value']} USD). {llm['base_case_reason']}.",
    ]


def _benefit_lines(result: dict) -> list[str]:
    ben, p = result["data"]["benefits"], result["base"]["parts"]
    shares = result["data"]["realisation"]["value"]
    return [
        f"Analyst time = {ben['analysts']['value']} analysts × "
        f"{ben['hours_saved_per_week']['value']}"
        f" h/week × {ben['weeks_per_year']['value']} weeks × {ben['hourly_rate']['value']} USD/h = "
        f"{num(p['hours'], 0)} h × {ben['hourly_rate']['value']} = "
        f"{_usd(p['analyst'])} USD a year.",
        f"Fraud loss avoided = {ben['fraud_cases_per_year']['value']} cases × "
        f"({_usd(ben['median_loss_without_monitoring']['value'])} − "
        f"{_usd(ben['median_loss_with_monitoring']['value'])}) × {ben['attribution']['value']} = "
        f"{_usd(p['fraud'])} USD a year.",
        f"Share of the full benefit in years 1 to {len(shares)}: "
        f"{', '.join(str(s) for s in shares)}.",
    ]


def _result_lines(result: dict) -> list[str]:
    base, rows = result["base"], result["base"]["rows"]
    terms = " + ".join(_usd(r["pv"]) for r in rows)
    totals = base["totals"]
    lines = [
        f"NPV = Σ net_t / (1 + r)^t, t = 0 to {len(rows) - 1}, r = {base['rate']} "
        f"= {terms} = {_usd(base['npv'])} USD (each term is rounded to the dollar; the total "
        "adds the unrounded terms).",
        f"ROI = (total benefits − total costs) / total costs = ({_usd(totals['benefits'])} − "
        f"{_usd(totals['costs'])}) / {_usd(totals['costs'])} = {num(100 * base['roi'], 1)} %.",
        f"ROI on present values = ({_usd(totals['pv_benefits'])} − {_usd(totals['pv_costs'])}) / "
        f"{_usd(totals['pv_costs'])} = {num(100 * base['roi_pv'], 1)} %.",
    ]
    lines.append(payback_steps(rows, base["payback"]))
    cases = result["break_even_cases"]
    lines.append(
        "Break-even: there is no break-even case count, because fraud cases do not change the NPV."
        if cases is None
        else f"Break-even: other inputs unchanged, NPV = 0 at {num(cases)} fraud cases a year."
    )
    return lines


def payback_steps(rows: list[dict], years: float | None) -> str:
    """The payback line with its step; each row holds "net" and "cumulative" for its year."""
    if years is None:
        return (
            "Payback: the cumulative net cash flow stays below 0, so payback is "
            f"{_payback_text(None, len(rows) - 1)}."
        )
    if years == 0:
        return f"Payback = {num(0)} years: the net cash flow of year 0 is not negative."
    k = next(t for t, r in enumerate(rows) if r["cumulative"] >= 0) - 1
    return (
        f"Payback = {k} + |cumulative net at year {k}| / net cash flow of year {k + 1} = "
        f"{k} + {_usd(-rows[k]['cumulative'])} / {_usd(rows[k + 1]['net'])} = "
        f"{num(years)} years."
    )


def _sensitivity_rows(result: dict) -> list[list[object]]:
    return [
        [
            c["basis"],
            f"{num(100 * c['rate'], 2)} %",
            f"{num(100 * c['factor'], 0)} %",
            _usd(c["npv"]),
            f"{num(100 * c['roi'], 1)} %",
            _payback_text(c["payback"], len(result["base"]["rows"]) - 1),
        ]
        for c in result["sensitivity"]
    ]


def render(result: dict) -> str:
    """Markdown with every assumption, cost, benefit, the cash-flow table and the results."""
    data, horizon = result["data"], len(result["base"]["rows"]) - 1
    low = result["benefit_stress"]["factor"]
    flow_headers = ["Year", "Development", "Hardware", "Maintenance", "Electricity", "LLM API"]
    flow_headers += ["Total costs", "Analyst time", "Fraud loss avoided", "Total benefits", "Net"]
    flow_headers += ["DF = 1/(1+r)^t", "PV", "Cumulative net"]
    sections = [
        f"# Cost-benefit analysis over {horizon} years ({data['currency']})",
        f"All amounts are in {data['currency']}. "
        f"Reference organisation: {data['reference_organisation']}.",
        "## Assumptions",
        md_table(["Assumption", "Value", "Unit", "Source"], _assumption_rows(data)),
        "## Development and operating costs",
        *_cost_lines(result),
        "## Tangible benefits",
        *_benefit_lines(result),
        "## Intangible benefits",
        "\n".join(f"- {item}" for item in data["intangible"]),
        "## Cash-flow table",
        md_table(flow_headers, _flow_rows(result["base"]["rows"])),
        "## NPV, ROI and payback",
        *_result_lines(result),
        "## Sensitivity",
        "Basis fpa = development cost from KLOC (a); measured = from KLOC (b). "
        f"Benefit {num(100 * low, 0)} % is the stress case with benefits "
        f"{num(100 * (1 - low), 0)} % lower.",
        md_table(
            ["Cost basis", "Discount rate", "Benefit", "NPV", "ROI", "Payback"],
            _sensitivity_rows(result),
        ),
    ]
    return "\n\n".join(sections) + "\n"
