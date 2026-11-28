"""Shared formatting plus the outcome mix, targets and generated notes of results.md."""

from __future__ import annotations

import math
from collections.abc import Sequence

from evaluation.core.report import (
    ARM_BASELINE,
    ARM_SYSTEM,
    NAN,
    OUTCOMES,
    TARGET_NUMERIC_MATCH,
    TARGET_P95_S,
    p95_system_s,
)

NA = "n/a"
NO_ROWS = "No rows yet."
ANSWER_CHECK_WARNINGS = ("PRUNED", "UNVERIFIED")
KG_ROUTE = "kg"
NOT_FOUND = "not_found"


def rate(x: float) -> str:
    return NA if math.isnan(x) else f"{x:.3f}"


def ms(x: float) -> str:
    return NA if math.isnan(x) else f"{x:.0f}"


def diff(x: float) -> str:
    return NA if math.isnan(x) else f"{x:+.3f}"


def counts(hits: int, total: int) -> str:
    return f"{hits}/{total}"


def table(head: Sequence[str], rows: Sequence[Sequence[object]]) -> list[str]:
    """Markdown table lines; no rows gives the single line NO_ROWS."""
    if not rows:
        return [NO_ROWS, ""]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return [*lines, ""]


def section(title: str, body: Sequence[str]) -> list[str]:
    return [f"## {title}", "", *body]


def outcome_mix(summaries) -> list[str]:
    rows = [(s.kind, s.arm, s.n, *(getattr(s, o) for o in OUTCOMES)) for s in summaries]
    return section("Outcome mix", table(("kind", "arm", "n", *OUTCOMES), rows))


def targets(summaries, scored) -> list[str]:
    sys_tenk = next((s for s in summaries if s.kind == "tenk" and s.arm == ARM_SYSTEM), None)
    match = sys_tenk.numeric_match_rate if sys_tenk else NAN
    p95 = p95_system_s(scored) if any(s.arm == ARM_SYSTEM for s in scored) else NAN
    ok_match = not math.isnan(match) and match >= TARGET_NUMERIC_MATCH
    ok_p95 = not math.isnan(p95) and p95 <= TARGET_P95_S
    rows = [
        (
            f"System strict numeric match on 10-K rows >= {TARGET_NUMERIC_MATCH}",
            rate(match),
            "PASS" if ok_match else "FAIL",
        ),
        (
            f"System p95 latency (s, without 429 backoff) <= {TARGET_P95_S}",
            NA if math.isnan(p95) else f"{p95:.1f}",
            "PASS" if ok_p95 else "FAIL",
        ),
    ]
    return section("Targets", table(("target", "value", "result"), rows))


def _answer_check(scored) -> list[str]:
    acted = [
        s
        for s in scored
        if s.kind == "tenk" and s.arm == ARM_SYSTEM and set(s.warnings) & set(ANSWER_CHECK_WARNINGS)
    ]
    if not acted:
        return []
    ended = sum(1 for s in acted if s.outcome == NOT_FOUND)
    base = {s.id: s for s in scored if s.arm == ARM_BASELINE}
    paired = [base[s.id] for s in acted if s.id in base]
    line = (
        f"The answer check acted on {len(acted)} system 10-K rows ("
        f"{' or '.join(ANSWER_CHECK_WARNINGS)} warning); "
        f"{counts(ended, len(acted))} ended not found."
    )
    if paired:
        numeric = [s for s in paired if s.numeric_match is not None]
        hits = sum(1 for s in numeric if s.numeric_match)
        line += (
            f" On the same questions the baseline answered "
            f"{counts(sum(1 for s in paired if s.outcome == 'answered'), len(paired))} "
            f"and matched the gold number in {counts(hits, len(numeric))} of those with a "
            "numeric gold."
        )
    return [line]


def _wrong_ids(scored, arms: Sequence[str]) -> list[str]:
    out = []
    for arm in arms:
        ids = [s.id for s in scored if s.arm == arm and s.answered_wrong]
        out.append(f"Answered wrong, {arm}: {', '.join(ids) if ids else 'none'}.")
    return out


def _kg(scored) -> list[str]:
    rows = [s for s in scored if s.kind == "tenk" and s.arm == ARM_SYSTEM and KG_ROUTE in s.route]
    if not rows:
        return []
    numeric = [s for s in rows if s.numeric_match is not None]
    hits = sum(1 for s in numeric if s.numeric_match)
    return [
        f"{len(rows)} system 10-K rows were routed through the knowledge graph; strict numeric "
        f"match on those with a numeric gold: {counts(hits, len(numeric))}."
    ]


def notes(scored, arms: Sequence[str]) -> list[str]:
    lines = [
        *_answer_check(scored),
        *_wrong_ids(scored, arms),
        *_kg(scored),
        "p95 is numpy.percentile with linear interpolation over each group's rows; a p95 over "
        "15 rows falls between the two slowest asks, so read it as rough.",
    ]
    return section("Notes", [*[f"- {n}" for n in lines], ""])
