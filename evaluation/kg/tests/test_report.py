"""Summaries and the markdown verdict lines."""

import json

from evaluation.kg.harness import Outcome
from evaluation.kg.report import outcome_line, render, summarize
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
    text = render(rows, [], 0, {})
    assert ON_YES in text
    assert "KG on beats KG off (end-to-end): not run" in text


def test_render_says_no_when_the_rates_are_equal() -> None:
    """Fails if equal rates are reported as a win."""
    rows = [outcome("supplied_by", "kg_on", True), outcome("supplied_by", "kg_off", True)]
    text = render(rows, [], 0, {})
    assert ON_NO in text
    assert ON_YES not in text


def test_render_judges_end_to_end_on_live_outcomes() -> None:
    """Fails if live outcomes do not give a yes or no for the end-to-end line."""
    retrieval = [outcome("supplied_by", "kg_on"), outcome("supplied_by", "kg_off")]
    live = [outcome("supplied_by", "kg_on", answer=True), outcome("supplied_by", "kg_off")]
    text = render(retrieval, live, 8, {})
    assert "KG on beats KG off (end-to-end): yes" in text
    assert "not run" not in text


def test_render_names_the_dev_split_as_not_held_out() -> None:
    """Fails if a dev-split report still says its questions are about held-out companies."""
    text = render([], [], 0, {"split": "dev"})
    assert "held-out companies" not in text
    assert "companies that are not held out" in text
    assert "held-out companies" in render([], [], 0, {"split": "test"})


def test_errored_level_is_not_valid_and_the_other_level_is_not_affected() -> None:
    """Fails if an errored ask still gives yes/no, spoils the other level, or alters the tables."""
    retrieval = [errored("operates_in_sector", "kg_on"), outcome("operates_in_sector", "kg_off")]
    live = [
        outcome("operates_in_sector", "kg_on", answer=True),
        outcome("operates_in_sector", "kg_off"),
    ]
    text = render(retrieval, live, 4, {})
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
    text = render(rows, [], 0, {})
    assert "| operates_in_sector | 3 | 1/3 (33.3%) | 0/3 (0.0%) |" in text
    wins = [outcome("supplied_by", "kg_on", i < 2) for i in range(3)]
    wins += [outcome("supplied_by", "kg_off") for _ in range(3)]
    assert "KG on beats KG off (retrieval): yes (2/3 vs 0/3)" in render(wins, [], 0, {})


def test_rows_follow_template_order_then_all_then_all_except_pays_late_to() -> None:
    """Fails if the rows are mis-ordered, the late-payer rows leak into the last total, or the
    supplied_by row is not marked as routing only."""
    relations = ["shares_vendor_with", "pays_late_to", "supplied_by", "operates_in_sector"]
    rows = []
    for relation in relations:
        hit = relation == "pays_late_to"
        rows += [outcome(relation, "kg_on", hit), outcome(relation, "kg_off", hit)]
    got = table_rows(render(rows, [], 0, {}), RETRIEVAL_HEADER)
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
    text = render(rows, [], 0, {})
    assert table_rows(text, TEMPLATE_HEADER) == [
        "| supplied_by | 0 | Who are the suppliers of X? | 3 | sql | 0/3 | 0 | 2 | - |",
        "| supplied_by | 1 | Which vendors supply X? | 1 | rag+kg | 0/1 | 1 | 0 | supplied_by x8 |",
    ]
    assert "Name a vendor that X buys from." not in text


def test_control_line_lists_each_relation_with_hits_over_groups() -> None:
    """Fails if the nonsense-query control is missing, mis-formatted, or printed without data."""
    meta = {"control": {"supplied_by": (8, 8), "operates_in_sector": (0, 8)}}
    lines = render([], [], 0, meta).splitlines()
    control = [line for line in lines if line.startswith("Nonsense-query control:")]
    assert len(control) == 1
    assert "supplied_by 8/8" in control[0]
    assert "operates_in_sector 0/8" in control[0]
    assert "Nonsense-query control:" not in render([], [], 0, {})


def test_header_names_the_live_sample_and_counts_retried_asks_per_level() -> None:
    """Fails if the live ids are missing or reordered, none is not shown, or retries are
    counted from the wrong rows or level."""
    live = [outcome("supplied_by", "kg_on", attempts=2), outcome("supplied_by", "kg_off")]
    retrieval = [outcome("supplied_by", "kg_on", attempts=2), outcome("supplied_by", "kg_off")]
    retrieval += [outcome("supplied_by", "kg_on", attempts=2)]
    text = render(retrieval, live, 0, {"live_ids": ["a:X:0", "b:Y:1"]})
    assert "- Live sample: a:X:0, b:Y:1" in text
    assert "- Asks retried after a Qdrant timeout: retrieval 2, live 1" in text
    assert "- Live sample: none" in render([], [], 0, {})
    assert "- Live sample: none" in render([], [], 0, {"live_ids": []})


def test_live_rows_answered_without_a_hit_are_listed_per_arm() -> None:
    """Fails if the answered-without-gold ids are mixed between arms, include hits or refusals,
    or none is not written for an empty arm."""
    live = [
        outcome("supplied_by", "kg_on", qid="a:X:0"),
        outcome("supplied_by", "kg_on", answer=True, qid="b:Y:1"),
        outcome("supplied_by", "kg_off", kind="not_found", qid="c:Z:2"),
    ]
    text = render([], live, 0, {})
    assert "Answered without a gold value: kg_on a:X:0; kg_off none." in text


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
    lines = render([], live, 0, {}).splitlines()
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
    quoted = [ln for ln in render([], [row], 0, {}).splitlines() if ln.startswith("- a:X:0")]
    assert quoted == ["- a:X:0 (kg_on): A B"]


def test_test_split_states_its_scope_and_the_routing_and_late_payer_notes() -> None:
    """Fails if the test-split report omits the scope paragraph or either note."""
    text = render([], [], 0, {"split": "test"})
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
    text = render([], [], 0, {"split": "dev"})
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
