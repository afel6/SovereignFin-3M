"""Summaries and the markdown verdict lines."""

import dataclasses
import json

from evaluation.kg import outcome_io
from evaluation.kg.harness import Outcome
from evaluation.kg.report import ROUTING_ONLY_NOTE, outcome_line, render, summarize
from evaluation.kg.report_sections import _heads
from evaluation.kg.scoring import Record
from evaluation.kg.tests.kg_fakes import OUTCOME_KEYS

ON_YES = "KG on beats KG off (retrieval): yes"
ON_NO = "KG on beats KG off (retrieval): no"
RETRIEVAL_HEADER = (
    "| Relation | n | Evidence hit on | Evidence hit off | KG routed on | Errors on | Errors off |"
)
LIVE_HEADER = (
    "| Relation | n | Answered on | Answered off | Answer hit on | Answer hit off "
    "| Errors on | Errors off |"
)
TEMPLATE_HEADER = (
    "| Relation | Template | Question | n | Routes | Gold in evidence | Ranking misses "
    "| Routing misses | Relations returned on ranking misses |"
)


def outcome(
    relation,
    config,
    evidence=False,
    answer=False,
    route=("rag",),
    error=None,
    kind="answered",
    *,
    qid="supplied_by:TST:0",
    attempts=1,
    citations=(),
    kg_relations=(),
    answer_text="",
    citation_texts=(),
    kg_facts=(),
):
    return Outcome(
        qid,
        relation,
        config,
        kind,
        route,
        evidence,
        answer,
        error,
        citations=citations,
        answer=answer_text,
        kg_relations=kg_relations,
        attempts=attempts,
        citation_texts=citation_texts,
        kg_facts=kg_facts,
    )


def errored(relation, config, **kwargs):
    return outcome(relation, config, route=(), error="RetrievalError", kind="error", **kwargs)


def table_rows(text, header):
    lines = text.splitlines()
    rows = []
    for line in lines[lines.index(header) + 2 :]:
        if not line.startswith("|"):
            break
        rows.append(line)
    return rows


def test_summarize_gives_rates_per_relation_config_and_overall() -> None:
    """Fails if a rate, count or error total differs per (relation, config) or overall."""
    rows = [
        outcome("supplied_by", "kg_on", True, True, ("rag", "kg")),
        outcome("supplied_by", "kg_on", False, False, ("rag",)),
        outcome("supplied_by", "kg_off", False),
        outcome("operates_in_sector", "kg_on", True, False, ("rag", "kg"), kind="not_found"),
        outcome("operates_in_sector", "kg_off", False, error="RetrievalError", kind="error"),
    ]
    got = summarize(rows)
    on = got[("supplied_by", "kg_on")]
    assert (on["n"], on["evidence_hit"], on["answer_hit"], on["kg_routed"]) == (2, 0.5, 0.5, 0.5)
    assert on["answered"] == 1.0
    assert on["errors"] == 0
    assert got[("operates_in_sector", "kg_off")]["errors"] == 1
    total_on = got[("all", "kg_on")]
    assert total_on["n"] == 3
    assert abs(total_on["evidence_hit"] - 2 / 3) < 1e-9
    assert got[("all", "kg_off")]["n"] == 2


def test_render_says_yes_when_kg_on_has_the_higher_evidence_rate() -> None:
    """Fails if a strictly higher kg_on evidence hit rate is not reported as yes."""
    rows = [outcome("supplied_by", "kg_on", True), outcome("supplied_by", "kg_off", False)]
    text = render(rows, [], {})
    assert ON_YES in text
    assert "KG on beats KG off (end-to-end): not run" in text


def test_render_says_no_when_the_rates_are_equal() -> None:
    """Fails if equal rates are reported as a win."""
    rows = [outcome("supplied_by", "kg_on", True), outcome("supplied_by", "kg_off", True)]
    text = render(rows, [], {})
    assert ON_NO in text
    assert ON_YES not in text


def test_render_judges_end_to_end_on_live_outcomes() -> None:
    """Fails if live outcomes do not give a yes or no for the end-to-end line."""
    retrieval = [outcome("supplied_by", "kg_on"), outcome("supplied_by", "kg_off")]
    live = [outcome("supplied_by", "kg_on", answer=True), outcome("supplied_by", "kg_off")]
    text = render(retrieval, live, {"live": {"calls_used": 8}})
    assert "KG on beats KG off (end-to-end): yes" in text
    assert "- LLM calls used: 8 (live level)" in text
    assert "not run" not in text


def test_render_names_the_dev_split_as_not_held_out() -> None:
    """Fails if a dev-split report still says its questions are about held-out companies."""
    text = render([], [], {"retrieval": {"split": "dev"}})
    assert "held-out companies" not in text
    assert "companies that are not held out" in text
    assert "held-out companies" in render([], [], {"retrieval": {"split": "test"}})


def test_errored_level_is_not_valid_and_the_other_level_is_not_affected() -> None:
    """Fails if an errored ask still gives yes/no, spoils the other level, or alters the tables."""
    retrieval = [errored("operates_in_sector", "kg_on"), outcome("operates_in_sector", "kg_off")]
    live = [
        outcome("operates_in_sector", "kg_on", answer=True),
        outcome("operates_in_sector", "kg_off"),
    ]
    text = render(retrieval, live, {})
    assert "KG on beats KG off (retrieval): not valid (1 errored asks on, 0 off)" in text
    assert "KG on beats KG off (end-to-end): yes (1/1 vs 0/1)" in text
    assert table_rows(text, RETRIEVAL_HEADER)[0] == (
        "| operates_in_sector | 1 | 0/1 (0.0%) | 0/1 (0.0%) | 0/1 (0.0%) | 1 | 0 |"
    )
    assert table_rows(text, LIVE_HEADER)[0] == (
        "| operates_in_sector | 1 | 1/1 (100.0%) | 1/1 (100.0%) | 1/1 (100.0%) | 0/1 (0.0%) "
        "| 0 | 0 |"
    )


def test_cells_are_counts_with_a_percentage_and_the_verdict_shows_both_counts() -> None:
    """Fails if a cell is a bare percentage or the verdict omits the k/n of either arm."""
    rows = [
        *[outcome("operates_in_sector", "kg_on", i == 0) for i in range(3)],
        *[outcome("operates_in_sector", "kg_off") for _ in range(3)],
    ]
    text = render(rows, [], {})
    assert "| operates_in_sector | 3 | 1/3 (33.3%) | 0/3 (0.0%) |" in text
    wins = [outcome("supplied_by", "kg_on", i < 2) for i in range(3)]
    wins += [outcome("supplied_by", "kg_off") for _ in range(3)]
    assert "KG on beats KG off (retrieval): yes (2/3 vs 0/3)" in render(wins, [], {})


def test_rows_follow_template_order_then_all_then_all_except_pays_late_to() -> None:
    """Fails if the rows are mis-ordered, the late-payer rows leak into the last total, or the
    supplied_by row is not marked as routing only."""
    relations = ["shares_vendor_with", "pays_late_to", "supplied_by", "operates_in_sector"]
    rows = []
    for relation in relations:
        hit = relation == "pays_late_to"
        rows += [outcome(relation, "kg_on", hit), outcome(relation, "kg_off", hit)]
    got = table_rows(render(rows, [], {}), RETRIEVAL_HEADER)
    firsts = [line.split(" | ")[0].removeprefix("| ") for line in got]
    assert firsts == [
        "operates_in_sector",
        "supplied_by (routing only)",
        "pays_late_to",
        "shares_vendor_with",
        "all",
        "all except pays_late_to",
    ]
    assert got[1].startswith("| supplied_by (routing only) |")
    assert got[4].startswith("| all | 4 | 1/4 (25.0%) | 1/4 (25.0%) |")
    assert got[5].startswith("| all except pays_late_to | 3 | 0/3 (0.0%) | 0/3 (0.0%) |")


def test_template_table_counts_ranking_and_routing_misses_for_kg_on_rows_only() -> None:
    """Fails if misses are not split by route, errors count as a miss, kg_off rows appear, the
    name is not masked, or the relations of ranking misses are not totalled."""
    rows = [
        outcome(
            "supplied_by",
            "kg_on",
            route=("rag", "kg"),
            qid="supplied_by:TST:1",
            kg_relations=("supplied_by",) * 8,
        ),
        outcome("supplied_by", "kg_on", route=("sql",), qid="supplied_by:TST:0"),
        outcome("supplied_by", "kg_on", route=("sql",), qid="supplied_by:TST:0"),
        errored("supplied_by", "kg_on", qid="supplied_by:TST:0"),
        outcome("supplied_by", "kg_off", route=("rag",), qid="supplied_by:TST:2"),
    ]
    text = render(rows, [], {})
    assert table_rows(text, TEMPLATE_HEADER) == [
        "| supplied_by | 0 | Who are the suppliers of X? | 3 | sql | 0/3 | 0 | 2 | - |",
        "| supplied_by | 1 | Which vendors supply X? | 1 | rag+kg | 0/1 | 1 | 0 | supplied_by x8 |",
    ]
    assert "Name a vendor that X buys from." not in text


def test_control_line_lists_each_relation_with_hits_over_groups() -> None:
    """Fails if the nonsense-query control is missing, mis-formatted, or printed without data."""
    meta = {"retrieval": {"control": {"supplied_by": [8, 8], "operates_in_sector": [0, 8]}}}
    lines = render([], [], meta).splitlines()
    control = [line for line in lines if line.startswith("Nonsense-query control:")]
    assert len(control) == 1
    assert "supplied_by 8/8" in control[0]
    assert "operates_in_sector 0/8" in control[0]
    assert "Nonsense-query control:" not in render([], [], {})


def test_header_names_the_live_sample_and_counts_retried_asks_per_level() -> None:
    """Fails if the live ids are missing or reordered, none is not shown, or retries are
    counted from the wrong rows or level."""
    live = [
        outcome("supplied_by", "kg_on", attempts=2, qid="a:X:0"),
        outcome("supplied_by", "kg_off", qid="a:X:0"),
        outcome("supplied_by", "kg_on", qid="b:Y:1"),
    ]
    retrieval = [outcome("supplied_by", "kg_on", attempts=2), outcome("supplied_by", "kg_off")]
    retrieval += [outcome("supplied_by", "kg_on", attempts=2)]
    text = render(retrieval, live, {})
    assert "- Live sample: a:X:0, b:Y:1" in text
    assert "- Asks retried after a Qdrant timeout: retrieval 2, live 1" in text
    assert "- Live sample: none" in render([], [], {})


def test_live_rows_answered_without_a_hit_are_listed_per_arm() -> None:
    """Fails if the answered-without-gold ids are mixed between arms, include hits or refusals,
    or none is not written for an empty arm."""
    live = [
        outcome("supplied_by", "kg_on", qid="a:X:0"),
        outcome("supplied_by", "kg_on", answer=True, qid="b:Y:1"),
        outcome("supplied_by", "kg_off", kind="not_found", qid="c:Z:2"),
    ]
    text = render([], live, {})
    assert (
        "Answered without a gold value from a cited answering record: kg_on a:X:0; kg_off none."
        in text
    )


def test_answers_without_a_gold_value_are_quoted_on_one_line_each() -> None:
    """Fails if the answered-without-gold rows give no excerpt (a sector named in other words than
    the gold label is then invisible in the report), keep line breaks, or quote a hit."""
    sector = "AbbVie Inc. operates in the\nbiopharmaceutical sector. " + "x" * 300
    live = [
        outcome(
            "operates_in_sector", "kg_off", qid="operates_in_sector:ABBV:0", answer_text=sector
        ),
        outcome(
            "operates_in_sector",
            "kg_on",
            answer=True,
            qid="operates_in_sector:ABBV:0",
            answer_text="AbbVie Inc. is in Health Care.",
        ),
    ]
    lines = render([], live, {}).splitlines()
    quoted = [line for line in lines if line.startswith("- operates_in_sector:ABBV:0")]
    assert quoted == [
        "- operates_in_sector:ABBV:0 (kg_off): "
        + ("AbbVie Inc. operates in the biopharmaceutical sector. " + "x" * 300)[:120]
    ]


def test_stored_answer_is_whole_and_the_rendered_excerpt_is_cut_at_200_characters() -> None:
    """Fails if outcome_line cuts the answer, or render quotes more than the first 200 characters
    (the words after them would then show in the report)."""
    answer = "A" + " " * 198 + "B" * 50
    row = outcome("supplied_by", "kg_on", qid="a:X:0", answer_text=answer)
    assert json.loads(outcome_line("live", row))["answer"] == answer
    quoted = [ln for ln in render([], [row], {}).splitlines() if ln.startswith("- a:X:0")]
    assert quoted == ["- a:X:0 (kg_on): A B"]


def test_test_split_states_its_scope_and_the_routing_and_late_payer_notes() -> None:
    """Fails if the test-split report omits the scope paragraph or either note."""
    text = render([], [], {"retrieval": {"split": "test"}})
    for part in (
        "supplied_by is routing only",
        "any lookup for the company",
        "pays_late_to is reported apart",
        "never routed to the KG",
        "14 of the 1788 vendor names",
        "2 of the 8 held-out companies",
        "reachable",
    ):
        assert part in text


def test_dev_split_has_no_held_out_scope_paragraph() -> None:
    """Fails if the dev report carries the held-out scope paragraph."""
    text = render([], [], {"retrieval": {"split": "dev"}})
    for part in ("14 of the 1788 vendor names", "2 of the 8 held-out companies", "reachable"):
        assert part not in text
    assert "held-out companies" not in text


def test_outcome_line_is_one_json_object_with_fixed_key_order() -> None:
    """Fails if keys differ or reorder, tuples stay tuples, non-ASCII text is escaped, or the
    line holds a newline."""
    row = outcome(
        "supplied_by",
        "kg_on",
        True,
        route=("rag", "kg"),
        qid="supplied_by:TST:0",
        attempts=2,
        citations=("d1", "d2"),
        kg_relations=("supplied_by",),
        citation_texts=("text one", "text two"),
        kg_facts=("Acme supplied_by Beta",),
        answer_text="Müller\nsecond line",
    )
    line = outcome_line("live", row)
    assert "\n" not in line
    assert "Müller" in line
    got = json.loads(line)
    assert list(got) == OUTCOME_KEYS
    assert got["level"] == "live"
    assert got["arm"] == "kg_on"
    assert got["route"] == ["rag", "kg"]
    assert got["citations"] == ["d1", "d2"]
    assert got["kg_relations"] == ["supplied_by"]
    assert got["kg_facts"] == ["Acme supplied_by Beta"]
    assert got["citation_texts"] == ["text one", "text two"]
    assert got["answer"] == "Müller\nsecond line"
    assert got["attempts"] == 2


SECTOR_HEADER = "| Row | n | Strict on | Lenient on | Strict off | Lenient off |"
CHANGES_HEADER = "| Level | Question | Arm | Hit before | Hit now | Cause |"
RUN = {
    "retrieval": {
        "date": "2026-11-26",
        "started": "09:00",
        "ended": "09:20",
        "code_version": "abc1234",
        "split": "test",
        "questions": 6,
    },
    "live": {
        "date": "2026-11-26",
        "started": "09:30",
        "ended": "09:40",
        "code_version": "def5678",
        "calls_used": 8,
        "max_calls": 80,
        "pace_s": 3.0,
        "all_evidence": True,
    },
}


def changed(row, **fields):
    return dataclasses.replace(row, **fields)


def cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def test_test_split_intro_names_the_count_of_distinct_companies_word_for_word() -> None:
    """Catches an intro that counts question ids or arms instead of companies, or words the
    hold-out caveat differently."""
    rows = []
    for qid in ("supplied_by:AAA:0", "supplied_by:AAA:1", "supplied_by:BBB:0"):
        rows += [outcome("supplied_by", arm, qid=qid) for arm in ("kg_on", "kg_off")]
    text = render(rows, [], {"retrieval": {"split": "test"}})
    assert (
        "Questions are about the 2 companies held out from KG2KV training. That hold-out "
        "matters only for AtlasKV training, which has not been run: the KG lookup indexes every "
        "company's triples, so for this on/off comparison the questions are not about unseen "
        "data. The gold answer is any tail of the (company, relation) group. The "
        "retrieval-level run uses a stub LLM, so routes come from the keyword rules. The live "
        "run is end-to-end with the real LLM on a paced sample. KG off means the kg route is "
        "removed."
    ) in text.splitlines()


def test_meta_lines_give_both_levels_their_dates_code_split_and_calls() -> None:
    """Catches meta lines that merge the two levels, drop the UTC marker, or mislabel the split."""
    lines = render([], [], RUN).splitlines()
    assert (
        "- Date: retrieval level 2026-11-26 (09:00 to 09:20 UTC); "
        "live level 2026-11-26 (09:30 to 09:40 UTC)"
    ) in lines
    assert (
        "- Code: retrieval level abc1234; live level def5678 (commit ids name commits of the "
        "development history, which are not on GitHub)"
    ) in lines
    assert (
        "- Split: test (the companies held out from KG2KV training; relevant to AtlasKV only, "
        "see above)"
    ) in lines
    assert "- LLM calls used: 8 (live level)" in lines
    dev = {**RUN, "retrieval": {**RUN["retrieval"], "split": "dev"}}
    assert "- Split: dev" in render([], [], dev).splitlines()


def test_a_run_without_a_live_level_says_live_level_not_run() -> None:
    """Catches a date line that prints an empty or None live part when live is null."""
    lines = render([], [], {**RUN, "live": None}).splitlines()
    assert "- Date: retrieval level 2026-11-26 (09:00 to 09:20 UTC); live level not run" in lines
    assert any(line.startswith("- Code: retrieval level abc1234; live level ") for line in lines)


def test_live_evidence_line_appears_only_when_the_live_run_did_not_keep_all_evidence() -> None:
    """Catches a note shown for every run, one shown when the live section is null, or one
    missing when all_evidence is false."""
    note = (
        "- Live evidence: these live lines keep every KG fact but only the cited SQL rows and "
        "10-K passages (that run stored no other evidence)."
    )
    partial = {**RUN, "live": {**RUN["live"], "all_evidence": False}}
    assert note in render([], [], partial).splitlines()
    assert note not in render([], [], RUN).splitlines()
    assert note not in render([], [], {**RUN, "live": None}).splitlines()


def test_latency_line_counts_live_asks_without_a_latency() -> None:
    """Catches a count over retrieval asks, over asks with a latency, or a line when every live
    ask has one."""
    live = [
        changed(outcome("supplied_by", "kg_on", qid="a:X:0"), latency_ms=None),
        changed(outcome("supplied_by", "kg_off", qid="a:X:0"), latency_ms=900),
        changed(outcome("supplied_by", "kg_on", qid="b:Y:0"), latency_ms=None),
    ]
    retrieval = [outcome("supplied_by", "kg_on")]
    lines = render(retrieval, live, RUN).splitlines()
    assert "- Latency: not recorded for 2 of 3 live asks." in lines
    full = [changed(row, latency_ms=5) for row in live]
    assert not any(
        line.startswith("- Latency:") for line in render(retrieval, full, RUN).splitlines()
    )


def two_level_rows():
    retrieval = [
        outcome("supplied_by", "kg_on", True, route=("rag", "kg")),
        outcome("supplied_by", "kg_off", False),
        outcome("pays_late_to", "kg_on", False),
        outcome("pays_late_to", "kg_off", False),
        outcome("operates_in_sector", "kg_on", True),
        outcome("operates_in_sector", "kg_off", False),
    ]
    live = [
        outcome("supplied_by", "kg_on", False, True),
        outcome("supplied_by", "kg_off", False, False),
        outcome("pays_late_to", "kg_on", False, False),
        outcome("pays_late_to", "kg_off", False, False),
        outcome("operates_in_sector", "kg_on", False, True),
        outcome("operates_in_sector", "kg_off", False, False),
    ]
    return retrieval, live


def test_end_to_end_heading_totals_and_columns_keep_their_positions() -> None:
    """Catches a renamed heading, moved columns, and a sector or changes table that reuses the
    labels all / all except pays_late_to as a first cell (verify.py reads them by label)."""
    retrieval, live = two_level_rows()
    text = render(retrieval, live, RUN)
    assert text.count("## End to end") == 1
    assert "## End to end (live LLM)" in text
    first_half, second_half = text.split("## End to end", 1)
    first = {cells(line)[0]: cells(line) for line in table_rows(first_half, RETRIEVAL_HEADER)}
    second = {cells(line)[0]: cells(line) for line in table_rows(second_half, LIVE_HEADER)}
    assert first["all"][1:5] == ["3", "2/3 (66.7%)", "0/3 (0.0%)", "1/3 (33.3%)"]
    assert first["all except pays_late_to"][1:4] == ["2", "2/2 (100.0%)", "0/2 (0.0%)"]
    assert second["all"][1:6] == ["3", "3/3 (100.0%)", "3/3 (100.0%)", "2/3 (66.7%)", "0/3 (0.0%)"]
    assert second["all except pays_late_to"][4:6] == ["2/2 (100.0%)", "0/2 (0.0%)"]
    for label in ("all", "all except pays_late_to"):
        firsts = [cells(line)[0] for line in text.splitlines() if line.startswith("|")]
        assert firsts.count(label) == 2


def test_sector_table_gives_strict_and_lenient_counts_from_the_right_flags() -> None:
    """Catches strict and lenient columns swapped or merged, evidence flags used for the live
    rows (or answer flags for the retrieval row), a missing live total, or the late-payer row
    leaking into the last total."""
    on_ev, off_ev = (True, False), (False, False)
    retrieval = []
    for hit, lenient in zip(on_ev, (True, True), strict=True):
        row = outcome("operates_in_sector", "kg_on", hit, True)
        retrieval.append(changed(row, lenient_evidence_hit=lenient, lenient_answer_hit=False))
    for hit, lenient in zip(off_ev, (True, False), strict=True):
        row = outcome("operates_in_sector", "kg_off", hit, True)
        retrieval.append(changed(row, lenient_evidence_hit=lenient, lenient_answer_hit=False))
    wanted = [
        ("operates_in_sector", "kg_on", True, True),
        ("operates_in_sector", "kg_on", False, True),
        ("operates_in_sector", "kg_off", False, False),
        ("operates_in_sector", "kg_off", False, True),
        ("supplied_by", "kg_on", True, True),
        ("supplied_by", "kg_off", False, False),
        ("pays_late_to", "kg_on", True, True),
        ("pays_late_to", "kg_off", False, False),
    ]
    live = [
        changed(outcome(rel, arm, True, strict), lenient_answer_hit=lenient)
        for rel, arm, strict, lenient in wanted
    ]
    text = render(retrieval, live, RUN)
    assert table_rows(text, SECTOR_HEADER) == [
        "| retrieval: operates_in_sector | 2 | 1/2 (50.0%) | 2/2 (100.0%) | 0/2 (0.0%) "
        "| 1/2 (50.0%) |",
        "| live: operates_in_sector | 2 | 1/2 (50.0%) | 2/2 (100.0%) | 0/2 (0.0%) | 1/2 (50.0%) |",
        "| live: all | 4 | 3/4 (75.0%) | 4/4 (100.0%) | 0/4 (0.0%) | 1/4 (25.0%) |",
        "| live: all except pays_late_to | 3 | 2/3 (66.7%) | 3/3 (100.0%) | 0/3 (0.0%) "
        "| 1/3 (33.3%) |",
    ]
    for line in table_rows(text, SECTOR_HEADER):
        strict, lenient = (int(cells(line)[i].split("/")[0]) for i in (2, 3))
        assert lenient >= strict
    title = "### Sector answers: strict GICS label and lenient sector match"
    assert text.index(LIVE_HEADER) < text.index(title) < text.index("Answered without")


def test_reach_note_counts_only_kg_on_asks_routed_to_the_kg() -> None:
    """Catches a count that includes kg_off asks, asks not routed to the KG, or counts hits
    among all asks; and a note without the routing-only note after it."""
    rows = [
        outcome("supplied_by", "kg_on", True, route=("rag", "kg")),
        outcome("supplied_by", "kg_on", True, route=("kg",)),
        outcome("supplied_by", "kg_on", False, route=("kg",)),
        outcome("supplied_by", "kg_on", True, route=("rag",)),
        outcome("supplied_by", "kg_off", True, route=("rag", "kg")),
    ]
    text = render(rows, [], {})
    assert (
        "Of the 3 kg_on asks routed to the KG, 2 found a gold value. The lookup ranks only "
        "facts of the relation the question asks about, so a routed ask finds one whenever the "
        "company has a fact of that relation: evidence hit on measures reach through the KG "
        "route, not ranking."
    ) in text.splitlines()
    assert ROUTING_ONLY_NOTE in text
    assert "Of the 0 kg_on asks routed to the KG, 0 found a gold value." in render([], [], {})


def previous(outcome_kind="answered", route=("rag",), kg=(), evidence=False, answer=False):
    return {
        "outcome": outcome_kind,
        "route": list(route),
        "kg_relations": list(kg),
        "evidence_hit": evidence,
        "answer_hit": answer,
    }


MENTION = (Record("sql", "other", "T", "Alpha shows up here"),)


def change_row(qid, prev, **fields):
    """A kg_on supplied_by row with gold Alpha and the earlier run's fields `prev`."""
    base = outcome("supplied_by", "kg_on", qid=qid)
    return changed(base, gold=("Alpha",), previous=prev, **fields)


def change_rows():
    """Hand-built pairs, one per cause rule: (retrieval rows, live rows)."""
    return retrieval_change_rows(), live_change_rows()


def retrieval_change_rows():
    row, mention = change_row, MENTION
    return [
        # route differs; the KG relations differ too, the route rule comes first
        row(
            "r1:T:0",
            previous(route=(), kg=()),
            route=("rag", "kg"),
            evidence_hit=True,
            kg_relations=("supplied_by",),
        ),
        # same route; relation sets differ; the outcome differs too, KG facts come first
        row(
            "r2:T:0",
            previous("not_found", ("rag", "kg"), ["b_rel", "supplied_by", "a_rel", "supplied_by"]),
            route=("rag", "kg"),
            evidence_hit=True,
        ),
        # same route; same relation set with other counts; the outcome differs
        row(
            "r3:T:0",
            previous("not_found", ("rag", "kg"), ["x", "x"], evidence=True),
            route=("rag", "kg"),
            kg_relations=("x",),
            evidence_hit=False,
        ),
        # nothing differs, hit lost, the old rule still holds on today's evidence
        row("r4:T:0", previous(evidence=True), evidence_hit=False, evidence=mention),
        # nothing differs, hit lost, the old rule does not hold
        row("r5:T:0", previous(evidence=True), evidence_hit=False),
        # hit gained with a gold value in the evidence: not a lost hit, so unexplained
        row("r6:T:0", previous(evidence=False), evidence_hit=True, evidence=mention),
        # hit unchanged: not listed
        row("r7:T:0", previous(evidence=True), evidence_hit=True),
    ]


def live_change_rows():
    row = change_row
    return [
        row("l1:T:0", previous(answer=True), answer_hit=False, answer="It is Alpha."),
        row(
            "l2:T:0",
            previous("not_found", answer=True),
            outcome="not_found",
            answer_hit=False,
            answer="Alpha",
        ),
        # only the evidence flag differs: live compares the answer flag
        row("l3:T:0", previous(evidence=True), evidence_hit=False),
    ]


def test_each_cause_rule_applies_in_order_with_its_wording() -> None:
    """Catches causes taken in another order, a set compare that counts duplicates, a source
    rule that ignores that the hit was lost, a live source rule that ignores the outcome, a
    wrong count order or '-' for none, and a changed list that uses the wrong flag per level."""
    retrieval, live = change_rows()
    text = render(retrieval, live, RUN)
    got = [cells(line) for line in table_rows(text, CHANGES_HEADER)]
    assert [(r[0], r[1], r[2]) for r in got] == [
        ("retrieval", "r1:T:0", "kg_on"),
        ("retrieval", "r2:T:0", "kg_on"),
        ("retrieval", "r3:T:0", "kg_on"),
        ("retrieval", "r4:T:0", "kg_on"),
        ("retrieval", "r5:T:0", "kg_on"),
        ("retrieval", "r6:T:0", "kg_on"),
        ("live", "l1:T:0", "kg_on"),
        ("live", "l2:T:0", "kg_on"),
    ]
    assert all(r[3] != r[4] for r in got)
    assert [r[5] for r in got] == [
        "route - -> rag+kg",
        "KG facts supplied_by x2, a_rel x1, b_rel x1 -> -",
        "outcome not_found -> answered",
        "source rule",
        "unexplained",
        "unexplained",
        "source rule",
        "unexplained",
    ]
    intro = next(line for line in text.splitlines() if "asks changed" in line)
    assert intro.startswith(
        "8 asks changed: 1 by route, 0 by asked-relation filter, 1 by KG facts, 1 by outcome, "
        "2 by source rule"
    )
    assert "3 unexplained" in intro


def test_facts_narrowed_to_the_asked_relation_are_named_with_per_arm_totals() -> None:
    """Catches the asked-relation filter not named when the facts are now all of the asked
    relation after facts of another one (and named when they are not, or when the earlier run
    had no facts), per-arm totals that use the wrong flag, arm or
    sign, and asks with an unchanged hit whose route or facts changed left uncounted."""
    narrowed = previous(kg=["shares_vendor_with", "supplied_by"])
    rows = [
        outcome("supplied_by", "kg_on", True, qid="a:T:0", kg_relations=("supplied_by",)),
        outcome("supplied_by", "kg_on", True, qid="b:T:0", kg_relations=("other",)),
        outcome("supplied_by", "kg_on", True, qid="c:T:0", route=("rag", "kg")),
        outcome("supplied_by", "kg_on", True, qid="d:T:0", kg_relations=("supplied_by",)),
        outcome("supplied_by", "kg_on", True, qid="e:T:0", kg_relations=("supplied_by",)),
        outcome("supplied_by", "kg_off", False, qid="a:T:0"),
    ]
    befores = [
        narrowed,
        narrowed,
        previous(evidence=True),
        {**narrowed, "evidence_hit": True},
        previous(),
        previous(evidence=True),
    ]
    rows = [changed(row, previous=prev) for row, prev in zip(rows, befores, strict=True)]
    text = render(rows, [], RUN)
    got = [cells(line) for line in table_rows(text, CHANGES_HEADER)]
    assert [(r[1], r[2], r[5]) for r in got] == [
        (
            "a:T:0",
            "kg_on",
            "asked-relation filter: KG facts shares_vendor_with x1, supplied_by x1 -> "
            "supplied_by x1",
        ),
        ("b:T:0", "kg_on", "KG facts shares_vendor_with x1, supplied_by x1 -> other x1"),
        ("e:T:0", "kg_on", "KG facts - -> supplied_by x1"),
        ("a:T:0", "kg_off", "unexplained"),
    ]
    lines = text.splitlines()
    assert "- retrieval kg_on: 2/5 before, 5/5 now (+1 asked-relation filter, +2 KG facts)" in lines
    assert "- retrieval kg_off: 1/1 before, 0/1 now (-1 unexplained)" in lines
    assert (
        "Asks with the same hit whose route, KG facts or outcome changed: 2 (1 route, "
        "1 asked-relation filter)" in lines
    )
    note = text[text.index(CHANGES_HEADER) :]
    assert "Asked-relation filter:" in note
    assert "atlas_kv.api.asked_relations" in note


def test_changes_section_sits_last_before_atlaskv_and_is_absent_without_previous() -> None:
    """Catches a section shown when no line has a previous, one hidden when nothing changed, or
    one placed before the verdicts."""
    retrieval, live = two_level_rows()
    assert "## Changes since the previous run" not in render(retrieval, live, RUN)
    same = [changed(row, previous=previous(evidence=row.evidence_hit)) for row in retrieval]
    text = render(same, live, RUN)
    assert "## Changes since the previous run" in text
    assert "0 asks changed" in text
    rows, more = change_rows()
    text = render(rows, more, RUN)
    heading = text.index("## Changes since the previous run")
    assert text.index("KG on beats KG off (end-to-end)") < heading < text.index("AtlasKV (optional")
    note = text[text.index(CHANGES_HEADER) :].lower()
    for word in ("route", "kg facts", "source rule"):
        assert word in note


def test_rendering_stored_lines_again_gives_byte_identical_text(tmp_path) -> None:
    """Catches a line or run file that loses a field the report reads (previous, latency,
    evidence, gold, a flag), or a report that depends on anything but the lines and run file."""
    rows, more = change_rows()
    more = [changed(row, latency_ms=None if i else 40) for i, row in enumerate(more)]
    first = render(rows, more, RUN)
    assert render(rows, more, RUN) == first
    again = []
    for level, group in (("retrieval", rows), ("live", more)):
        again.append(
            [outcome_io.outcome_from_line(json.loads(outcome_line(level, row)))[1] for row in group]
        )
    path = tmp_path / "o.run.json"
    outcome_io.write_run(path, RUN)
    assert render(again[0], again[1], outcome_io.read_run(path)) == first


def test_head_count_uses_the_heads_of_the_lines_and_the_id_only_without_one() -> None:
    """Catches a held-out count taken from question ids: two ids of one head are one company,
    a line without a head falls back to the id's middle part."""
    rows = [
        Outcome(
            f"supplied_by:{t}:0", "supplied_by", "kg_on", "answered", (), False, False, None, head=h
        )
        for t, h in (("T1", "Acme"), ("T2", "Acme"), ("T3", ""))
    ]
    assert _heads(rows) == 2
