"""The per-template table of the knowledge-graph report."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping

from evaluation.kg.harness import CONFIGS, Outcome
from evaluation.kg.questions import TEMPLATES, template_index

TEMPLATE_HEADER = (
    "| Relation | Template | Question | n | Routes | Gold in evidence | Ranking misses "
    "| Routing misses | Relations returned on ranking misses |"
)
NONE_CELL = "-"
ON, OFF = CONFIGS
ALL = "all"
ALL_BUT_LATE = "all except pays_late_to"


def count_cell(stats: Mapping[str, float], name: str) -> str:
    """'k/n (x%)' for the count called `name` in a statistics row."""
    return f"{int(stats[name + '_count'])}/{int(stats['n'])} ({stats[name]:.1%})"


def _is_ranking_miss(row: Outcome) -> bool:
    return row.error is None and "kg" in row.route and not row.evidence_hit


def _is_routing_miss(row: Outcome) -> bool:
    return row.error is None and "kg" not in row.route and not row.evidence_hit


def _routes(rows: list[Outcome]) -> str:
    common = Counter(row.route for row in rows).most_common(1)[0][0]
    return "+".join(common) or NONE_CELL


def _relations(rows: list[Outcome]) -> str:
    counts = Counter(rel for row in rows if _is_ranking_miss(row) for rel in row.kg_relations)
    return ", ".join(f"{rel} x{n}" for rel, n in counts.most_common()) or NONE_CELL


def _template_row(relation: str, index: int, rows: list[Outcome]) -> str:
    question = TEMPLATES[relation][index].replace("{name}", "X")
    cells = [
        relation,
        str(index),
        question,
        str(len(rows)),
        _routes(rows),
        f"{sum(r.evidence_hit for r in rows)}/{len(rows)}",
        str(sum(_is_ranking_miss(r) for r in rows)),
        str(sum(_is_routing_miss(r) for r in rows)),
        _relations(rows),
    ]
    return "| " + " | ".join(cells) + " |"


def template_table(outcomes: list[Outcome]) -> list[str]:
    """One row per (relation, template) over the KG-on outcomes."""
    kg_on = [row for row in outcomes if row.config == ON]
    lines = [TEMPLATE_HEADER, "|" + "---|" * (TEMPLATE_HEADER.count("|") - 1)]
    for relation in TEMPLATES:
        for index in range(len(TEMPLATES[relation])):
            rows = [
                r
                for r in kg_on
                if r.relation == relation and template_index(r.question_id) == index
            ]
            if rows:
                lines.append(_template_row(relation, index, rows))
    return lines
