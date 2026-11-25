"""The knowledge-graph route over the real built graph, Qdrant and the stub LLM."""

import json
import time
from types import SimpleNamespace

import pytest

import orchestrator.llm as llm
from orchestrator import graph, messages, nodes
from orchestrator.api_contract import AskRequest
from orchestrator.llm import StubLLM

pytestmark = pytest.mark.needs_data

QUESTION = "Which sector does Apple Inc. operate in?"
DEADLINE_S = 120
PLAN = json.dumps(
    {
        "routes": [],
        "companies": [],
        "harmful": False,
        "sql_query": None,
        "start_date": None,
        "end_date": None,
        "limit": 10,
        "min_days_late": None,
    }
)


def test_kg_node_returns_the_sector_fact_for_apple() -> None:
    """Fails if the built graph gives no sector evidence for Apple or reports not ready."""
    state = {"effective_question": QUESTION, "tickers": ["AAPL"]}
    got = nodes.kg_node(state, SimpleNamespace(context=None))["kg"]
    assert messages.W_KG_NOT_READY not in got["warnings"]
    assert got["evidence"]
    assert all(item["source"] == "kg" for item in got["evidence"])
    assert any("Information Technology" in item["text"] for item in got["evidence"])


def test_answer_routes_through_kg_without_a_not_ready_warning(monkeypatch) -> None:
    """Fails if the sector question skips kg or warns that the graph is not ready."""
    monkeypatch.setenv("SF_LLM_PROVIDER", "stub")
    draft = json.dumps({"outcome": "not_found", "answer": ""})
    monkeypatch.setattr(llm, "stub", StubLLM([PLAN, draft]))
    request = AskRequest(question=QUESTION)
    got = graph.answer(graph.build_graphs(None), request, time.monotonic() + DEADLINE_S)
    assert "kg" in got.route
    assert messages.W_KG_NOT_READY not in got.warnings
