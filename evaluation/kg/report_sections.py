"""The header, the scoring paragraph, the reach note, the sector table and the changes section
of the knowledge-graph report."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping

from evaluation.kg import scoring
from evaluation.kg.harness import ANSWERED, Outcome
from evaluation.kg.outcome_io import LIVE, RETRIEVAL
from evaluation.kg.questions import gold_found
from evaluation.kg.report_tables import ALL, ALL_BUT_LATE, NONE_CELL, OFF, ON, count_cell

DEV = "dev"
NOT_RECORDED = "not recorded"
EVIDENCE_HIT = "evidence_hit"
ANSWER_HIT = "answer_hit"

HELD_OUT_INTRO = (
    "Questions are about the {n} companies held out from KG2KV training. That hold-out "
    "matters only for AtlasKV training, which has not been run: the KG lookup indexes every "
    "company's triples, so for this on/off comparison the questions are not about unseen "
    "data. The gold answer is any tail of the (company, relation) group. The retrieval-level "
    "run uses a stub LLM, so routes come from the keyword rules. The live run is end-to-end "
    "with the real LLM on a paced sample. KG off means the kg route is removed."
)
DEV_INTRO = (
    "Questions are about companies that are not held out; the gold answer is any tail of the "
    "(company, relation) group. The retrieval-level run uses a stub LLM, so routes come from "
    "the keyword rules. The live run is end-to-end with the real LLM on a paced sample. "
    "KG off means the kg route is removed."
)
SPLIT_TEST = (
    "test (the companies held out from KG2KV training; relevant to AtlasKV only, see above)"
)
CODE_NOTE = "commit ids name commits of the development history, which are not on GitHub"
LIVE_EVIDENCE_NOTE = (
    "- Live evidence: these live lines keep every KG fact but only the cited SQL rows and "
    "10-K passages (that run stored no other evidence)."
)
SECTOR_HEADER = "| Row | n | Strict on | Lenient on | Strict off | Lenient off |"
SECTOR_TITLE = "### Sector answers: strict GICS label and lenient sector match"
SECTOR_NOTE = (
    "Strict is the GICS label and is the headline. Lenient also accepts an industry word of "
    "that sector when the same word occurs in the answer and in a cited answering record (at "
    "the evidence level: in an answering record). The word map is SECTOR_WORDS in "
    "evaluation/kg/scoring.py, written after reading the answers. The two columns are never "
    "merged."
)
CHANGES_TITLE = "## Changes since the previous run"
CHANGES_HEADER = "| Level | Question | Arm | Hit before | Hit now | Cause |"
CHANGES_NOTE = (
    "Route: the sources the router chose differ from the earlier run. Asked-relation filter: "
    "the facts the lookup returned are now all of the relation the question asks about, where "
    "the earlier run also returned facts of other relations; the lookup ranks only facts of "
    "the relation it reads from the wording (atlas_kv.api.asked_relations), so another "
    "relation's facts no longer take the places of the asked one. KG facts: the relations of "
    "the facts the lookup returned differ in another way. Outcome: the outcome differs. Source "
    "rule: the earlier run counted a gold value found anywhere in the evidence (retrieval) or "
    "in the answer (live); the current rule needs it in a record that answers the asked "
    "relation. Unexplained: none of these applies."
)
ROUTE, ASKED_FILTER, KG_FACTS, OUTCOME, SOURCE_RULE = (
    "route",
    "asked-relation filter",
    "KG facts",
    "outcome",
    "source rule",
)
CAUSE_KINDS = (ROUTE, ASKED_FILTER, KG_FACTS, OUTCOME, SOURCE_RULE)
UNEXPLAINED = "unexplained"
SAME_HIT_LINE = "Asks with the same hit whose route, KG facts or outcome changed: {n}"


def _heads(retrieval: list[Outcome]) -> int:
    """Distinct companies: each line's head, else the middle part of its question id."""
    return len(
        {r.head or "".join(r.question_id.split(":")[1:2]) or r.question_id for r in retrieval}
    )


def _level_when(section: Mapping[str, object] | None) -> str:
    if not section:
        return NOT_RECORDED
    date, start, end = (section.get(k, "") for k in ("date", "started", "ended"))
    return f"{date} ({start} to {end} UTC)"


def _level_code(section: Mapping[str, object] | None) -> str:
    return str(section.get("code_version", "unknown")) if section else NOT_RECORDED


def _meta_lines(
    retrieval: list[Outcome], live: list[Outcome], run: Mapping[str, object]
) -> list[str]:
    ret = run.get(RETRIEVAL) or {}
    liv = run.get(LIVE)
    groups = len({r.question_id.rsplit(":", 1)[0] for r in retrieval})
    ids = list(dict.fromkeys(r.question_id for r in live))
    retried = [sum(r.attempts > 1 for r in rows) for rows in (retrieval, live)]
    split = ret.get("split")
    lines = [
        f"- Date: retrieval level {_level_when(ret)}; live level "
        + (_level_when(liv) if liv else "not run"),
        f"- Code: retrieval level {_level_code(ret)}; live level "
        + (_level_code(liv) if liv else "not run")
        + f" ({CODE_NOTE})",
        f"- Questions: {ret.get('questions', len(retrieval) // 2)} in {groups} "
        "(company, relation) groups",
        f"- Split: {DEV if split == DEV else SPLIT_TEST}",
        f"- Live sample size: {len(live) // 2}",
        f"- Live sample: {', '.join(ids) or 'none'}",
        f"- LLM calls used: {(liv or {}).get('calls_used', 0)} (live level)",
        f"- Asks retried after a Qdrant timeout: retrieval {retried[0]}, live {retried[1]}",
    ]
    if liv and liv.get("all_evidence") is False:
        lines.append(LIVE_EVIDENCE_NOTE)
    missing = sum(r.latency_ms is None for r in live)
    if missing:
        lines.append(f"- Latency: not recorded for {missing} of {len(live)} live asks.")
    return lines


def header_lines(
    retrieval: list[Outcome], live: list[Outcome], run: Mapping[str, object], scope_test: str
) -> list[str]:
    """The title, the intro, the scope paragraph of a test split and the meta lines."""
    dev = (run.get(RETRIEVAL) or {}).get("split") == DEV
    intro = DEV_INTRO if dev else HELD_OUT_INTRO.format(n=_heads(retrieval))
    lines = ["# KG question set: KG on vs KG off", "", intro, ""]
    if not dev:
        lines += [scope_test, ""]
    return [*lines, *_meta_lines(retrieval, live, run), ""]


def scoring_paragraph() -> str:
    """The fixed text that says when an ask counts as a hit."""
    queries = "; ".join(
        f"{relation}: {' or '.join(names) if names else 'none'}"
        for relation, names in scoring.SQL_ANSWERS.items()
    )
    return (
        "Scoring: a hit counts only when the gold value comes from a record that answers the "
        "asked relation for the asked company. A KG fact answers when its text starts with "
        '"<company> <relation> " (the value is looked for after that prefix). A SQL row '
        "answers when it comes from a query listed for that relation and its ticker is the "
        f"asked company's; the queries per relation are {queries}. A 10-K passage answers "
        "only for operates_in_sector, and only for the asked company's ticker. Evidence hit: "
        "a gold value occurs in the answering part of any record the tools returned. Answer "
        "hit: the ask was answered, a gold value occurs in the answer, and it occurs in the "
        "answering part of a record the answer cites. An errored ask is never a hit."
    )


def reach_note(retrieval: list[Outcome]) -> str:
    """How many routed kg_on asks found a gold value."""
    routed = [r for r in retrieval if r.config == ON and "kg" in r.route]
    found = sum(r.evidence_hit for r in routed)
    return (
        f"Of the {len(routed)} kg_on asks routed to the KG, {found} found a gold value. The "
        "lookup ranks only facts of the relation the question asks about, so a routed ask "
        "finds one whenever the company has a fact of that relation: evidence hit on measures "
        "reach through the KG route, not ranking."
    )


def _sector_row(
    label: str, key: str, stats: Mapping[tuple[str, str], Mapping[str, float]], flag: str
) -> str | None:
    on, off = stats.get((key, ON)), stats.get((key, OFF))
    if not on or not off or not on["n"]:
        return None
    cells = [count_cell(on, flag), count_cell(on, "lenient_" + flag)]
    cells += [count_cell(off, flag), count_cell(off, "lenient_" + flag)]
    return "| " + " | ".join([label, str(int(on["n"])), *cells]) + " |"


def sector_table(
    retrieval_summary: Mapping[tuple[str, str], Mapping[str, float]],
    live_summary: Mapping[tuple[str, str], Mapping[str, float]],
) -> list[str]:
    """Strict and lenient counts for the sector relation and the live totals; [] without rows."""
    wanted = (
        (RETRIEVAL, scoring.SECTOR, retrieval_summary, EVIDENCE_HIT),
        (LIVE, scoring.SECTOR, live_summary, ANSWER_HIT),
        (LIVE, ALL, live_summary, ANSWER_HIT),
        (LIVE, ALL_BUT_LATE, live_summary, ANSWER_HIT),
    )
    rows = [_sector_row(f"{level}: {key}", key, stats, flag) for level, key, stats, flag in wanted]
    kept = [row for row in rows if row]
    if not kept:
        return []
    rule = "|" + "---|" * (SECTOR_HEADER.count("|") - 1)
    return [SECTOR_TITLE, "", SECTOR_HEADER, rule, *kept, "", SECTOR_NOTE, ""]


def _hit(level: str, row: Outcome) -> bool:
    return row.answer_hit if level == LIVE else row.evidence_hit


def _facts(relations: list[str]) -> str:
    counts = Counter(relations)
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return ", ".join(f"{name} x{n}" for name, n in ordered) or NONE_CELL


def _routes(route: list[str]) -> str:
    return "+".join(route) or NONE_CELL


def _old_rule_holds(level: str, row: Outcome) -> bool:
    if level == LIVE:
        return row.outcome == ANSWERED and gold_found(row.gold, row.answer)
    return gold_found(row.gold, " ".join(r.text for r in row.evidence))


def _changed_records(row: Outcome, before: Mapping[str, object]) -> tuple[str, str] | None:
    """The first of route, KG facts and outcome that differs from the earlier run, or None."""
    old_route, old_rel = list(before.get("route") or []), list(before.get("kg_relations") or [])
    if old_route != list(row.route):
        return ROUTE, f"route {_routes(old_route)} -> {_routes(list(row.route))}"
    now_rel = set(row.kg_relations)
    if set(old_rel) != now_rel:
        facts = f"KG facts {_facts(old_rel)} -> {_facts(list(row.kg_relations))}"
        if now_rel == {row.relation} and set(old_rel) - now_rel:
            return ASKED_FILTER, f"{ASKED_FILTER}: {facts}"
        return KG_FACTS, facts
    if before.get("outcome") != row.outcome:
        return OUTCOME, f"outcome {before.get('outcome')} -> {row.outcome}"
    return None


def _cause(level: str, row: Outcome, before: Mapping[str, object]) -> tuple[str, str]:
    found = _changed_records(row, before)
    if found:
        return found
    if _was(level, before) and _old_rule_holds(level, row):
        return SOURCE_RULE, SOURCE_RULE
    return UNEXPLAINED, UNEXPLAINED


def _was(level: str, before: Mapping[str, object]) -> bool:
    return bool(before.get(ANSWER_HIT if level == LIVE else EVIDENCE_HIT))


def _changed(
    levelled: list[tuple[str, Outcome]],
) -> list[tuple[str, Outcome, bool, tuple[str, str]]]:
    found = []
    for level, row in levelled:
        before = row.previous
        if before is not None and _was(level, before) != _hit(level, row):
            found.append((level, row, _was(level, before), _cause(level, row, before)))
    return found


def _yes(flag: bool) -> str:
    return "yes" if flag else "no"


def _moves(changed: list[tuple[str, Outcome, bool, tuple[str, str]]], level: str, arm: str) -> str:
    """Gains and losses of one level and arm per cause, e.g. " (+8 route, -1 source rule)"."""
    moves = Counter(
        (cause[0], 1 if _hit(lv, row) else -1)
        for lv, row, _, cause in changed
        if lv == level and row.config == arm
    )
    order = [*CAUSE_KINDS, UNEXPLAINED]
    ranked = sorted(moves.items(), key=lambda item: (order.index(item[0][0]), -item[0][1]))
    parts = [f"{sign * n:+d} {kind}" for (kind, sign), n in ranked]
    return f" ({', '.join(parts)})" if parts else ""


def _arm_lines(
    levelled: list[tuple[str, Outcome]], changed: list[tuple[str, Outcome, bool, tuple[str, str]]]
) -> list[str]:
    """Per level and arm: hits before and now over the asks the earlier run has, with causes."""
    lines = []
    for level in (RETRIEVAL, LIVE):
        for arm in (ON, OFF):
            rows = [r for lv, r in levelled if lv == level and r.config == arm and r.previous]
            if rows:
                was = sum(_was(level, r.previous or {}) for r in rows)
                now = sum(_hit(level, r) for r in rows)
                counts = f"{was}/{len(rows)} before, {now}/{len(rows)} now"
                lines.append(f"- {level} {arm}: {counts}{_moves(changed, level, arm)}")
    return lines


def _same_hit_line(levelled: list[tuple[str, Outcome]]) -> str:
    """How many asks kept their hit although their route, KG facts or outcome changed."""
    kinds: Counter[str] = Counter()
    for level, row in levelled:
        if row.previous is None or _was(level, row.previous) != _hit(level, row):
            continue
        found = _changed_records(row, row.previous)
        if found:
            kinds[found[0]] += 1
    text = SAME_HIT_LINE.format(n=sum(kinds.values()))
    parts = [f"{kinds[kind]} {kind}" for kind in CAUSE_KINDS if kinds[kind]]
    return text + (f" ({', '.join(parts)})" if parts else "")


def changes_section(retrieval: list[Outcome], live: list[Outcome]) -> list[str]:
    """The asks whose hit differs from the previous run, with the cause; [] when none has one."""
    levelled = [(RETRIEVAL, r) for r in retrieval] + [(LIVE, r) for r in live]
    if not any(row.previous is not None for _, row in levelled):
        return []
    changed = _changed(levelled)
    kinds = Counter(cause[0] for *_, cause in changed)
    parts = [f"{kinds[kind]} by {kind}" for kind in CAUSE_KINDS]
    intro = f"{len(changed)} asks changed: {', '.join(parts)}, {kinds[UNEXPLAINED]} unexplained."
    lines = [CHANGES_TITLE, "", intro, "", *_arm_lines(levelled, changed), ""]
    lines += [_same_hit_line(levelled), ""]
    if changed:
        rule = "|" + "---|" * (CHANGES_HEADER.count("|") - 1)
        lines += [CHANGES_HEADER, rule]
        for level, row, was, cause in changed:
            cells = [
                level,
                row.question_id,
                row.config,
                _yes(was),
                _yes(_hit(level, row)),
                cause[1],
            ]
            lines.append("| " + " | ".join(cells) + " |")
        lines.append("")
    return [*lines, CHANGES_NOTE, ""]
