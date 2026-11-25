"""Summaries and the markdown verdict lines."""

from evaluation.kg.harness import Outcome
from evaluation.kg.report import render, summarize

ON_YES = "KG on beats KG off (retrieval): yes"
ON_NO = "KG on beats KG off (retrieval): no"


def outcome(
    relation, config, evidence=False, answer=False, route=("rag",), error=None, kind="answered"
):
    return Outcome("id", relation, config, kind, route, evidence, answer, error)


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
