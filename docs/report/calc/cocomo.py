"""COCOMO 81: basic and intermediate effort, development time and staff for two size bases."""

import math

from docs.report.calc.files import (
    NUMBER,
    POSITIVE,
    TEXT,
    CalcError,
    check,
    md_table,
    need,
    num,
)

DRIVER_COUNT = 15
SLOC_PER_KLOC = 1000
BASES = {"fpa": "a: AFP × SLOC per FP", "measured": "b: measured SLOC"}
# a and c must be above 0, so effort and TDEV are; b and d are exponents.
SCHEMA = {
    "mode": {"value": TEXT, "reason": TEXT},
    "basic": {"*": {"a": POSITIVE, "b": NUMBER, "c": POSITIVE, "d": NUMBER}},
    "intermediate": {"*": {"a": POSITIVE, "b": NUMBER}},
    "multipliers": {"*": {"*": POSITIVE}},
    "loc_per_fp": {"value": POSITIVE},
    "drivers": [{"id": TEXT, "name": TEXT, "rating": TEXT, "reason": TEXT}],
}


def basic(kloc: float, coeffs: dict) -> dict:
    """E = a × KLOC^b person-months, TDEV = c × E^d months, staff = E / TDEV."""
    effort = coeffs["a"] * kloc ** coeffs["b"]
    tdev = coeffs["c"] * effort ** coeffs["d"]
    return {"effort": effort, "tdev": tdev, "staff": effort / tdev}


def intermediate(kloc: float, coeffs: dict, factor: float, schedule: dict) -> dict:
    """E = a × KLOC^b × EAF; TDEV and staff use the basic schedule coefficients c and d."""
    nominal = coeffs["a"] * kloc ** coeffs["b"]
    effort = nominal * factor
    tdev = schedule["c"] * effort ** schedule["d"]
    return {"nominal": nominal, "effort": effort, "tdev": tdev, "staff": effort / tdev}


def kloc_from_fp(afp: float, loc_per_fp: float) -> float:
    """KLOC = AFP × SLOC per function point / 1000."""
    return afp * loc_per_fp / SLOC_PER_KLOC


def eaf(drivers: list[dict], multipliers: dict) -> tuple[float, list[dict]]:
    """Effort adjustment factor: the product of the 15 driver multipliers."""
    ids = [need(d, "id", "cocomo driver") for d in drivers]
    if sorted(ids) != sorted(multipliers) or len(ids) != DRIVER_COUNT:
        raise CalcError(f"cocomo.json: rate each of the {DRIVER_COUNT} cost drivers exactly once")
    rows = []
    for driver in drivers:
        rating = need(driver, "rating", driver["id"])
        table = multipliers[driver["id"]]
        if rating not in table:
            raise CalcError(f"{driver['id']}: rating '{rating}' is not defined for this driver")
        rows.append({**driver, "multiplier": table[rating]})
    return math.prod(row["multiplier"] for row in rows), rows


def estimate(data: dict, afp: float, measured_sloc: int) -> dict:
    """Both size bases through basic and intermediate COCOMO in the chosen mode."""
    check(data, SCHEMA, "cocomo.json")
    mode = need(need(data, "mode", "cocomo.json"), "value", "cocomo.json mode")
    basic_table = need(data, "basic", "cocomo.json")
    inter_table = need(data, "intermediate", "cocomo.json")
    if mode not in basic_table or mode not in inter_table:
        raise CalcError(f"cocomo.json: unknown mode '{mode}'")
    loc_per_fp = need(need(data, "loc_per_fp", "cocomo.json"), "value", "loc_per_fp")
    factor, rows = eaf(need(data, "drivers", "cocomo.json"), need(data, "multipliers", "cocomo"))
    kloc = {"fpa": kloc_from_fp(afp, loc_per_fp), "measured": measured_sloc / SLOC_PER_KLOC}
    sched = basic_table[mode]
    models = _models(kloc, sched, inter_table[mode], factor)
    return {
        "mode": mode,
        "coeffs": {"basic": sched, "intermediate": inter_table[mode]},
        "loc_per_fp": loc_per_fp,
        "kloc": kloc,
        "basic": models["basic"],
        "eaf": factor,
        "drivers": rows,
        "intermediate": models["intermediate"],
    }


def _models(kloc: dict, sched: dict, inter: dict, factor: float) -> dict:
    """Basic and intermediate results per size basis.

    Every result is above 0 in exact arithmetic; one that leaves the float range (too large, or
    so small it rounds to 0) is a CalcError.
    """
    out_of_range = (
        "cocomo.json: these sizes and coefficients give an effort or time too large or too small "
        "to compute"
    )
    try:
        models = {
            "basic": {k: basic(v, sched) for k, v in kloc.items()},
            "intermediate": {k: intermediate(v, inter, factor, sched) for k, v in kloc.items()},
        }
    except (OverflowError, ZeroDivisionError) as err:
        raise CalcError(out_of_range) from err
    values = [x for model in models.values() for r in model.values() for x in r.values()]
    if not all(math.isfinite(x) and x > 0 for x in values):
        raise CalcError(out_of_range)
    return models


def _basic_lines(result: dict, basis: str) -> list[str]:
    c, kloc, r = result["coeffs"]["basic"], result["kloc"][basis], result["basic"][basis]
    return [
        f"### Basic COCOMO, size {BASES[basis]} (KLOC = {num(kloc, 3)})",
        f"E = a × KLOC^b = {c['a']} × {num(kloc, 3)}^{c['b']} = {num(r['effort'])} person-months",
        f"TDEV = c × E^d = {c['c']} × {num(r['effort'])}^{c['d']} = {num(r['tdev'])} months",
        f"Staff = E / TDEV = {num(r['effort'])} / {num(r['tdev'])} = {num(r['staff'])} people",
    ]


def _inter_lines(result: dict, basis: str) -> list[str]:
    c, s = result["coeffs"]["intermediate"], result["coeffs"]["basic"]
    kloc, r = result["kloc"][basis], result["intermediate"][basis]
    return [
        f"### Intermediate COCOMO, size {BASES[basis]}",
        f"Nominal E = a × KLOC^b = {c['a']} × {num(kloc, 3)}^{c['b']} = {num(r['nominal'])} PM",
        f"E = nominal × EAF = {num(r['nominal'])} × {num(result['eaf'], 4)} = "
        f"{num(r['effort'])} person-months",
        f"TDEV = {s['c']} × {num(r['effort'])}^{s['d']} = {num(r['tdev'])} months; "
        f"staff = {num(r['effort'])} / {num(r['tdev'])} = {num(r['staff'])} people",
    ]


def render(result: dict, afp: float, sloc_note: str = "", mode_reason: str = "") -> str:
    """Markdown with the size bases, both models step by step and the 15 drivers."""
    rows = [
        [d["id"], d["name"], d["rating"], num(d["multiplier"]), d["reason"]]
        for d in result["drivers"]
    ]
    product = " × ".join(num(d["multiplier"]) for d in result["drivers"])
    parts = [
        "# COCOMO 81 effort estimate",
        f"Mode: {result['mode']}. {mode_reason}".strip(),
        "Formulas: E = a × KLOC^b (person-months), TDEV = c × E^d (months), staff = E / TDEV.",
        "## Size",
        f"KLOC (a) = AFP × SLOC per FP / 1000 = {num(afp)} × {result['loc_per_fp']} / 1000 = "
        f"{num(result['kloc']['fpa'], 3)}",
        f"KLOC (b) = measured SLOC / 1000 = {num(result['kloc']['measured'], 3)}. "
        f"{sloc_note}".strip(),
        "## Basic COCOMO",
        *_basic_lines(result, "fpa"),
        *_basic_lines(result, "measured"),
        "## Intermediate COCOMO cost drivers",
        md_table(["Driver", "Name", "Rating", "Multiplier", "Reason"], rows),
        f"EAF = {product} = {num(result['eaf'], 4)}",
        *_inter_lines(result, "fpa"),
        *_inter_lines(result, "measured"),
        "## Reading",
        "COCOMO 81 models a conventional team without AI coding tools. The real schedule "
        "(schedule.md) is far shorter because the team worked in parallel with AI coding "
        "agents; the estimate is the effort such a team would need, and it prices the "
        "development cost in value.md.",
    ]
    return "\n\n".join(parts) + "\n"
