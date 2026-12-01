"""Write every number of the SWE307 report from the JSON inputs.

Usage: uv run --no-sync python -m docs.report.calc.build [--inputs DIR] [--out DIR]
Reads docs/report/calc/inputs/*.json and writes Markdown tables, summary.json and three
charts to docs/report/calc/out/. Prints one line; exits 1 on an expected failure.
"""

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from docs.report.calc import charts, cocomo, dtable, fpa, matrix, pert, value
from docs.report.calc.files import (
    ANY,
    NUMBER,
    TEXT,
    CalcError,
    check,
    load_json,
    md_table,
    num,
    shown,
    whole,
    write_error,
    write_text,
)

HERE = Path(__file__).resolve().parent
INPUT_NAMES = (
    "fpa.json",
    "cocomo.json",
    "sloc.json",
    "schedule.json",
    "value.json",
    "matrix.json",
    "decision_tables.json",
)
CHARTS = {"gantt.png": charts.gantt, "pert.png": charts.network, "wbs.png": charts.wbs_tree}
SUMMARY_PLACES = 4
SLOC_SCHEMA = {"value": NUMBER, "files": ANY, "commit": TEXT, "source": TEXT, "not_counted": TEXT}


def _load(inputs: Path) -> dict[str, dict]:
    loaded = {}
    for name in INPUT_NAMES:
        target = inputs / name
        try:
            loaded[name] = load_json(target)
        except FileNotFoundError as err:
            raise CalcError(f"input file not found: {shown(target)}") from err
        except OSError as err:
            raise CalcError(f"cannot read {shown(target)}: {err.strerror}") from err
    return loaded


def compute(data: dict[str, dict]) -> dict:
    """Every calculation, each fed by the results it depends on."""
    counted = fpa.count(data["fpa.json"])
    check(data["sloc.json"], SLOC_SCHEMA, "sloc.json")
    sloc = whole(data["sloc.json"]["value"], "sloc.json value", 1)
    estimate = cocomo.estimate(data["cocomo.json"], counted["afp"], sloc)
    efforts = {basis: estimate["intermediate"][basis]["effort"] for basis in cocomo.BASES}
    weighted = matrix.weighted(data["matrix.json"])
    return {
        "fpa": counted,
        "cocomo": estimate,
        "schedule": pert.analyse(data["schedule.json"]),
        "value": value.analyse(data["value.json"], efforts),
        "matrix": weighted,
        "tables": dtable.analyse(data["decision_tables.json"]),
    }


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, SUMMARY_PLACES)


def summary(results: dict) -> dict:
    """The headline numbers the report, slides and video quote."""
    f, c, s, v = results["fpa"], results["cocomo"], results["schedule"], results["value"]
    return {
        "ufp": f["ufp"],
        "tdi": f["tdi"],
        "vaf": _r(f["vaf"]),
        "afp": _r(f["afp"]),
        "cocomo_mode": c["mode"],
        "kloc": {k: _r(x) for k, x in c["kloc"].items()},
        "eaf": _r(c["eaf"]),
        "effort": {
            m: {k: _r(c[m][k]["effort"]) for k in c["kloc"]} for m in ("basic", "intermediate")
        },
        "tdev": {m: {k: _r(c[m][k]["tdev"]) for k in c["kloc"]} for m in ("basic", "intermediate")},
        "staff": {
            m: {k: _r(c[m][k]["staff"]) for k in c["kloc"]} for m in ("basic", "intermediate")
        },
        "critical_path": s["path"],
        "critical_path_length_days": _r(s["length"]),
        "deadline_working_day": s["deadline"],
        "project_variance": _r(s["variance"]),
        "z": _r(s["z"]),
        "probability": _r(s["probability"]),
        "cost_basis": v["basis"],
        "development_cost": _r(v["development_cost"]),
        "npv": _r(v["base"]["npv"]),
        "roi": _r(v["base"]["roi"]),
        "roi_pv": _r(v["base"]["roi_pv"]),
        "payback_years": _r(v["base"]["payback"]),
        "break_even_cases": _r(v["break_even_cases"]),
        "benefit_stress_factor": v["benefit_stress"]["factor"],
        "npv_benefit_stress": _r(v["benefit_stress"]["npv"]),
        "other_basis": v["other_basis"]["basis"],
        "npv_other_basis": _r(v["other_basis"]["npv"]),
        "matrix_winner": results["matrix"]["winner"],
        "matrix_totals": {r["id"]: _r(r["total"]) for r in results["matrix"]["ranking"]},
        "decision_tables": {t["table"]["id"]: len(t["reduced"]) for t in results["tables"]},
    }


def _pair(numbers: dict, places: int = 2) -> str:
    return f"{num(numbers['fpa'], places)} / {num(numbers['measured'], places)}"


def _summary_rows(head: dict, deadline: date) -> list[list[str]]:
    years = head["payback_years"]
    payback = "not reached in the cash-flow horizon" if years is None else f"{num(years)} years"
    z_text = "n/a" if head["z"] is None else num(head["z"], 3)
    fpa_line = f"{head['ufp']} / {head['tdi']} / {num(head['vaf'])} / {num(head['afp'])}"
    inter = f"{num(head['eaf'], 4)}; {_pair(head['effort']['intermediate'])}"
    length = f"{num(head['critical_path_length_days'], 3)} / {head['deadline_working_day']}"
    roi = f"{num(100 * head['roi'], 1)} % / {num(100 * head['roi_pv'], 1)} %"
    cases = "none" if head["break_even_cases"] is None else num(head["break_even_cases"])
    stress = f"{num(100 * head['benefit_stress_factor'], 0)} %"
    other = num(head["npv_other_basis"], 0)
    return [
        ["UFP / TDI / VAF / AFP", fpa_line, "fpa.md"],
        ["KLOC (a) from FP / (b) measured", _pair(head["kloc"], 3), "cocomo.md"],
        ["Basic effort PM (a / b)", _pair(head["effort"]["basic"]), "cocomo.md"],
        ["Basic TDEV months (a / b)", _pair(head["tdev"]["basic"]), "cocomo.md"],
        ["EAF; intermediate effort PM (a / b)", inter, "cocomo.md"],
        ["Intermediate TDEV months (a / b)", _pair(head["tdev"]["intermediate"]), "cocomo.md"],
        ["Critical path", " → ".join(head["critical_path"]), "schedule.md"],
        ["Critical path length / deadline (working days)", length, "schedule.md"],
        [
            f"P(finish by {charts.day_label(deadline)})",
            f"{num(100 * head['probability'], 1)} % (z = {z_text})",
            "schedule.md",
        ],
        ["Development cost (USD)", num(head["development_cost"], 0), "value.md"],
        ["NPV (USD)", num(head["npv"], 0), "value.md"],
        ["ROI / ROI on present values", roi, "value.md"],
        ["Payback", payback, "value.md"],
        ["Fraud cases a year for NPV = 0", cases, "value.md"],
        [f"NPV with benefits at {stress} (USD)", num(head["npv_benefit_stress"], 0), "value.md"],
        [f"NPV with the {head['other_basis']} cost basis (USD)", other, "value.md"],
        ["Matrix winner", head["matrix_winner"], "matrix.md"],
    ]


def _summary_md(head: dict, deadline: date) -> str:
    rows = _summary_rows(head, deadline)
    return "# Headline numbers\n\n" + md_table(["Quantity", "Value", "Details"], rows) + "\n"


def documents(results: dict, data: dict[str, dict]) -> dict[str, str]:
    """Each Markdown output and summary.json, by file name."""
    head = summary(results)
    sloc = data["sloc.json"]
    note = (
        f"{sloc['value']} SLOC in {sloc['files']} files at commit {sloc['commit']} "
        f"({sloc['source']}); not counted: {sloc['not_counted']}."
    )
    mode_reason = data["cocomo.json"]["mode"]["reason"]
    return {
        "fpa.md": fpa.render(results["fpa"]),
        "cocomo.md": cocomo.render(results["cocomo"], results["fpa"]["afp"], note, mode_reason),
        "schedule.md": pert.render(results["schedule"]),
        "value.md": value.render(results["value"]),
        "matrix.md": matrix.render(results["matrix"], data["matrix.json"]),
        "decision_tables.md": dtable.render(results["tables"]),
        "summary.md": _summary_md(head, results["schedule"]["deadline_date"]),
        "summary.json": json.dumps(head, indent=2, ensure_ascii=False) + "\n",
    }


def write_all(out: Path, docs: dict[str, str], schedule: dict) -> list[str]:
    """Write the documents and the charts; an OS error becomes one CalcError line."""
    try:
        out.mkdir(parents=True, exist_ok=True)
        for name, text in docs.items():
            write_text(out / name, text)
        for name, draw in CHARTS.items():
            draw(schedule, out / name)
    except OSError as err:
        raise CalcError(write_error(err)) from err
    return [*docs, *CHARTS]


def build(inputs: Path, out: Path) -> list[str]:
    """Load, compute and write everything; return the names of the files written."""
    data = _load(inputs)
    results = compute(data)
    return write_all(out, documents(results, data), results["schedule"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--inputs", type=Path, default=HERE / "inputs")
    parser.add_argument("--out", type=Path, default=HERE / "out")
    args = parser.parse_args(argv)
    try:
        written = build(args.inputs, args.out)
    except CalcError as err:
        print(f"calc: {err}")
        return 1
    print(f"calc: wrote {len(written)} files to {shown(args.out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
