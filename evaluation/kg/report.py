"""Summaries and the markdown report of the knowledge-graph question set."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping

from evaluation.kg.harness import ANSWERED, CONFIGS, Outcome
from evaluation.kg.questions import TEMPLATES
from evaluation.kg.report_tables import template_table

ON, OFF = CONFIGS
ALL = "all"
ALL_BUT_LATE = "all except pays_late_to"
LATE = "pays_late_to"
Summary = dict[tuple[str, str], dict[str, float]]

RETRIEVAL_HEADER = (
    "| Relation | n | Evidence hit on | Evidence hit off | KG routed on | Errors on | Errors off |"
)
LIVE_HEADER = (
    "| Relation | n | Answered on | Answered off | Answer hit on | Answer hit off "
    "| Errors on | Errors off |"
)
ANSWER_EXCERPT_CHARS = 200  # answer characters the report reads; the outcomes file keeps all
QUOTE_CHARS = 120  # answer characters quoted per answered-without-gold line
ROUTING_ONLY = "supplied_by"  # any lookup for the company finds one of its suppliers
ROUTING_ONLY_LABEL = f"{ROUTING_ONLY} (routing only)"

SCOPE_TEST = (
    "What KG off can reach: these relation facts come from the synthetic ERP data and the "
    "KG built from it. Only 14 of the 1788 vendor names appear anywhere in the 10-K corpus "
    "(common words such as Daniel, Barre or Mace; none is a supplier of a held-out company), "
    "shared-vendor pairs exist only in the ERP data, and the sector label is in the 10-K text "
    "of 2 of the 8 held-out companies (AbbVie, Intuit). So KG off can hardly reach these "
    "facts: the comparison shows that the KG route makes ERP relation facts reachable, not "
    "that retrieval got better. The questions are templates (3 rewordings per (company, "
    "relation) group), so they are not independent. Counted on 2026-11-25 over "
    "data/processed/cleaned_10k_reports.parquet and data/kg/kg_triples.parquet."
)
ROUTING_ONLY_NOTE = (
    "supplied_by is routing only: its gold is every supplier of the company, and most of a "
    "company's facts are supplier facts, so any lookup for the company returns one (see the "
    "nonsense-query control). Its evidence hit repeats its KG-routed rate: it measures "
    "routing, not ranking."
)
PAYS_LATE_NOTE = (
    "pays_late_to is reported apart: it is never routed to the KG (template 0 matches the "
    "late_payments SQL rule in both configs; templates 1 and 2 match no rule and go to RAG "
    "only; see Routes in the per-template table), so its row says nothing about the KG. The "
    'rows "all except pays_late_to" give the totals without it.'
)
LIVE_NOTE = (
    "The live level runs end to end with the real LLM on a small paced sample sized to the "
    "free-tier call budget; with this few questions it illustrates, it does not measure."
)
VERDICT_NOTE = (
    '"KG on beats KG off" means that more asks found a gold value with the KG route than '
    "without it; with the scope above it is a reachability result."
)
ATLASKV_SECTION = (
    "AtlasKV (optional, Colab): notebooks/atlaskv_colab.ipynb runs it on a T4 (steps in "
    "atlas_kv/README.md). Its exact match and ROUGE-L against the KG-in-context baseline are "
    "recorded in evaluation/kg/atlaskv_results.md once run, reported either way; until then it "
    "has not been run."
)
HELD_OUT_SCOPE = "held-out companies"
OTHER_SCOPE = "companies that are not held out"


def _rate(part: int, whole: int) -> float:
    return part / whole if whole else 0.0


def _stats(rows: list[Outcome]) -> dict[str, float]:
    n = len(rows)
    counts = {
        "evidence_hit": sum(r.evidence_hit for r in rows),
        "answer_hit": sum(r.answer_hit for r in rows),
        "answered": sum(r.outcome == ANSWERED for r in rows),
        "kg_routed": sum("kg" in r.route for r in rows),
    }
    stats: dict[str, float] = {"n": n}
    for name, count in counts.items():
        stats[name] = _rate(count, n)
        stats[f"{name}_count"] = count
    stats["errors"] = sum(r.error is not None for r in rows)
    stats["retried"] = sum(r.attempts > 1 for r in rows)
    return stats


def summarize(outcomes: Iterable[Outcome]) -> Summary:
    """Statistics per (relation, config), (all, config) and (all except pays_late_to, config)."""
    rows = list(outcomes)
    keys = {(r.relation, r.config) for r in rows}
    keys |= {(label, config) for label in (ALL, ALL_BUT_LATE) for config in CONFIGS}

    def member(key: tuple[str, str], row: Outcome) -> bool:
        label, config = key
        if row.config != config:
            return False
        return (
            label == ALL
            or (label == ALL_BUT_LATE and row.relation != LATE)
            or (label == row.relation)
        )

    return {key: _stats([r for r in rows if member(key, r)]) for key in sorted(keys)}


def _count_cell(stats: dict[str, float], name: str) -> str:
    return f"{int(stats[name + '_count'])}/{int(stats['n'])} ({stats[name]:.1%})"


def _row_label(relation: str) -> str:
    return ROUTING_ONLY_LABEL if relation == ROUTING_ONLY else relation


def _table(summary: Summary, header: str, columns: tuple[tuple[str, bool], ...]) -> list[str]:
    lines = [header, "|" + "---|" * (header.count("|") - 1)]
    for relation in [*TEMPLATES, ALL, ALL_BUT_LATE]:
        on, off = summary.get((relation, ON)), summary.get((relation, OFF))
        if not on or not off or not on["n"]:
            continue
        cells = [_row_label(relation), str(int(on["n"]))]
        for name, both in columns:
            cells += (
                [_count_cell(on, name), _count_cell(off, name)] if both else [_count_cell(on, name)]
            )
        cells += [str(int(on["errors"])), str(int(off["errors"]))]
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def _verdict(label: str, summary: Summary, metric: str, ran: bool) -> str:
    head = f"KG on beats KG off ({label}): "
    if not ran:
        return head + "not run"
    on, off = summary[(ALL, ON)], summary[(ALL, OFF)]
    if on["errors"] or off["errors"]:
        return head + f"not valid ({int(on['errors'])} errored asks on, {int(off['errors'])} off)"
    hits = [int(stats[metric + "_count"]) for stats in (on, off)]
    answer = "yes" if hits[0] > hits[1] else "no"
    return head + f"{answer} ({hits[0]}/{int(on['n'])} vs {hits[1]}/{int(off['n'])})"


def _control_line(control: Mapping[str, tuple[int, int]]) -> str:
    order = [r for r in TEMPLATES if r in control] + sorted(set(control) - set(TEMPLATES))
    parts = [f"{rel} {control[rel][0]}/{control[rel][1]}" for rel in order]
    return "Nonsense-query control: " + ", ".join(parts)


def _unanswered_gold(live: list[Outcome]) -> list[str]:
    """The ids answered without a gold value per arm, then one quoted line per such answer."""
    missed = [r for r in live if r.outcome == ANSWERED and not r.answer_hit]

    def ids(config: str) -> str:
        return ", ".join(r.question_id for r in missed if r.config == config) or "none"

    def quote(r: Outcome) -> str:
        words = " ".join(r.answer[:ANSWER_EXCERPT_CHARS].split())
        return f"- {r.question_id} ({r.config}): {words[:QUOTE_CHARS]}"

    quotes = [quote(r) for r in missed]
    return [f"Answered without a gold value: kg_on {ids(ON)}; kg_off {ids(OFF)}.", *quotes]


def _header(
    retrieval: list[Outcome], live: list[Outcome], calls_used: int, meta: Mapping[str, object]
) -> list[str]:
    scope = OTHER_SCOPE if meta.get("split") == "dev" else HELD_OUT_SCOPE
    groups = len({r.question_id.rsplit(":", 1)[0] for r in retrieval})
    live_ids = meta.get("live_ids") or ()
    retried = [sum(r.attempts > 1 for r in rows) for rows in (retrieval, live)]
    lines = [
        "# KG question set: KG on vs KG off",
        "",
        f"Questions are about {scope}; the gold answer is any tail of the (company, "
        "relation) group. The retrieval-level run uses a stub LLM, so routes come from the "
        "keyword rules. The live run is end-to-end with the real LLM on a paced sample. "
        "KG off means the kg route is removed.",
        "",
    ]
    if meta.get("split") != "dev":
        lines += [SCOPE_TEST, ""]
    return lines + [
        f"- Date: {meta.get('date', '')}",
        f"- Questions: {meta.get('questions', len(retrieval) // 2)} in {groups} "
        "(company, relation) groups",
        f"- Split: {meta.get('split', '')}",
        f"- Live sample size: {meta.get('live_questions', len(live) // 2)}",
        f"- Live sample: {', '.join(live_ids) or 'none'}",
        f"- LLM calls used: {calls_used}",
        f"- Asks retried after a Qdrant timeout: retrieval {retried[0]}, live {retried[1]}",
        "",
    ]


def render(
    retrieval: list[Outcome], live: list[Outcome], calls_used: int, meta: Mapping[str, object]
) -> str:
    """The markdown report: per-relation tables and the two verdict lines."""
    ret, liv = summarize(retrieval), summarize(live)
    control = meta.get("control")
    lines = [
        *_header(retrieval, live, calls_used, meta),
        "## Retrieval level",
        "",
        *_table(ret, RETRIEVAL_HEADER, (("evidence_hit", True), ("kg_routed", False))),
        "",
        "### Per template (KG on)",
        "",
        *template_table(retrieval),
        "",
        *([_control_line(control), ""] if control else []),
        ROUTING_ONLY_NOTE,
        "",
        PAYS_LATE_NOTE,
        "",
        "## End to end (live LLM)",
        "",
        LIVE_NOTE,
        "",
        *_table(liv, LIVE_HEADER, (("answered", True), ("answer_hit", True))),
        "",
        *_unanswered_gold(live),
        "",
        _verdict("retrieval", ret, "evidence_hit", bool(retrieval)),
        "",
        _verdict("end-to-end", liv, "answer_hit", bool(live)),
        "",
        VERDICT_NOTE,
        "",
        ATLASKV_SECTION,
        "",
    ]
    return "\n".join(lines)


def outcome_line(level: str, outcome: Outcome) -> str:
    """One JSON object describing one ask, without a trailing newline.

    `citations` holds the cited ids and `citation_texts` their texts in the same order;
    `kg_facts` holds the 'head relation tail' text of every fact the lookup returned.
    """
    return json.dumps(
        {
            "level": level,
            "question_id": outcome.question_id,
            "relation": outcome.relation,
            "arm": outcome.config,
            "outcome": outcome.outcome,
            "route": list(outcome.route),
            "evidence_hit": outcome.evidence_hit,
            "answer_hit": outcome.answer_hit,
            "error": outcome.error,
            "attempts": outcome.attempts,
            "citations": list(outcome.citations),
            "kg_relations": list(outcome.kg_relations),
            "kg_facts": list(outcome.kg_facts),
            "citation_texts": list(outcome.citation_texts),
            "answer": outcome.answer,
        },
        ensure_ascii=False,
    )
