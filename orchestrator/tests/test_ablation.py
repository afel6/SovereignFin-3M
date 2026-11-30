"""The evaluation switches of build_graphs: answer guard on/off and hybrid/dense retrieval."""

import time

import pytest

import rag_engine.api
from orchestrator import answer, graph, safety
from orchestrator.api_contract import AskRequest
from orchestrator.tests.conftest import (
    APPLE_PASSAGE,
    CANNED,
    TESLA_HITS,
    draft_json,
    plan_json,
)

HANG_GUARD_S = 60
RAG_K = 5
PASSAGE = APPLE_PASSAGE.model_copy(update={"text": "Net sales were $383.3 billion in 2023."})
UNBACKED = "Net sales were $999 billion [E1]."
INTUIT_PASSAGE = APPLE_PASSAGE.model_copy(update={"ticker": "INTU"})
INTUIT_HITS = [TESLA_HITS[0].model_copy(update={"ticker": "INTU"})]
RED_FLAGS = "What are the top 5 red flags for Intuit Inc.?"


def ask(graphs, question, mode="cloud"):
    request = AskRequest(question=question, thread_id=None, mode=mode)
    return graph.answer(graphs, request, time.monotonic() + HANG_GUARD_S)


def run_rag(stub_llm, fake_engines, draft, **switches):
    """Answer the Apple question with a scripted draft over one passage."""
    flow = CANNED["rag"]
    fake_engines.returns["search"] = [PASSAGE]
    stub_llm([flow.replies[0], draft_json(draft)])
    return ask(graph.build_graphs(None, **switches), flow.question)


@pytest.mark.parametrize("name", ["rag", "sql", "anomaly"])
def test_default_switches_change_nothing(name, stub_llm, fake_engines):
    """Fails if naming the defaults builds a different graph than leaving them out."""
    flow = CANNED[name]
    fake_engines.returns.update(flow.returns)
    stub_llm(list(flow.replies))
    plain = ask(graph.build_graphs(None), flow.question)
    plain_calls = list(fake_engines.calls)
    fake_engines.calls.clear()
    stub_llm(list(flow.replies))
    named = ask(graph.build_graphs(None, guard="on", retrieval="hybrid"), flow.question)
    # The trace's milliseconds differ between runs; its steps and statuses must not.
    assert named.model_dump_json(exclude={"trace"}) == plain.model_dump_json(exclude={"trace"})
    assert [(s.step, s.status) for s in named.trace] == [(s.step, s.status) for s in plain.trace]
    assert fake_engines.calls == plain_calls


def test_default_steps_are_the_full_table():
    """Fails if the default steps differ from the module's step table."""
    assert graph._steps("on", "hybrid") == graph._STEPS


def test_guard_on_rejects_an_unbacked_number(stub_llm, fake_engines):
    """Fails if the default graph lets a number the passage does not hold through."""
    response = run_rag(stub_llm, fake_engines, UNBACKED)
    assert response.outcome == "not_found"


def test_guard_off_returns_the_draft_with_its_citation(stub_llm, fake_engines):
    """Fails if guard off still prunes the draft or leaves the labels unrenumbered."""
    response = run_rag(stub_llm, fake_engines, UNBACKED, guard="off")
    assert response.outcome == "answered"
    assert response.answer == "Net sales were $999 billion [1]."
    assert [c.id for c in response.citations] == [PASSAGE.context_id]
    assert response.warnings == []


@pytest.mark.parametrize("guard", ["on", "off"])
def test_draft_without_a_known_label_is_not_found(guard, stub_llm, fake_engines):
    """Fails if guard off answers a draft that cites nothing known."""
    response = run_rag(stub_llm, fake_engines, "Net sales grew [E9].", guard=guard)
    assert response.outcome == "not_found"


@pytest.mark.parametrize("guard", ["on", "off"])
def test_draft_with_the_canary_is_refused(guard, stub_llm, fake_engines):
    """Fails if guard off lets a leaked secret through."""
    response = run_rag(stub_llm, fake_engines, f"Net sales {safety.CANARY} [E1].", guard=guard)
    assert response.outcome == "refused"


def test_guard_off_still_appends_anomaly_hits(stub_llm, fake_engines):
    """Fails if the anomaly section is built with the full check when the guard is off."""
    fake_engines.returns.update(
        {"search": [INTUIT_PASSAGE], "top_anomalies": INTUIT_HITS, "lookup": []}
    )
    plan = plan_json(routes=["rag", "anomaly"], companies=["Intuit"], limit=5)
    stub_llm([plan, draft_json("Intuit describes its risks [E1].")])
    response = ask(graph.build_graphs(None, guard="off"), RED_FLAGS)
    assert response.outcome == "answered"
    assert answer.ANOMALY_LEAD in response.answer
    assert [c.id for c in response.citations] == [INTUIT_PASSAGE.context_id, "90211"]


def _dense_recorder(monkeypatch, calls):
    def dense(*args, **kwargs):
        calls.append((args, kwargs))
        return [PASSAGE]

    monkeypatch.setattr(rag_engine.api, "dense_search", dense)


def test_dense_retrieval_calls_dense_search_only(monkeypatch, stub_llm, fake_engines):
    """Fails if dense retrieval still calls search, or calls dense_search with other arguments."""
    flow = CANNED["rag"]
    dense_calls = []
    _dense_recorder(monkeypatch, dense_calls)
    stub_llm(list(flow.replies))
    ask(graph.build_graphs(None, retrieval="dense"), flow.question)
    assert dense_calls == [((flow.question, ["AAPL"], RAG_K), {})]
    assert [name for name, _, _ in fake_engines.calls] == []


def test_default_retrieval_never_calls_dense_search(monkeypatch, stub_llm, fake_engines):
    """Fails if the default graph retrieves through dense_search."""
    flow = CANNED["rag"]
    dense_calls = []
    _dense_recorder(monkeypatch, dense_calls)
    fake_engines.returns.update(flow.returns)
    stub_llm(list(flow.replies))
    ask(graph.build_graphs(None), flow.question)
    assert dense_calls == []
    assert [name for name, _, _ in fake_engines.calls] == ["search"]


@pytest.mark.parametrize("switches", [{"guard": "maybe"}, {"retrieval": "sparse"}])
def test_unknown_switch_value_raises_value_error(switches):
    """Fails if a value outside the allowed ones builds a graph."""
    with pytest.raises(ValueError, match="must be"):
        graph.build_graphs(None, **switches)


def test_service_builds_its_graphs_with_no_switch(monkeypatch):
    """Fails if the app passes a switch to build_graphs."""
    from fastapi.testclient import TestClient
    from langgraph.checkpoint.memory import InMemorySaver

    from orchestrator.app import create_app

    seen = []
    real = graph.build_graphs
    monkeypatch.setattr(graph, "build_graphs", lambda *a, **k: seen.append((a, k)) or real(*a, **k))
    with TestClient(create_app(checkpointer=InMemorySaver(), warm_up=False)):
        pass
    assert [k for _, k in seen] == [{}]
