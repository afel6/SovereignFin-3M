"""Summaries and the markdown report of the knowledge-graph question set."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Iterable, Mapping

from evaluation.kg.harness import ANSWERED, CONFIGS, Outcome
from evaluation.kg.questions import TEMPLATES
from evaluation.kg.report_sections import (
    changes_section,
    header_lines,
    reach_note,
    scoring_paragraph,
    sector_table,
)
from evaluation.kg.report_tables import ALL, ALL_BUT_LATE, OFF, ON, count_cell, template_table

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


def _rate(part: int, whole: int) -> float:
    return part / whole if whole else 0.0


def _stats(rows: list[Outcome]) -> dict[str, float]:
    n = len(rows)
    counts = {
        "evidence_hit": sum(r.evidence_hit for r in rows),
        "answer_hit": sum(r.answer_hit for r in rows),
        "lenient_evidence_hit": sum(r.lenient_evidence_hit for r in rows),
        "lenient_answer_hit": sum(r.lenient_answer_hit for r in rows),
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
                [count_cell(on, name), count_cell(off, name)] if both else [count_cell(on, name)]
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
    return [
        f"Answered without a gold value from a cited answering record: kg_on {ids(ON)}; "
        f"kg_off {ids(OFF)}.",
        *quotes,
    ]


def render(retrieval: list[Outcome], live: list[Outcome], run: Mapping[str, object]) -> str:
    """The markdown report: per-relation tables and the two verdict lines.

    `run` is the run file: its "retrieval" and "live" sections give the dates, code versions,
    split, question count, nonsense-query control and LLM calls used.
    """
    ret, liv = summarize(retrieval), summarize(live)
    control = (run.get("retrieval") or {}).get("control")
    lines = [
        *header_lines(retrieval, live, run, SCOPE_TEST),
        scoring_paragraph(),
        "",
        "## Retrieval level",
        "",
        *_table(ret, RETRIEVAL_HEADER, (("evidence_hit", True), ("kg_routed", False))),
        "",
        "### Per template (KG on)",
        "",
        *template_table(retrieval),
        "",
        *([_control_line(control), ""] if control else []),
        reach_note(retrieval),
        "",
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
        *sector_table(ret, liv),
        *_unanswered_gold(live),
        "",
        _verdict("retrieval", ret, "evidence_hit", bool(retrieval)),
        "",
        _verdict("end-to-end", liv, "answer_hit", bool(live)),
        "",
        VERDICT_NOTE,
        "",
        *changes_section(retrieval, live),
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
            "question": outcome.question,
            "head": outcome.head,
            "ticker": outcome.ticker,
            "gold": list(outcome.gold),
            "latency_ms": outcome.latency_ms,
            "citation_sources": list(outcome.citation_sources),
            "citation_tickers": list(outcome.citation_tickers),
            "evidence": [dataclasses.asdict(record) for record in outcome.evidence],
            "lenient_evidence_hit": outcome.lenient_evidence_hit,
            "lenient_answer_hit": outcome.lenient_answer_hit,
            "previous": None if outcome.previous is None else dict(outcome.previous),
        },
        ensure_ascii=False,
    )
