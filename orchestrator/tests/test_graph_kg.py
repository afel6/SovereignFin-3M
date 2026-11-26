"""Graph flows of the knowledge-graph route: facts, a missing store, the asked relation."""

import time

import pytest

import atlas_kv.api
from orchestrator import graph, messages
from orchestrator.api_contract import AskRequest
from orchestrator.tests.conftest import APPLE_PASSAGE, CANNED, draft_json, plan_json

HANG_GUARD_S = 60
APPLE_DRAFT = draft_json("Apple's total net sales were $383.3 billion in 2023 [E1].")


def ask(graphs, question):
    """Answer one stateless question with a hang-guard deadline."""
    request = AskRequest(question=question)
    return graph.answer(graphs, request, time.monotonic() + HANG_GUARD_S)


KG_FACT = atlas_kv.api.Fact(
    head="Apple Inc.", relation="has_segment", tail="Services", source="tenk", score=0.9
)


@pytest.mark.parametrize(
    ("lookup", "draft", "cited", "warned"),
    [
        (NotImplementedError("stub"), APPLE_DRAFT, [APPLE_PASSAGE.context_id], True),
        ([KG_FACT], draft_json("Apple has a Services segment [E2]."), ["kg:"], False),
    ],
)
def test_kg_route_adds_rag_and_cites_facts_or_warns(
    lookup, draft, cited, warned, memory_graphs, stub_llm, fake_engines
):
    """Catches a kg route that fails, drops the rag route or mishandles facts or a missing store."""
    fake_engines.returns.update({"lookup": lookup, "search": [APPLE_PASSAGE]})
    stub_llm([plan_json(routes=["kg"], companies=["Apple"]), draft])
    question = CANNED["rag"].question
    response = ask(memory_graphs, question)
    assert (response.outcome, response.route) == ("answered", ["rag", "kg"])
    assert [c.id[: len(want)] for c, want in zip(response.citations, cited, strict=True)] == cited
    assert (messages.W_KG_NOT_READY in response.warnings) == warned
    assert ("lookup", (question, ["AAPL"], 8), {}) in fake_engines.calls


BUYS_FROM_QUESTION = "Name a vendor that Intuit Inc. buys from"


def intuit_fact(relation: str, tail: str) -> atlas_kv.api.Fact:
    return atlas_kv.api.Fact(
        head="Intuit Inc.", relation=relation, tail=tail, source="synthetic_db", score=0.8
    )


def test_kg_facts_of_another_relation_are_not_evidence(memory_graphs, stub_llm, fake_engines):
    """Catches a vendor question answered from shares_vendor_with facts: with no supplied_by
    fact and no passage the evidence is empty, so the outcome is not_found."""
    shared = [
        intuit_fact("shares_vendor_with", "eBay Inc."),
        intuit_fact("shares_vendor_with", "IBM"),
    ]
    fake_engines.returns.update({"lookup": shared, "search": []})
    stub_llm([plan_json(routes=["kg"], companies=["Intuit Inc."])])
    response = ask(memory_graphs, BUYS_FROM_QUESTION)
    assert (response.outcome, response.citations) == ("not_found", [])
    assert ("lookup", (BUYS_FROM_QUESTION, ["INTU"], 8), {}) in fake_engines.calls


def test_kg_keeps_only_facts_of_the_asked_relation(memory_graphs, stub_llm, fake_engines):
    """Catches a lookup result passed on whole: the shares_vendor_with fact listed first would
    become E1, so the answer would cite a company instead of the vendor."""
    facts = [intuit_fact("shares_vendor_with", "eBay Inc."), intuit_fact("supplied_by", "Acme Ltd")]
    fake_engines.returns.update({"lookup": facts, "search": []})
    stub_llm(
        [
            plan_json(routes=["kg"], companies=["Intuit Inc."]),
            draft_json("Intuit Inc. buys from Acme Ltd [E1]."),
        ]
    )
    response = ask(memory_graphs, BUYS_FROM_QUESTION)
    assert response.outcome == "answered"
    assert [c.text for c in response.citations] == [
        "Intuit Inc. supplied_by Acme Ltd (source: synthetic_db)"
    ]
