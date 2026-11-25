"""Offline harness: route switch, evidence recorder, call budget, one ask, and the two runs."""

import json
import os
from dataclasses import dataclass, field
from datetime import date

import pytest

import atlas_kv.api
import database.queries
import orchestrator.llm as llm
import rag_engine.api
import rdl_engine.api
from atlas_kv.api import Fact
from evaluation.kg import harness
from evaluation.kg.questions import KGQuestion
from orchestrator import graph, routing
from rag_engine.api import Passage
from rag_engine.store import RetrievalError
from rdl_engine.api import AnomalyHit

SECTOR = "Information Technology"
SECTOR_Q = "Which sector does Apple Inc. operate in?"
FACT = Fact(
    head="Apple Inc.",
    relation="operates_in_sector",
    tail=SECTOR,
    source="reference",
    score=0.9,
)
PASSAGE = Passage(
    context_id="0f3a9c1d2e4b5a69",
    ticker="AAPL",
    filing="10-K 2023",
    text="Passage about devices.",
    score=0.5,
    row_ids=["r1"],
)
HIT = AnomalyHit(
    transaction_id="9",
    ticker="TSLA",
    vendor_id=3,
    vendor_name="Volt Parts",
    amount=10.0,
    invoice_date=date(2023, 11, 2),
    score=0.9,
    reasons=["Paid on a weekend"],
    model_version="gnn-v1",
)
SQL_ROW = {"vendor_name": "Contoso Supplies", "late_count": 4}


def plan_json() -> str:
    return json.dumps(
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


def draft_json(answer: str, outcome: str = "answered") -> str:
    return json.dumps({"outcome": outcome, "answer": answer})


def question(relation="operates_in_sector", qid=None, text=SECTOR_Q, gold=(SECTOR,)) -> KGQuestion:
    return KGQuestion(qid or f"{relation}:AAPL:0", relation, "Apple Inc.", "AAPL", text, gold)


@dataclass
class Engines:
    calls: dict[str, int] = field(default_factory=lambda: {"search": 0, "lookup": 0})
    search_reply: object = field(default_factory=list)
    lookup_reply: object = field(default_factory=lambda: [FACT])


@pytest.fixture
def engines(monkeypatch: pytest.MonkeyPatch) -> Engines:
    """Fake the four engines and select the stub LLM provider."""
    monkeypatch.setenv("SF_LLM_PROVIDER", "stub")
    fakes = Engines()

    def search(*args, **kwargs):
        fakes.calls["search"] += 1
        if isinstance(fakes.search_reply, BaseException):
            raise fakes.search_reply
        return fakes.search_reply

    def lookup(*args, **kwargs):
        fakes.calls["lookup"] += 1
        return fakes.lookup_reply

    monkeypatch.setattr(rag_engine.api, "search", search)
    monkeypatch.setattr(atlas_kv.api, "lookup", lookup)
    monkeypatch.setattr(database.queries, "run_named", lambda *a, **k: [SQL_ROW])
    monkeypatch.setattr(rdl_engine.api, "top_anomalies", lambda *a, **k: [HIT])
    return fakes


def script(monkeypatch, replies) -> llm.StubLLM:
    stub = llm.StubLLM(replies)
    monkeypatch.setattr(llm, "stub", stub)
    return stub


def test_kg_disabled_drops_kg_and_restores_decide() -> None:
    """Fails if kg stays in the routes inside the block or decide is not restored after."""
    original = routing.decide
    args = ("Which sector does Apple operate in?", None, ["AAPL"])
    with harness.kg_disabled():
        assert routing.decide(*args).routes == ("rag",)
    assert routing.decide is original
    assert routing.decide(*args).routes == ("rag", "kg")


def test_kg_disabled_restores_decide_after_an_exception() -> None:
    """Fails if an exception inside the block leaves decide wrapped."""
    original = routing.decide
    with pytest.raises(ValueError), harness.kg_disabled():
        raise ValueError("boom")
    assert routing.decide is original


def test_evidence_recorder_collects_texts_from_all_four_engines_and_restores(engines) -> None:
    """Fails if an engine's records are not collected, or an engine stays wrapped afterwards."""
    before = (
        rag_engine.api.search,
        atlas_kv.api.lookup,
        database.queries.run_named,
        rdl_engine.api.top_anomalies,
    )
    engines.search_reply = [PASSAGE]
    with harness.evidence_recorder() as texts:
        rag_engine.api.search("q", None, 3)
        atlas_kv.api.lookup("q", None, 3)
        database.queries.run_named("late_payments", {})
        rdl_engine.api.top_anomalies(None, 3)
    joined = "\n".join(texts)
    for part in ("Passage about devices.", "Apple Inc.", "operates_in_sector", SECTOR):
        assert part in joined
    assert any("Contoso Supplies" in t and "4" in t for t in texts)
    assert "Volt Parts" in joined
    assert "Paid on a weekend" in joined
    after = (
        rag_engine.api.search,
        atlas_kv.api.lookup,
        database.queries.run_named,
        rdl_engine.api.top_anomalies,
    )
    assert after == before


def test_call_budget_counts_calls_and_refuses_once_spent(monkeypatch) -> None:
    """Fails if calls are not counted, a call goes through at the limit, or the kind is not http."""
    seen = []
    monkeypatch.setattr(llm, "_exchange", lambda *args: seen.append(args) or (200, b"{}"))
    fake = llm._exchange
    with harness.call_budget(2) as budget:
        llm._exchange(None, None, b"1")
        llm._exchange(None, None, b"2")
        assert budget.used == 2
        with pytest.raises(llm.LLMError) as caught:
            llm._exchange(None, None, b"3")
    assert caught.value.kind == "http"
    assert str(caught.value) == harness.BUDGET_SPENT
    assert len(seen) == 2
    assert llm._exchange is fake


def test_ask_with_kg_on_finds_the_gold_in_evidence_and_answer(engines, monkeypatch) -> None:
    """Fails if the kg route is not taken, or evidence and answer hits are not both found."""
    script(monkeypatch, [plan_json(), draft_json(f"Apple Inc. operates in {SECTOR} [E1].")])
    got = harness.ask(graph.build_graphs(None), question(), "kg_on")
    assert got.outcome == "answered"
    assert "kg" in got.route
    assert got.evidence_hit is True
    assert got.answer_hit is True
    assert got.error is None
    assert (got.question_id, got.relation, got.config) == (
        "operates_in_sector:AAPL:0",
        "operates_in_sector",
        "kg_on",
    )


def test_ask_with_kg_off_never_calls_lookup(engines, monkeypatch) -> None:
    """Fails if kg_off still routes to kg or calls lookup."""
    script(monkeypatch, [plan_json(), draft_json("none", "not_found")])
    got = harness.ask(graph.build_graphs(None), question(), "kg_off")
    assert engines.calls["lookup"] == 0
    assert "kg" not in got.route
    assert got.evidence_hit is False


def test_ask_turns_a_retrieval_failure_into_an_error_outcome(engines, monkeypatch) -> None:
    """Fails if a RetrievalError escapes ask or the outcome does not name the class."""
    engines.search_reply = RetrievalError("down")
    script(monkeypatch, [plan_json(), draft_json("x")])
    got = harness.ask(graph.build_graphs(None), question(), "kg_on")
    assert got.outcome == "error"
    assert got.error == "RetrievalError"


@pytest.mark.parametrize("before", ["nvidia", None])
def test_run_retrieval_runs_both_configs_and_restores_the_provider(
    engines, monkeypatch, before
) -> None:
    """Fails if a config is missing, evidence differs from the routes, or the env is changed."""
    if before is None:
        monkeypatch.delenv("SF_LLM_PROVIDER", raising=False)
    else:
        monkeypatch.setenv("SF_LLM_PROVIDER", before)
    got = harness.run_retrieval(graph.build_graphs(None), [question()])
    assert [o.config for o in got] == ["kg_on", "kg_off"]
    assert [o.evidence_hit for o in got] == [True, False]
    assert os.environ.get("SF_LLM_PROVIDER") == before


def test_sample_round_robins_over_relations_in_template_order() -> None:
    """Fails if sample is not one question per relation per round, in id order within each."""
    plan = [
        ("shares_vendor_with", 0),
        ("shares_vendor_with", 1),
        ("pays_late_to", 0),
        ("supplied_by", 0),
        ("operates_in_sector", 1),
        ("operates_in_sector", 0),
    ]
    items = [question(r, f"{r}:AAPL:{i}") for r, i in plan]
    got = harness.sample(items, 5)
    assert [q.id for q in got] == [
        "operates_in_sector:AAPL:0",
        "supplied_by:AAPL:0",
        "pays_late_to:AAPL:0",
        "shares_vendor_with:AAPL:0",
        "operates_in_sector:AAPL:1",
    ]


def _outcome(q, config) -> harness.Outcome:
    return harness.Outcome(q.id, q.relation, config, "answered", ("rag",), False, False, None)


def _live(monkeypatch, items, max_calls, calls_per_ask=2):
    events: list[str] = []
    monkeypatch.setattr(llm, "_exchange", lambda *args: (200, b"{}"))

    def fake_ask(graphs, q, config):
        events.append(f"{q.id}/{config}")
        for _ in range(calls_per_ask):
            llm._exchange(None, None, b"")
        return _outcome(q, config)

    monkeypatch.setattr(harness, "ask", fake_ask)
    sleeps: list[float] = []

    def fake_sleep(seconds):
        events.append("sleep")
        sleeps.append(seconds)

    outcomes, used = harness.run_live(None, items, 1.5, max_calls, sleep=fake_sleep)
    return outcomes, used, events, sleeps


def test_run_live_asks_both_configs_in_order_with_pauses_between(monkeypatch) -> None:
    """Fails if kg_on does not come before kg_off per question or no pause separates asks."""
    items = [question(qid="a"), question(qid="b")]
    outcomes, used, events, sleeps = _live(monkeypatch, items, 100)
    assert [(o.question_id, o.config) for o in outcomes] == [
        ("a", "kg_on"),
        ("a", "kg_off"),
        ("b", "kg_on"),
        ("b", "kg_off"),
    ]
    assert used == 8
    assert events[:3] == ["a/kg_on", "sleep", "a/kg_off"]
    assert set(sleeps) == {1.5}
    assert len(sleeps) >= 3


@pytest.mark.parametrize(("max_calls", "asked"), [(8, 4), (7, 2), (4, 2), (3, 0)])
def test_run_live_stops_before_a_question_when_fewer_than_four_calls_remain(
    monkeypatch, max_calls, asked
) -> None:
    """Fails if a question starts with fewer than 4 calls left, or one is skipped with 4 left."""
    items = [question(qid="a"), question(qid="b"), question(qid="c")]
    outcomes, used, _, _ = _live(monkeypatch, items, max_calls)
    assert len(outcomes) == asked
    assert used == asked * 2
