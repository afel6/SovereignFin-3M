"""Decision tables: check the 2^n rules, merge rules step by step and check the reduced table."""

import itertools

from docs.report.calc.files import STR, TEXT, CalcError, check, md_table, need

DONT_CARE = "-"
CITES = [{"at": TEXT}]
SCHEMA = {
    "tables": [
        {
            "id": TEXT,
            "title": TEXT,
            "mirrors": TEXT,
            "conditions": [{"id": TEXT, "text": TEXT, "cite": CITES}],
            "actions": [{"id": TEXT, "text": TEXT}],
            "rules": [{"when": STR, "do": [TEXT], "cite": CITES, "note?": STR}],
        }
    ]
}


def matches(pattern: str, entry: str) -> bool:
    """True when a reduced pattern (Y, N or -) covers a full Y/N entry."""
    return all(p in (DONT_CARE, e) for p, e in zip(pattern, entry, strict=True))


def check_table(table: dict) -> list[dict]:
    """The rules, refused unless they list every Y/N combination exactly once."""
    where = need(table, "id", "decision table")
    width = len(need(table, "conditions", where))
    rules = need(table, "rules", where)
    entries = [need(r, "when", where) for r in rules]
    expected = {"".join(c) for c in itertools.product("YN", repeat=width)}
    if any(len(e) != width or set(e) - {"Y", "N"} for e in entries):
        raise CalcError(f"{where}: each rule needs one Y or N per condition ({width})")
    if len(entries) != len(set(entries)) or set(entries) != expected:
        raise CalcError(f"{where}: list each of the {2**width} condition combinations once")
    return rules


def _merge(left: str, right: str) -> str | None:
    diff = [i for i, (a, b) in enumerate(zip(left, right, strict=True)) if a != b]
    if len(diff) != 1 or DONT_CARE in (left[diff[0]], right[diff[0]]):
        return None
    return left[: diff[0]] + DONT_CARE + left[diff[0] + 1 :]


def _one_pass(current: list[dict], pass_no: int) -> tuple[list[dict], list[dict]]:
    steps, merged_rules, used = [], [], set()
    for i, j in itertools.combinations(range(len(current)), 2):
        left, right = current[i], current[j]
        merged = _merge(left["when"], right["when"]) if left["do"] == right["do"] else None
        if merged is None:
            continue
        steps.append(
            {"pass": pass_no, "left": left["when"], "right": right["when"], "merged": merged}
        )
        used |= {i, j}
        if all(r["when"] != merged for r in merged_rules):
            merged_rules.append({"when": merged, "do": left["do"]})
    kept = [rule for k, rule in enumerate(current) if k not in used]
    return steps, _in_table_order(merged_rules + kept)


def _in_table_order(rules: list[dict]) -> list[dict]:
    """Y and - before N, read left to right, like the full table."""
    rank = {"Y": "0", "N": "1", DONT_CARE: "0"}
    return sorted(rules, key=lambda r: "".join(rank[c] for c in r["when"]))


def reduce(rules: list[dict]) -> tuple[list[dict], list[dict]]:
    """Merge pairs with the same actions that differ in one condition, pass after pass."""
    current = [{"when": r["when"], "do": list(r["do"])} for r in rules]
    steps: list[dict] = []
    pass_no = 0
    while True:
        pass_no += 1
        new_steps, current = _one_pass(current, pass_no)
        if not new_steps:
            return steps, current
        steps += new_steps


def _check_reduced(table: dict, rules: list[dict], reduced: list[dict]) -> None:
    for rule in rules:
        hits = [r["do"] for r in reduced if matches(r["when"], rule["when"])]
        if not hits or any(h != rule["do"] for h in hits):
            raise CalcError(
                f"{table['id']}: the reduced table does not reproduce rule {rule['when']}"
            )


def analyse(data: dict) -> list[dict]:
    """For each table: its full rules, the merge steps and the checked reduced rules."""
    check(data, SCHEMA, "decision_tables.json")
    results = []
    for table in data["tables"]:
        rules = check_table(table)
        steps, reduced = reduce(rules)
        _check_reduced(table, rules, reduced)
        results.append({"table": table, "steps": steps, "reduced": reduced})
    return results


def _rule_rows(table: dict, rules: list[dict], cited: bool) -> list[list[object]]:
    actions = [a["id"] for a in table["actions"]]
    rows = []
    for n, rule in enumerate(rules, 1):
        row = [n, rule["when"], *("X" if a in rule["do"] else "" for a in actions)]
        if cited:
            row.append(
                "<br>".join(c["at"] for c in rule["cite"])
                + (f" ({rule['note']})" if rule.get("note") else "")
            )
        rows.append(row)
    return rows


def _render_table(result: dict) -> list[str]:
    table = result["table"]
    conds = " ".join(c["id"] for c in table["conditions"])
    actions = [a["id"] for a in table["actions"]]
    cond_rows = [
        [c["id"], c["text"], "<br>".join(x["at"] for x in c["cite"])] for c in table["conditions"]
    ]
    act_rows = [[a["id"], a["text"]] for a in table["actions"]]
    steps = [
        f"- Pass {s['pass']}: {s['left']} + {s['right']} → {s['merged']}" for s in result["steps"]
    ]
    return [
        f"## {table['id']}: {table['title']}",
        f"Mirrors {table['mirrors']}.",
        md_table(["Condition", "Text", "Code"], cond_rows),
        md_table(["Action", "Text"], act_rows),
        f"### Full table: all {len(table['rules'])} rules (conditions {conds}; X = action taken)",
        md_table(["Rule", conds, *actions, "Code"], _rule_rows(table, table["rules"], True)),
        "### Rule reduction",
        "Two rules with the same actions that differ in one condition merge into one rule with "
        '"-" (don\'t care) for that condition; passes repeat until no pair merges.',
        "\n".join(steps),
        f"### Reduced table: {len(result['reduced'])} rules",
        md_table(["Rule", conds, *actions], _rule_rows(table, result["reduced"], False)),
    ]


def render(results: list[dict]) -> str:
    """Markdown with each table's conditions, actions, full rules, merge steps and reduced rules."""
    parts = ["# Decision tables with rule reduction"]
    for result in results:
        parts += _render_table(result)
    return "\n\n".join(parts) + "\n"
