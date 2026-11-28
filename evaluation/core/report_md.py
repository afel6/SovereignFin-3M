"""Markdown rendering of the benchmark results (results.md); every number is generated."""

from __future__ import annotations

from collections import Counter

from evaluation.core import metrics
from evaluation.core import questions as qmod
from evaluation.core.report import ARM_ORDER, ARM_SYSTEM, compare
from evaluation.core.report_notes import (
    NA,
    counts,
    diff,
    ms,
    notes,
    outcome_mix,
    rate,
    section,
    table,
    targets,
)
from evaluation.core.report_sets import database_section, two_source_section
from evaluation.core.runner import RETRY_ERRORS, arm_covers
from evaluation.core.scoring import read_int

IMAGES = ("accuracy", "latency", "outcomes")
TITLE = "# Core benchmark: system, ablations and dense baseline"
ARM_TEXT = {
    "system": "full system: hybrid search, company filter, planner, knowledge graph, answer check",
    "baseline": "dense search with no company filter, no planner, no knowledge graph, no "
    "answer check, one model call",
    "system_guard_off": "full system with the answer check off",
    "system_dense": "full system with dense search instead of hybrid search",
}
VERDICT_YES = "significant at the 95% level"
VERDICT_NO = "not significant"


def _planned(questions, arm: str) -> int:
    return sum(1 for q in questions if arm_covers(arm, q.kind))


def _method(questions, runs, scored) -> list[str]:
    kinds = ", ".join(f"{k} {sum(1 for q in questions if q.kind == k)}" for k in qmod.KINDS)
    models = ", ".join(sorted({m for r in runs for m in r["llm"].split("|") if m})) or NA
    versions = ", ".join(sorted({r["code_version"] for r in runs})) or NA
    starts = sorted(r["started_at"] for r in runs if r["started_at"])
    errors = Counter(s.error for s in scored if s.error)
    err_text = ", ".join(f"{k} {v}" for k, v in sorted(errors.items())) or "none"
    progress = [
        f"{arm} {sum(1 for s in scored if s.arm == arm and s.error not in RETRY_ERRORS)}"
        f"/{_planned(questions, arm)}"
        for arm in ARM_ORDER
    ]
    lines = [f"- {arm}: {text}." for arm, text in ARM_TEXT.items()]
    attempts = sum(read_int(r, "llm_attempts") for r in runs)
    limited = sum(read_int(r, "rate_limited_attempts") for r in runs)
    lines += [
        f"- Question seed {qmod.SEED}; questions: {len(questions)} ({kinds}).",
        f"- Models: {models}. Code versions: {versions}.",
        f"- Runs started {starts[0] if starts else NA} to {starts[-1] if starts else NA}.",
        f"- Model attempts: {attempts}, of which rate limited: {limited}.",
        f"- Asks that ended in an error (latest row per ask): {err_text}.",
        f"- Progress, done/planned per arm: {'; '.join(progress)}.",
        "- Latency excludes the harness's own pacing waits.",
    ]
    return [TITLE, "", *section("Method", [*lines, ""])]


def _tenk_table(summaries) -> list[str]:
    head = (
        "arm",
        "n",
        "numeric n",
        "numeric match",
        "lenient match",
        "scale-blind",
        "hedged",
        "cite present",
        "cite correct",
        "cite precision",
        "not found",
        "wrong",
        "F1 text",
        "F1 all",
        "p50 ms",
        "p95 ms",
    )
    rows = [
        (
            s.arm,
            s.n,
            s.numeric_n,
            rate(s.numeric_match_rate),
            rate(s.lenient_match_rate),
            rate(s.scale_blind_rate),
            counts(s.hedged_n, s.numeric_n),
            rate(s.citation_present_rate),
            rate(s.citation_correct_rate),
            rate(s.citation_precision),
            rate(s.not_found_rate),
            s.wrong_n,
            rate(s.f1_text),
            rate(s.f1_all),
            ms(s.p50_ms),
            ms(s.p95_ms),
        )
        for s in summaries
        if s.kind == "tenk"
    ]
    return section("10-K questions", table(head, rows))


def _cell(by, arm: str) -> str:
    s = by.get(arm)
    return f"{rate(s.numeric_match_rate)} / {rate(s.citation_correct_rate)}" if s else NA


def _factor(summaries) -> list[str]:
    by = {s.arm: s for s in summaries if s.kind == "tenk"}
    head = ("retrieval", "answer check on", "answer check off")
    rows = [
        ("hybrid search + company filter", _cell(by, "system"), _cell(by, "system_guard_off")),
        ("dense search + company filter", _cell(by, "system_dense"), "not run"),
        (f"dense RAG baseline ({ARM_TEXT['baseline']})", "-", _cell(by, "baseline")),
    ]
    body = ["Cells show numeric match / cite correct on 10-K questions.", ""]
    return section("Factors", [*body, *table(head, rows if by else [])])


def _comparison_row(c) -> tuple:
    b = c.boot
    excludes = b.low > 0 or b.high < 0
    return (
        f"{c.arm_a} minus {c.arm_b}",
        c.metric,
        diff(b.diff),
        f"{diff(b.low)} to {diff(b.high)}",
        b.n,
        f"{c.only_a} / {c.only_b}",
        rate(c.p_value),
        VERDICT_YES if excludes else VERDICT_NO,
    )


def _comparisons(scored) -> list[str]:
    head = (
        "comparison",
        "metric",
        "diff",
        "95% CI",
        "n",
        "only first right / only second right",
        "McNemar p",
        "verdict",
    )
    present = {s.arm for s in scored if s.kind == "tenk"}
    results = [
        compare(scored, ARM_SYSTEM, arm, metric)
        for arm in ARM_ORDER[1:]
        if arm in present and ARM_SYSTEM in present
        for metric in ("numeric_match", "citation_correct")
    ]
    rows = [_comparison_row(c) for c in results if c.boot.n]
    return section("Paired comparisons on 10-K questions", table(head, rows))


def _identifier_rows(questions) -> list[str]:
    rows = [
        (q.id, q.gold_answer, f"{q.gold_number:g}")
        for q in questions
        if q.kind == "tenk"
        and q.gold_number is not None
        and qmod.gold_number(q.gold_answer) is None
    ]
    if not rows:
        return []
    intro = (
        f"{len(rows)} 10-K gold answers name an identifier (a page, a season) rather than a "
        "quantity, so they are scored as text and have no strict numeric gold. Their gold answer "
        "and the number the earlier scoring took from it:"
    )
    return [intro, "", *table(("id", "gold answer", "earlier number"), rows)]


def _hedged_rows(scored) -> list[str]:
    out = []
    for arm in ARM_ORDER:
        ids = [s.id for s in scored if s.arm == arm and s.hedged]
        if ids:
            out.append(f"- {arm}: hedged rows {len(ids)} ({', '.join(ids)}).")
    if not out:
        return ["No answer was scored as hedged.", ""]
    intro = (
        "An answer that quotes the gold number next to another figure and hedges is not a match:"
    )
    return [intro, "", *out, ""]


def _scoring(questions, scored, summaries) -> list[str]:
    tol = f"{metrics.NUMERIC_TOLERANCE:.0%}"
    rules = (
        f"Strict match: the 10-K gold number must appear in the answer within {tol} and the "
        "answer must not hedge; a number inside a date or a code (an invoice number, a form "
        "name) does not count. Citation correct: the answer cites at least one gold id; cite "
        "precision is cited gold ids over all cited ids."
    )
    lenient = [f"{s.arm} {rate(s.lenient_match_rate)}" for s in summaries if s.kind == "tenk"]
    lenient_line = (
        "Lenient match accepts any number within the same tolerance of the stored gold, keeps "
        f"identifier golds and allows hedges: {'; '.join(lenient) if lenient else NA}."
    )
    body = [rules, "", lenient_line, "", *_identifier_rows(questions), *_hedged_rows(scored)]
    return section("Scoring rules and changed rows", body)


def render(questions, runs, scored, summaries) -> str:
    """Render results.md from the scored rows."""
    parts = [
        *_method(questions, runs, scored),
        *_tenk_table(summaries),
        *_factor(summaries),
        *_comparisons(scored),
        *_scoring(questions, scored, summaries),
        *two_source_section(questions, scored),
        *database_section(questions, scored, summaries),
        *outcome_mix(summaries),
        *targets(summaries, scored),
        *notes(scored, [a for a in ARM_ORDER if any(s.arm == a for s in scored)]),
        *section("Images", [f"![{name}]({name}.png)\n" for name in IMAGES]),
    ]
    return "\n".join(parts)
