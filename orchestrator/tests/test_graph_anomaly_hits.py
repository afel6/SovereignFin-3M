"""Anomaly questions on routes with filing passages: stored anomaly hits reach the answer."""

import time

import pytest

from orchestrator import answer, entities, graph, messages, routing
from orchestrator.api_contract import AskRequest
from orchestrator.evidence import anomaly_text
from orchestrator.tests.conftest import (
    APPLE_PASSAGE,
    TESLA_HITS,
    draft_json,
    plan_json,
)

HANG_GUARD_S = 60
HIT_COUNT = 7
PLAN_LIMIT = 5
FIRST_TRANSACTION = 88001
LLM_CALLS = 2
PASSAGE_ID = "1a2b3c4d5e6f7a8b"
INTUIT_PASSAGE = APPLE_PASSAGE.model_copy(update={"context_id": PASSAGE_ID, "ticker": "INTU"})
INTUIT_HITS = [
    TESLA_HITS[0].model_copy(
        update={"transaction_id": str(FIRST_TRANSACTION + n), "ticker": "INTU"}
    )
    for n in range(HIT_COUNT)
]
SHOWN_IDS = [hit.transaction_id for hit in INTUIT_HITS[:PLAN_LIMIT]]
RED_FLAGS = "What are the top 5 red flags for Intuit Inc.?"
TEN_K_FLAGS = "What are the red flags in Intuit's 10-K?"
RISK_FACTORS = "What risk factors does Intuit list in its 10-K?"
RAG_ANOMALY_KG = plan_json(routes=["rag", "anomaly", "kg"], companies=["Intuit"], limit=PLAN_LIMIT)
RAG_ANOMALY = plan_json(routes=["rag", "anomaly"], companies=["Intuit"], limit=PLAN_LIMIT)
PASSAGE_ONLY = draft_json("Intuit describes its risks [E1].")


def ask(graphs, question):
    """Answer one question with a hang-guard deadline."""
    request = AskRequest(question=question, thread_id=None, mode="cloud")
    return graph.answer(graphs, request, time.monotonic() + HANG_GUARD_S)


def run(memory_graphs, stub_llm, fake_engines, question, plan, draft, hits=INTUIT_HITS):
    """Run one question with the passage, the hits and the scripted plan and draft."""
    fake_engines.returns.update(
        {"search": [INTUIT_PASSAGE], "top_anomalies": list(hits), "lookup": []}
    )
    stub = stub_llm([plan, draft])
    response = ask(memory_graphs, question)
    assert len(stub.calls) == LLM_CALLS
    return response


def ids(response):
    return [citation.id for citation in response.citations]


def test_not_found_draft_still_quotes_the_hits(memory_graphs, stub_llm, fake_engines):
    """Catches a not_found reply although hits exist and the model found nothing."""
    response = run(
        memory_graphs,
        stub_llm,
        fake_engines,
        RED_FLAGS,
        RAG_ANOMALY_KG,
        draft_json("", "not_found"),
    )
    assert response.outcome == "answered"
    assert ids(response) == SHOWN_IDS
    assert response.answer.startswith(answer.ANOMALY_LEAD)


def test_rejected_draft_quotes_the_hits_and_keeps_its_warnings(
    memory_graphs, stub_llm, fake_engines
):
    """Catches a rejected draft that stays not_found, or one whose warnings are dropped."""
    response = run(
        memory_graphs,
        stub_llm,
        fake_engines,
        RED_FLAGS,
        RAG_ANOMALY_KG,
        draft_json("Intuit reported 99 red flags [E1]."),
    )
    assert response.outcome == "answered"
    assert ids(response) == SHOWN_IDS
    assert set(response.warnings) == {messages.W_PRUNED, messages.W_UNVERIFIED}


def test_passage_only_draft_gets_the_anomaly_section_appended(
    memory_graphs, stub_llm, fake_engines
):
    """Catches an answer that keeps only the passage sentence and omits the hits."""
    response = run(memory_graphs, stub_llm, fake_engines, RED_FLAGS, RAG_ANOMALY_KG, PASSAGE_ONLY)
    assert response.outcome == "answered"
    assert ids(response) == [PASSAGE_ID, *SHOWN_IDS]
    sentences = [
        f"{anomaly_text(hit).removesuffix('.')} [{n}]."
        for n, hit in enumerate(INTUIT_HITS[:PLAN_LIMIT], start=2)
    ]
    expected = (
        "Intuit describes its risks [1].\n\n" + answer.ANOMALY_LEAD + "\n" + " ".join(sentences)
    )
    assert response.answer == expected
    assert answer.REST_IN_CHART not in response.answer


def test_draft_citing_a_hit_is_left_as_it_is(memory_graphs, stub_llm, fake_engines):
    """Catches an append or rewrite of an answer that already cites an anomaly hit."""
    first_hit = INTUIT_HITS[0].transaction_id
    response = run(
        memory_graphs,
        stub_llm,
        fake_engines,
        RED_FLAGS,
        RAG_ANOMALY_KG,
        draft_json(f"Transaction {first_hit} was flagged [E2]."),
    )
    assert response.outcome == "answered"
    assert ids(response) == [first_hit]
    assert answer.ANOMALY_LEAD not in response.answer


def test_ten_k_red_flags_question_gets_the_anomaly_section(memory_graphs, stub_llm, fake_engines):
    """Catches an append that requires a question without a filing mention."""
    response = run(memory_graphs, stub_llm, fake_engines, TEN_K_FLAGS, RAG_ANOMALY, PASSAGE_ONLY)
    assert response.outcome == "answered"
    assert ids(response) == [PASSAGE_ID, *SHOWN_IDS]


def test_question_without_an_anomaly_word_keeps_its_draft(memory_graphs, stub_llm, fake_engines):
    """Catches an append triggered by the plan's anomaly route instead of the question words."""
    response = run(memory_graphs, stub_llm, fake_engines, RISK_FACTORS, RAG_ANOMALY, PASSAGE_ONLY)
    assert response.outcome == "answered"
    assert ids(response) == [PASSAGE_ID]
    assert answer.ANOMALY_LEAD not in response.answer


def test_question_without_an_anomaly_word_keeps_not_found(memory_graphs, stub_llm, fake_engines):
    """Catches a hit-only answer given to a question that does not ask for anomalies."""
    response = run(
        memory_graphs,
        stub_llm,
        fake_engines,
        RISK_FACTORS,
        RAG_ANOMALY,
        draft_json("", "not_found"),
    )
    assert response.outcome == "not_found"
    assert response.answer == messages.NOT_FOUND


def test_only_the_empty_anomaly_item_keeps_not_found(memory_graphs, stub_llm, fake_engines):
    """Catches an answer built from the 'no stored anomaly scores' item."""
    response = run(
        memory_graphs,
        stub_llm,
        fake_engines,
        RED_FLAGS,
        RAG_ANOMALY_KG,
        draft_json("", "not_found"),
        hits=[],
    )
    assert response.outcome == "not_found"
    assert response.answer == messages.NOT_FOUND


@pytest.mark.parametrize("question", [RED_FLAGS, TEN_K_FLAGS])
def test_anomaly_question_fixtures_name_the_company(question):
    """Catches a fixture question that the anomaly rule or company linking would not read."""
    assert routing.ANOMALY_RULE.search(question.casefold())
    assert entities.link(question).tickers == ("INTU",)


def _hit_section() -> str:
    """The heading line and the hit sentences numbered after the one passage citation."""
    sentences = [
        f"{anomaly_text(hit).removesuffix('.')} [{n}]."
        for n, hit in enumerate(INTUIT_HITS[:PLAN_LIMIT], start=2)
    ]
    return answer.SECTION_BREAK + answer.ANOMALY_LEAD + answer.HEADING_BREAK + " ".join(sentences)


@pytest.mark.parametrize(
    "trailing",
    ["These are the top 5 red flags.", "In 2023, Intuit grew its revenue."],
)
def test_uncited_draft_ending_never_joins_the_hit_section(
    memory_graphs, stub_llm, fake_engines, trailing
):
    """Catches uncited draft text checked against the first hit: it drops the heading and the
    first hit, or lets a year the hit's invoice date matches back an uncited sentence."""
    draft = draft_json(f"Intuit describes its risks [E1]. {trailing}")
    response = run(memory_graphs, stub_llm, fake_engines, RED_FLAGS, RAG_ANOMALY_KG, draft)
    assert response.outcome == "answered"
    assert ids(response) == [PASSAGE_ID, *SHOWN_IDS]
    assert response.answer == "Intuit describes its risks [1]." + _hit_section()
    assert messages.W_PRUNED in response.warnings


def test_open_image_link_in_the_draft_never_reaches_the_hit_section(
    memory_graphs, stub_llm, fake_engines
):
    """Catches a cut of the raw draft: its open image link swallows the start of the hit section
    and the pruned claim comes back under the hit's citation."""
    draft = draft_json(
        "Intuit lists risks [E1]. Intuit lost 1234.50 to fraud ![x](https://x.example/[E1]"
    )
    response = run(memory_graphs, stub_llm, fake_engines, RED_FLAGS, RAG_ANOMALY_KG, draft)
    first = f"{anomaly_text(INTUIT_HITS[0]).removesuffix('.')} [2]."
    assert response.outcome == "answered"
    assert response.answer.startswith("Intuit lists risks [1].")
    assert answer.ANOMALY_LEAD in response.answer
    assert first in response.answer
    assert "lost" not in response.answer
    assert "fraud" not in response.answer
    assert ids(response) == [PASSAGE_ID, *SHOWN_IDS]
