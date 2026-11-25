"""Summaries and the markdown report of the knowledge-graph question set."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from evaluation.kg.harness import ANSWERED, CONFIGS, Outcome
from evaluation.kg.questions import TEMPLATES

ON, OFF = CONFIGS
ALL = "all"
Summary = dict[tuple[str, str], dict[str, float]]


def _rate(part: int, whole: int) -> float:
    return part / whole if whole else 0.0


def _stats(rows: list[Outcome]) -> dict[str, float]:
    n = len(rows)
    return {
        "n": n,
        "evidence_hit": _rate(sum(r.evidence_hit for r in rows), n),
        "answer_hit": _rate(sum(r.answer_hit for r in rows), n),
        "answered": _rate(sum(r.outcome == ANSWERED for r in rows), n),
        "kg_routed": _rate(sum("kg" in r.route for r in rows), n),
        "errors": sum(r.error is not None for r in rows),
    }


def summarize(outcomes: Iterable[Outcome]) -> Summary:
    """Statistics per (relation, config) and per (all, config)."""
    rows = list(outcomes)
    keys = {(r.relation, r.config) for r in rows} | {(ALL, config) for config in CONFIGS}
    return {
        key: _stats([r for r in rows if key[1] == r.config and key[0] in (ALL, r.relation)])
        for key in sorted(keys)
    }


def _pct(value: float) -> str:
    return f"{value:.1%}"


def _table(summary: Summary, header: str, columns: tuple[tuple[str, bool], ...]) -> list[str]:
    lines = [header, "|" + "---|" * (header.count("|") - 1)]
    for relation in [*TEMPLATES, ALL]:
        on, off = summary.get((relation, ON)), summary.get((relation, OFF))
        if not on or not off or not on["n"]:
            continue
        cells = [relation, str(int(on["n"]))]
        for name, both in columns:
            cells += [_pct(on[name]), _pct(off[name])] if both else [_pct(on[name])]
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def _verdict(label: str, summary: Summary, metric: str, ran: bool) -> str:
    if not ran:
        return f"KG on beats KG off ({label}): not run"
    on, off = summary[(ALL, ON)][metric], summary[(ALL, OFF)][metric]
    answer = "yes" if on > off else "no"
    return f"KG on beats KG off ({label}): {answer} ({_pct(on)} vs {_pct(off)})"


ATLASKV_SECTION = (
    "AtlasKV (optional, Colab): notebooks/atlaskv_colab.ipynb runs it on a T4 (steps in "
    "atlas_kv/README.md). Its exact match and ROUGE-L against the KG-in-context baseline are "
    "recorded in evaluation/kg/atlaskv_results.md once run, reported either way; until then it "
    "has not been run."
)
HELD_OUT_SCOPE = "held-out companies"
OTHER_SCOPE = "companies that are not held out"


def _header(
    retrieval: list[Outcome], live: list[Outcome], calls_used: int, meta: Mapping[str, object]
) -> list[str]:
    scope = OTHER_SCOPE if meta.get("split") == "dev" else HELD_OUT_SCOPE
    return [
        "# KG question set: KG on vs KG off",
        "",
        f"Questions are about {scope}; the gold answer is any tail of the (company, "
        "relation) group. The retrieval-level run uses a stub LLM, so routes come from the "
        "keyword rules. The live run is end-to-end with the real LLM on a paced sample. "
        "KG off means the kg route is removed.",
        "",
        f"- Date: {meta.get('date', '')}",
        f"- Questions: {meta.get('questions', len(retrieval) // 2)}",
        f"- Split: {meta.get('split', '')}",
        f"- Live sample size: {meta.get('live_questions', len(live) // 2)}",
        f"- LLM calls used: {calls_used}",
        "",
    ]


def render(
    retrieval: list[Outcome], live: list[Outcome], calls_used: int, meta: Mapping[str, object]
) -> str:
    """The markdown report: per-relation tables and the two verdict lines."""
    ret, liv = summarize(retrieval), summarize(live)
    lines = [
        *_header(retrieval, live, calls_used, meta),
        "## Retrieval level",
        "",
        *_table(
            ret,
            "| Relation | n | Evidence hit on | Evidence hit off | KG routed on |",
            (("evidence_hit", True), ("kg_routed", False)),
        ),
        "",
        "## End to end (live LLM)",
        "",
        *_table(
            liv,
            "| Relation | n | Answered on | Answered off | Answer hit on | Answer hit off |",
            (("answered", True), ("answer_hit", True)),
        ),
        "",
        _verdict("retrieval", ret, "evidence_hit", bool(retrieval)),
        "",
        _verdict("end-to-end", liv, "answer_hit", bool(live)),
        "",
        'Note: pays_late_to questions that say "pay late" go to the late_payments SQL query '
        "in both configs, so that row is confounded.",
        "",
        ATLASKV_SECTION,
        "",
    ]
    return "\n".join(lines)
