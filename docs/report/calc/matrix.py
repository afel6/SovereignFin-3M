"""Weighted decision matrix: weights that sum to 1, scores 1 to 5, totals and ranking."""

import math

from docs.report.calc.files import (
    ANY,
    NUMBER,
    STR,
    TEXT,
    CalcError,
    check,
    md_table,
    need,
    num,
    whole,
)

SCORE_MIN = 1
SCORE_MAX = 5
WEIGHT_TOLERANCE = 1e-9
SCHEMA = {
    "scale?": STR,
    "criteria": [{"id": TEXT, "name": TEXT, "weight": NUMBER, "reason?": STR}],
    "options": [{"id": TEXT, "name": TEXT, "scores": {"*": {"score": ANY, "reason": TEXT}}}],
}


def _check_weights(criteria: list[dict]) -> None:
    weights = [need(c, "weight", need(c, "id", "criterion")) for c in criteria]
    if any(isinstance(w, bool) or not isinstance(w, int | float) or w < 0 for w in weights):
        raise CalcError("matrix.json: every criterion weight must be a number of at least 0")
    total = math.fsum(weights)
    if not math.isclose(total, 1.0, abs_tol=WEIGHT_TOLERANCE):
        raise CalcError(f"matrix.json: the criterion weights sum to {total:g}, not 1")


def _score(option: dict, criterion_id: str) -> int:
    entry = need(need(option, "scores", option["id"]), criterion_id, f"{option['id']} scores")
    where = f"{option['id']}.{criterion_id} score"
    return whole(need(entry, "score", where), where, SCORE_MIN, SCORE_MAX)


def weighted(data: dict) -> dict:
    """Each option's weighted total Σ weight × score, ranked high to low (ties keep input order)."""
    check(data, SCHEMA, "matrix.json")
    if not data["options"]:
        raise CalcError("matrix.json options: list at least one option")
    criteria = data["criteria"]
    _check_weights(criteria)
    rows = []
    for option in need(data, "options", "matrix.json"):
        need(option, "id", "option")
        scores = [_score(option, c["id"]) for c in criteria]
        total = sum(c["weight"] * s for c, s in zip(criteria, scores, strict=True))
        rows.append(
            {
                "id": option["id"],
                "name": option["name"],
                "scores": scores,
                "total": total,
            }
        )
    ranking = sorted(rows, key=lambda r: -r["total"])
    return {"criteria": criteria, "rows": rows, "ranking": ranking, "winner": ranking[0]["id"]}


def render(result: dict, data: dict) -> str:
    """Markdown with the criteria, the score matrix, every weighted sum and the ranking."""
    criteria = result["criteria"]
    crit_rows = [[c["id"], c["name"], c["weight"], c.get("reason", "")] for c in criteria]
    score_rows = [[r["name"], *r["scores"], num(r["total"])] for r in result["rows"]]
    sums = [
        f"{r['name']}: "
        + " + ".join(f"{c['weight']} × {s}" for c, s in zip(criteria, r["scores"], strict=True))
        + f" = {num(r['total'])}"
        for r in result["rows"]
    ]
    rank_rows = [
        [n, r["id"], r["name"], num(r["total"])] for n, r in enumerate(result["ranking"], 1)
    ]
    reason_rows = [
        [o["name"], c["name"], o["scores"][c["id"]]["score"], o["scores"][c["id"]]["reason"]]
        for o in data["options"]
        for c in criteria
    ]
    parts = [
        "# Weighted decision matrix",
        data.get("scale", ""),
        "## Criteria and weights",
        md_table(["ID", "Criterion", "Weight", "Reason"], crit_rows),
        f"Sum of weights = {' + '.join(str(c['weight']) for c in criteria)} = "
        f"{num(math.fsum(c['weight'] for c in criteria))}",
        "## Scores and weighted totals",
        md_table(["Option", *(c["name"] for c in criteria), "Weighted total"], score_rows),
        "\n".join(f"- {line}" for line in sums),
        "## Ranking",
        md_table(["Rank", "ID", "Option", "Weighted total"], rank_rows),
        f"Highest weighted total: {result['ranking'][0]['name']}.",
        "## Score reasons",
        md_table(["Option", "Criterion", "Score", "Reason"], reason_rows),
    ]
    return "\n\n".join(p for p in parts if p) + "\n"
