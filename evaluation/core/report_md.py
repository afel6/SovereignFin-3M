"""Markdown rendering of the benchmark results (results.md)."""

from __future__ import annotations

import math
from collections.abc import Sequence

from evaluation.core import questions as qmod
from evaluation.core.report import (
    ARM_BASELINE,
    ARM_SYSTEM,
    NAN,
    OUTCOMES,
    RATE_LIMITED,
    TARGET_NUMERIC_MATCH,
    TARGET_P95_S,
    bootstrap_numeric,
    p95_system_s,
)
from evaluation.core.runner import RETRY_ERRORS

NA = "n/a"
IMAGES = ("accuracy", "latency", "outcomes")


def _r(x: float) -> str:
    return NA if math.isnan(x) else f"{x:.3f}"


def _ms(x: float) -> str:
    return NA if math.isnan(x) else f"{x:.0f}"


def _table(head: Sequence[str], rows: Sequence[Sequence[object]]) -> list[str]:
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return [*lines, ""]


def _method(questions, runs, scored) -> list[str]:
    kinds = ", ".join(f"{k} {sum(1 for q in questions if q.kind == k)}" for k in qmod.KINDS)
    models = ", ".join(sorted({r["llm"] for r in runs})) or NA
    versions = ", ".join(sorted({r["code_version"] for r in runs})) or NA
    planned = len(questions) + sum(1 for q in questions if q.kind == "tenk")
    done = sum(1 for s in scored if s.error not in RETRY_ERRORS)
    limited = sum(1 for r in runs if r["error"] == RATE_LIMITED)
    return [
        "# Core benchmark: system vs dense baseline",
        "",
        "## Method",
        "",
        "- The system arm calls the answering graph in-process (`graph.answer`).",
        "- The baseline is dense-only top-5 retrieval plus one strong-model call, with no guard.",
        f"- Question seed {qmod.SEED}; questions: {len(questions)} ({kinds}).",
        f"- Models: {models}. Code versions: {versions}.",
        "- Latency excludes the harness's own pacing waits.",
        f"- Progress: {done} of {planned} planned asks have a result.",
        f"- Rows in runs.csv that ended rate_limited (asked again later): {limited}.",
        "",
    ]


def _tenk_tables(summaries) -> list[str]:
    head = (
        "arm",
        "n",
        "numeric n",
        "numeric match",
        "scale-blind",
        "cite present",
        "cite correct",
        "not found",
        "wrong",
        "wrong/numeric",
        "wrong/answered",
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
            _r(s.numeric_match_rate),
            _r(s.scale_blind_rate),
            _r(s.citation_present_rate),
            _r(s.citation_correct_rate),
            _r(s.not_found_rate),
            s.wrong_n,
            _r(s.wrong_rate_numeric),
            _r(s.wrong_rate_answered),
            _r(s.f1_text),
            _r(s.f1_all),
            _ms(s.p50_ms),
            _ms(s.p95_ms),
        )
        for s in summaries
        if s.kind == "tenk"
    ]
    return ["## 10-K questions", "", *_table(head, rows)]


def _boot_and_mix(b, summaries) -> list[str]:
    line = (
        f"Paired bootstrap of numeric match, system minus baseline: {b.diff:+.3f} "
        f"(95% CI {b.low:+.3f} to {b.high:+.3f}, n={b.n})."
        if b.n
        else f"Paired bootstrap of numeric match, system minus baseline: {NA} (no paired rows)."
    )
    mix = [(s.kind, s.arm, s.n, *(getattr(s, o) for o in OUTCOMES)) for s in summaries]
    return [line, "", "## Outcome mix", "", *_table(("kind", "arm", "n", *OUTCOMES), mix)]


def _system_only(summaries) -> list[str]:
    head = (
        "kind",
        "n",
        "numeric n",
        "numeric match",
        "cite correct",
        "not found",
        "p50 ms",
        "p95 ms",
    )
    rows = [
        (
            s.kind,
            s.n,
            s.numeric_n,
            _r(s.numeric_match_rate),
            _r(s.citation_correct_rate),
            _r(s.not_found_rate),
            _ms(s.p50_ms),
            _ms(s.p95_ms),
        )
        for s in summaries
        if s.arm == ARM_SYSTEM and s.kind != "tenk"
    ]
    return ["## System on database questions", "", *_table(head, rows)]


def _targets(summaries, scored) -> list[str]:
    sys_tenk = next((s for s in summaries if s.kind == "tenk" and s.arm == ARM_SYSTEM), None)
    match = sys_tenk.numeric_match_rate if sys_tenk else NAN
    p95 = p95_system_s(scored)
    ok_match = not math.isnan(match) and match >= TARGET_NUMERIC_MATCH
    ok_p95 = not math.isnan(p95) and p95 <= TARGET_P95_S
    rows = [
        (
            f"System numeric match on 10-K numeric rows >= {TARGET_NUMERIC_MATCH}",
            _r(match),
            "PASS" if ok_match else "FAIL",
        ),
        (
            f"System p95 latency (s, without 429 backoff) <= {TARGET_P95_S}",
            NA if math.isnan(p95) else f"{p95:.1f}",
            "PASS" if ok_p95 else "FAIL",
        ),
    ]
    return ["## Targets", "", *_table(("target", "value", "result"), rows)]


def _notes(summaries, b) -> list[str]:
    by = {(s.kind, s.arm): s for s in summaries if s.kind == "tenk"}
    sys_, base = by.get(("tenk", ARM_SYSTEM)), by.get(("tenk", ARM_BASELINE))
    notes = []
    if b.n:
        ci = "excludes" if b.low > 0 or b.high < 0 else "includes"
        if b.diff == 0:
            head = f"System numeric match equals the baseline ({_r(sys_.numeric_match_rate)})"
        else:
            word = "higher" if b.diff > 0 else "lower"
            head = f"System numeric match is {abs(b.diff):.3f} {word} than the baseline"
        notes.append(f"{head}; the 95% interval {ci} 0.")
    if sys_ and base:
        notes.append(
            f"Answered wrong: system {sys_.wrong_n}, baseline {base.wrong_n}. Not found "
            f"rate: system {_r(sys_.not_found_rate)}, baseline {_r(base.not_found_rate)}."
        )
        if sys_.wrong_rate_numeric < base.wrong_rate_numeric and (
            sys_.not_found_rate > base.not_found_rate
        ):
            notes.append("The system trades recall for fewer wrong numbers.")
    notes.append("The baseline does not run on sql and anomaly questions.")
    return ["## Notes", "", *[f"- {n}" for n in notes], ""]


def _reading(notes_text: str) -> list[str]:
    text = notes_text.strip()
    return ["## Reading the rows", "", text, ""] if text else []


def render(questions, runs, scored, summaries, notes_text: str = "") -> str:
    """Render results.md from the scored rows; notes_text (notes.md) goes after the notes."""
    boot = bootstrap_numeric(scored)
    parts = [
        *_method(questions, runs, scored),
        *_tenk_tables(summaries),
        *_boot_and_mix(boot, summaries),
        *_system_only(summaries),
        *_targets(summaries, scored),
        *_notes(summaries, boot),
        *_reading(notes_text),
        *[f"![{name}]({name}.png)\n" for name in IMAGES],
    ]
    return "\n".join(parts)
