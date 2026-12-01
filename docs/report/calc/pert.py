"""PERT/CPM: expected times, forward and backward pass, critical path and finish probability."""

import math
import re
from datetime import date, datetime, timedelta

from docs.report.calc.files import ANY, NUMBER, STR, TEXT, CalcError, check, md_table, need, num

CLEAN_PLACES = 9
# Float noise tolerance: well above the 10^-CLEAN_PLACES rounding step, so a zero slack that a
# chain of roundings leaves one step off still counts as zero.
EPS = 1e-6
PERT_WEIGHT_M = 4
PERT_DIVISOR = 6
ONE_DAY = timedelta(days=1)
WBS_CODE = re.compile(r"\d+(\.\d+)*")
ACTIVITY = {
    "id": TEXT,
    "wbs": TEXT,
    "name": TEXT,
    "preds": [TEXT],
    "o": NUMBER,
    "m": NUMBER,
    "p": NUMBER,
}
SCHEMA = {
    "start": {"value": ANY},
    "status_date": {"value": ANY},
    "deadline": {"value": ANY},
    "non_working_days?": [{"date": ANY}],
    "status_note?": STR,
    "wbs": [{"code": TEXT, "name": TEXT}],
    "activities": [ACTIVITY],
}


def expected(o: float, m: float, p: float) -> float:
    """te = (o + 4m + p) / 6."""
    return (o + PERT_WEIGHT_M * m + p) / PERT_DIVISOR


def variance(o: float, p: float) -> float:
    """variance = ((p - o) / 6)^2."""
    return ((p - o) / PERT_DIVISOR) ** 2


def _check(activities: list[dict]) -> dict[str, dict]:
    check(activities, [ACTIVITY], "schedule.json activities")
    if not activities:
        raise CalcError("schedule.json activities: list at least one activity")
    by_id: dict[str, dict] = {}
    for act in activities:
        act_id = need(act, "id", "activity")
        o, m, p = (need(act, k, act_id) for k in ("o", "m", "p"))
        if act_id in by_id:
            raise CalcError(f"schedule.json activity {act_id} is listed twice")
        if not 0 <= o <= m <= p:
            raise CalcError(f"schedule.json activity {act_id}: needs 0 <= o <= m <= p")
        by_id[act_id] = act
    for act in activities:
        for pred in need(act, "preds", act["id"]):
            if pred not in by_id:
                raise CalcError(f"schedule.json activity {act['id']}: unknown predecessor {pred}")
    return by_id


def topological_order(by_id: dict[str, dict]) -> list[str]:
    """Activity ids with every predecessor first; a cycle raises CalcError."""
    done: list[str] = []
    placed: set[str] = set()
    while len(done) < len(by_id):
        ready = [i for i in by_id if i not in placed and set(by_id[i]["preds"]) <= placed]
        if not ready:
            raise CalcError("schedule.json: the activity network has a cycle")
        done += ready
        placed |= set(ready)
    return done


def _clean(value: float) -> float:
    """Drop float noise from sums of sixths, so a zero slack prints as 0.00, not -0.00."""
    return round(value, CLEAN_PLACES) + 0.0


def schedule(activities: list[dict]) -> list[dict]:
    """Rows in input order with te, variance, ES, EF, LS, LF and slack."""
    by_id = _check(activities)
    order = topological_order(by_id)
    rows = {
        i: {**a, "te": expected(a["o"], a["m"], a["p"]), "var": variance(a["o"], a["p"])}
        for i, a in by_id.items()
    }
    for i in order:
        es = max((rows[p]["ef"] for p in rows[i]["preds"]), default=0)
        rows[i] = {**rows[i], "es": _clean(es), "ef": _clean(es + rows[i]["te"])}
    end = max(r["ef"] for r in rows.values())
    succs = {i: [j for j in order if i in by_id[j]["preds"]] for i in order}
    for i in reversed(order):
        lf = min((rows[s]["ls"] for s in succs[i]), default=end)
        slack = _clean(lf - rows[i]["ef"])
        slack = 0.0 if slack < EPS else slack
        rows[i] = {**rows[i], "lf": lf, "ls": _clean(rows[i]["es"] + slack), "slack": slack}
    return [rows[a["id"]] for a in activities]


def critical_paths(rows: list[dict]) -> list[list[str]]:
    """Every chain of zero-slack activities from a start to the project end, in input order."""
    crit = {r["id"]: r for r in rows if abs(r["slack"]) < EPS}
    end = max(r["ef"] for r in rows)

    def extend(path: list[str]) -> list[list[str]]:
        last = crit[path[-1]]
        nexts = [
            r["id"]
            for r in crit.values()
            if last["id"] in r["preds"] and abs(r["es"] - last["ef"]) < EPS
        ]
        if not nexts:
            return [path] if abs(last["ef"] - end) < EPS else []
        return [p for n in nexts for p in extend([*path, n])]

    starts = [i for i, r in crit.items() if abs(r["es"]) < EPS]
    return [p for s in starts for p in extend([s])]


def path_variance(path: list[str], rows: list[dict]) -> float:
    """Project variance: the sum of the variances on the path only."""
    by_id = {r["id"]: r for r in rows}
    return sum(by_id[i]["var"] for i in path)


def chosen_path(rows: list[dict]) -> list[str]:
    """The critical path with the largest variance; the first one wins a tie."""
    paths = critical_paths(rows)
    best = max(path_variance(p, rows) for p in paths)
    return next(p for p in paths if abs(path_variance(p, rows) - best) < EPS)


def finish_probability(deadline: float, length: float, var: float) -> tuple[float | None, float]:
    """z = (deadline - length) / sqrt(variance) and P(finish by deadline) = Φ(z)."""
    if var <= 0:
        return None, 1.0 if length <= deadline else 0.0
    z = (deadline - length) / math.sqrt(var)
    return z, 0.5 * (1 + math.erf(z / math.sqrt(2)))


def working_days(start: date, end: date, off: set[date]) -> list[date]:
    """Every day from start to end inclusive that is not in off."""
    count = (end - start).days + 1
    return [d for d in (start + timedelta(days=n) for n in range(count)) if d not in off]


def to_datetime(offset: float, days: list[date], end: bool = False) -> datetime:
    """The moment that is offset working days after the start of the first day.

    With end=True a whole offset is the end of the working day before it, so a finish never
    lands on the start of the next working day across a non-working day.
    """
    index = math.ceil(offset - EPS) - 1 if end else int(offset)
    index = min(max(index, 0), len(days) - 1)
    base = datetime.combine(days[index], datetime.min.time())
    return base + (offset - index) * ONE_DAY


def _on_calendar(index: int, days: list[date]) -> date | None:
    return days[index] if index < len(days) else None


def start_day(offset: float, days: list[date]) -> date | None:
    """The working day on which an activity with this early start begins; None after the last."""
    return _on_calendar(int(offset + EPS), days)


def finish_day(offset: float, days: list[date]) -> date | None:
    """The working day on which an activity with this early finish ends; None after the last."""
    return _on_calendar(max(math.ceil(offset - EPS) - 1, 0), days)


def _date(raw: object, where: str) -> date:
    try:
        return date.fromisoformat(raw)
    except (TypeError, ValueError) as err:
        raise CalcError(f"schedule.json {where}: '{raw}' is not a YYYY-MM-DD date") from err


def _day(data: dict, key: str) -> date:
    return _date(need(need(data, key, "schedule.json"), "value", f"schedule.json {key}"), key)


def _check_wbs(data: dict, activities: list[dict]) -> list[dict]:
    """The WBS list, refused unless it has one root and every code is numbers joined by dots."""
    wbs = need(data, "wbs", "schedule.json")
    codes = {w["code"] for w in wbs}
    for code in [*codes, *(a["wbs"] for a in activities)]:
        if not WBS_CODE.fullmatch(code):
            raise CalcError(f"schedule.json: WBS code '{code}' must be numbers joined by dots")
    roots = [c for c in codes if "." not in c]
    if len(roots) != 1:
        raise CalcError(f"schedule.json wbs: needs exactly one root code, found {len(roots)}")
    for act in activities:
        parent = act["wbs"].rsplit(".", 1)[0]
        if parent not in codes:
            raise CalcError(
                f"schedule.json activity {act['id']}: WBS parent {parent} is not in the WBS list"
            )
    return wbs


def analyse(data: dict) -> dict:
    """Schedule the network on the working-day calendar and score it against the deadline."""
    check(data, SCHEMA, "schedule.json")
    start, status, deadline = (_day(data, k) for k in ("start", "status_date", "deadline"))
    off = {_date(d["date"], "non_working_days") for d in data.get("non_working_days", [])}
    # The charts draw each of these days to its end, so the day after it must be a date too.
    if max(status, deadline, *off) >= date.max:
        raise CalcError(f"schedule.json: dates must come before {date.max.isoformat()}")
    days = working_days(start, deadline, off)
    if not days:
        raise CalcError("schedule.json: no working day from the start to the deadline")
    activities = data["activities"]
    try:
        rows = schedule(activities)
    except OverflowError as err:
        raise CalcError("schedule.json: a duration is too large to compute") from err
    length = max(r["ef"] for r in rows)
    # The last working day plus the days past the calendar must stay a date Python can hold.
    if not math.isfinite(length) or length - len(days) >= (date.max - days[-1]).days:
        raise CalcError("schedule.json: the plan ends after the last date a calendar can show")
    path = chosen_path(rows)
    var = path_variance(path, rows)
    z, prob = finish_probability(len(days), length, var)
    return {
        "rows": rows,
        "rows_by_id": {r["id"]: r for r in rows},
        "wbs": _check_wbs(data, activities),
        "days": days,
        "off": sorted(off),
        "status": len(working_days(start, status, off)),
        "status_date": status,
        "deadline": len(days),
        "deadline_date": deadline,
        "paths": critical_paths(rows),
        "path": path,
        "length": length,
        "variance": var,
        "z": z,
        "probability": prob,
        "note": data.get("status_note", ""),
    }


def _dates(row: dict, days: list[date]) -> list[str]:
    finish = finish_day(row["ef"], days)
    begin = finish if row["te"] == 0 else start_day(row["es"], days)
    return [d.isoformat() if d else "after deadline" for d in (begin, finish)]


def _pert_rows(result: dict) -> list[list[object]]:
    out = []
    for r in result["rows"]:
        begin, finish = _dates(r, result["days"])
        status = "done" if "actual" in r else "planned"
        cells = [r["o"], r["m"], r["p"], num(r["te"], 3), num(r["var"], 4)]
        cells += [num(r[k], 3) for k in ("es", "ef", "ls", "lf", "slack")]
        out.append(
            [
                r["id"],
                r["wbs"],
                r["name"],
                ", ".join(r["preds"]) or "-",
                *cells,
                begin,
                finish,
                status,
            ]
        )
    return out


def _step_rows(result: dict) -> list[list[object]]:
    return [
        [
            r["id"],
            f"({r['o']} + 4 × {r['m']} + {r['p']}) / 6 = {num(r['te'], 3)}",
            f"(({r['p']} − {r['o']}) / 6)² = {num(r['var'], 4)}",
        ]
        for r in result["rows"]
    ]


def _wbs_rows(result: dict) -> list[list[object]]:
    acts = {r["wbs"]: r for r in result["rows"]}
    codes = sorted(
        {w["code"] for w in result["wbs"]} | set(acts), key=lambda c: [int(x) for x in c.split(".")]
    )
    names = {w["code"]: w["name"] for w in result["wbs"]}
    return [
        [c, acts[c]["name"] if c in acts else names[c], acts[c]["id"] if c in acts else "-"]
        for c in codes
    ]


def _path_lines(result: dict) -> list[str]:
    by_id = result["rows_by_id"]
    terms = " + ".join(num(by_id[i]["var"], 4) for i in result["path"])
    sigma = math.sqrt(result["variance"])
    z_text = "undefined (variance 0)" if result["z"] is None else num(result["z"], 3)
    return [
        f"Critical path: {' → '.join(result['path'])} "
        f"(length {num(result['length'], 3)} working days).",
        f"Critical paths found: {len(result['paths'])}: "
        + "; ".join(" → ".join(p) for p in result["paths"])
        + ". The table uses the one with the largest variance (the first on a tie).",
        f"Project variance = sum of the variances on the critical path = {terms} = "
        f"{num(result['variance'], 4)}; σ = √{num(result['variance'], 4)} = {num(sigma, 4)} days.",
        f"z = (deadline − length) / σ = ({result['deadline']} − {num(result['length'], 3)}) / "
        f"{num(sigma, 4)} = {z_text}",
        f"P(finish by the deadline) = Φ(z) = {num(result['probability'], 4)} "
        f"({num(100 * result['probability'], 1)} %).",
    ]


def render(result: dict) -> str:
    """Markdown with the WBS, every PERT step, both passes, the critical path and P(deadline)."""
    days = result["days"]
    headers = ["ID", "WBS", "Activity", "Pred.", "o", "m", "p", "te", "Var", "ES", "EF", "LS", "LF"]
    headers += ["Slack", "Start", "Finish", "Status"]
    parts = [
        "# Work breakdown, PERT and critical path",
        f"Durations are in working days. Day 0 starts at 00:00 on {days[0].isoformat()}; "
        f"{', '.join(d.isoformat() for d in result['off']) or 'no day'} "
        "had no recorded work and is "
        f"not a working day. The deadline is the end of {days[-1].isoformat()}, working day "
        f"{result['deadline']}. Work up to working day {result['status']} is done; its durations "
        "are the actual git log dates, so o = m = p and the variance is 0.",
        "## Work breakdown structure",
        md_table(["WBS", "Element", "Activity"], _wbs_rows(result)),
        "## Expected time and variance",
        "te = (o + 4m + p) / 6 and variance = ((p − o) / 6)².",
        md_table(["ID", "te", "Variance"], _step_rows(result)),
        "## Forward and backward pass",
        "ES = largest EF of the predecessors (0 without any); EF = ES + te; LF = smallest LS of "
        "the successors (the project end without any); LS = LF − te; slack = LS − ES.",
        md_table(headers, _pert_rows(result)),
        "## Critical path and probability of finishing by the deadline",
        *_path_lines(result),
        result["note"],
    ]
    return "\n\n".join(p for p in parts if p) + "\n"
