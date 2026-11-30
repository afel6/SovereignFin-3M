"""Two-source and database sections of results.md."""

from __future__ import annotations

from evaluation.core import metrics
from evaluation.core.questions import ANOMALY_KINDS
from evaluation.core.report import ARM_BASELINE, ARM_SYSTEM, summarize_two_source
from evaluation.core.report_notes import NO_ROWS, counts, ms, rate, section, table
from evaluation.core.sets import HELDOUT_EXCLUDED

BASELINE_SENTENCE = (
    "The dense baseline searches 10-K passages only and has no route to the ERP database: "
    "its ERP part can be right only by chance, so its two-source score is a floor for "
    "single-source retrieval, not a competitor."
)
IN_SAMPLE_NOTE = (
    "The 15 SQL and 15 anomaly questions of questions.csv are the questions the routing rules "
    "were written on; the anomaly routing and answer change was made after the first run missed "
    "5 of these 15: their scores are in-sample."
)
LIST_ROWS_QUOTED = 5
DATABASE_KINDS = ("sql", "anomaly", "heldout_sql", "heldout_anomaly")
IN_SAMPLE_KINDS = ("sql", "anomaly")
HELDOUT_KINDS = ("heldout_sql", "heldout_anomaly")


def _ci(hits: int, n: int) -> str:
    low, high = metrics.wilson(hits, n)
    return f"{counts(hits, n)} (95% CI {rate(low)} to {rate(high)})"


def _alone_vs_inside(questions, scored) -> list[str]:
    out = []
    for arm in (ARM_SYSTEM, ARM_BASELINE):
        by_id = {s.id: s for s in scored if s.arm == arm}
        pairs = [
            (by_id[q.source], by_id[q.id])
            for q in questions
            if q.kind == "two_source" and q.source in by_id and q.id in by_id
        ]
        if pairs:
            alone = sum(1 for a, _ in pairs if a.numeric_match)
            inside = sum(1 for _, b in pairs if b.numeric_match)
            out.append(
                f"- {arm}: the 10-K part alone (core question) {counts(alone, len(pairs))}; "
                f"the same part inside the two-source question {counts(inside, len(pairs))}."
            )
    if not out:
        return []
    return [
        "The 10-K part alone against the 10-K part inside the two-source question:",
        "",
        *out,
        "",
    ]


def two_source_section(questions, scored) -> list[str]:
    head = (
        "arm",
        "n",
        "10-K part right",
        "10-K part cited",
        "ERP part right",
        "ERP part cited",
        "both right",
        "both right and cited",
        "p50 ms",
        "p95 ms",
    )
    summaries = summarize_two_source(scored)
    rows = [
        (
            t.arm,
            t.n,
            counts(t.part_a_right, t.n),
            counts(t.part_a_cited, t.n),
            counts(t.part_b_right, t.n),
            counts(t.part_b_cited, t.n),
            counts(t.both_right, t.n),
            _ci(t.overall, t.n),
            ms(t.p50_ms),
            ms(t.p95_ms),
        )
        for t in summaries
    ]
    body = table(head, rows)
    if any(t.arm == ARM_BASELINE for t in summaries):
        body += [BASELINE_SENTENCE, ""]
    return section("Two-source questions", [*body, *_alone_vs_inside(questions, scored)])


def _db_row(kind, summary, scored) -> tuple:
    rows = [s for s in scored if s.kind == kind and s.arm == ARM_SYSTEM]
    cited = sum(1 for s in rows if s.citation_correct)
    return (
        kind,
        summary.n,
        summary.numeric_n,
        rate(summary.numeric_match_rate),
        _ci(cited, summary.n),
        summary.list_n,
        rate(summary.list_precision),
        rate(summary.list_recall),
        counts(summary.total_correct_n, summary.list_n),
        ms(summary.p50_ms),
        ms(summary.p95_ms),
    )


def _list_bound(questions, scored) -> list[str]:
    gold_total = {q.id: len(q.gold_ids) for q in questions}
    totals = [
        gold_total[s.id]
        for s in scored
        if s.arm == ARM_SYSTEM and s.list_recall is not None and gold_total.get(s.id)
    ]
    if not totals:
        return []
    bound = sum(min(LIST_ROWS_QUOTED, t) / t for t in totals) / len(totals)
    return [
        f"The answer quotes at most {LIST_ROWS_QUOTED} rows of a list and the rest are in the "
        f"chart, so the list recall cannot exceed the mean of min({LIST_ROWS_QUOTED}, total) / "
        f"total over the {len(totals)} list rows: {rate(bound)}."
    ]


def _tie_note(questions) -> list[str]:
    sizes = [len(q.gold_ids) for q in questions if q.kind in ANOMALY_KINDS and q.gold_ids]
    if not sizes:
        return []
    return [
        "Anomaly gold is every transaction tied at the company's top anomaly score; ties "
        f"hold {min(sizes)}-{max(sizes)} transactions per question, and citing any one counts."
    ]


def _heldout_note(questions) -> list[str]:
    tickers = sorted({q.ticker for q in questions if q.kind in HELDOUT_KINDS})
    if not tickers:
        return []
    return [
        f"Held-out questions cover {len(tickers)} companies: {', '.join(tickers)}. "
        "Companies left out because they are named in the answering code, its tests, the "
        "knowledge-graph evaluation, the recorded replies or the first database questions: "
        f"{', '.join(HELDOUT_EXCLUDED)}. "
        "The held-out wordings were written without access to the routing rules or prompts."
    ]


def database_section(questions, scored, summaries) -> list[str]:
    head = (
        "kind",
        "n",
        "numeric n",
        "numeric match",
        "cite correct",
        "list n",
        "list precision",
        "list recall",
        "total correct",
        "p50 ms",
        "p95 ms",
    )
    by = {(s.kind, s.arm): s for s in summaries}
    rows = [
        _db_row(k, by[(k, ARM_SYSTEM)], scored) for k in DATABASE_KINDS if (k, ARM_SYSTEM) in by
    ]
    notes = []
    if not any(kind in HELDOUT_KINDS for kind, _ in by) and not any(
        q.kind in HELDOUT_KINDS for q in questions
    ):
        notes.append(f"Held-out questions: {NO_ROWS}")
    if any(q.kind in IN_SAMPLE_KINDS for q in questions):
        notes.append(IN_SAMPLE_NOTE)
    notes += [*_heldout_note(questions), *_list_bound(questions, scored), *_tie_note(questions)]
    body = table(head, rows)
    return section("Database questions (system)", [*body, *[f"- {n}" for n in notes], ""])
