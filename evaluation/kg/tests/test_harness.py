"""Offline harness: route switch, evidence recorder, one ask, the retrieval run and the control."""

import json
import os
import time
from dataclasses import dataclass, field
from datetime import date
from types import SimpleNamespace

import pytest

import atlas_kv.api
import database.queries
import orchestrator.llm as llm
import rag_engine.api
import rdl_engine.api
from atlas_kv.api import Fact
from evaluation.kg import harness, report, scoring
from evaluation.kg.questions import KGQuestion
from evaluation.kg.tests.kg_fakes import SECTOR, question
from orchestrator import graph, nodes, routing
from orchestrator.api_contract import AskResponse, Citation
from rag_engine import store
from rag_engine.api import Passage
from rag_engine.store import RetrievalError
from rdl_engine.api import AnomalyHit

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


def test_evidence_recorder_collects_records_from_the_engines_and_restores(engines) -> None:
    """Fails if a record has a wrong field, anomalies get recorded, or an engine stays wrapped."""
    before = (
        rag_engine.api.search,
        atlas_kv.api.lookup,
        database.queries.run_named,
        rdl_engine.api.top_anomalies,
    )
    engines.search_reply = [PASSAGE]
    with harness.evidence_recorder() as evidence:
        rag_engine.api.search("q", None, 3)
        atlas_kv.api.lookup("q", None, 3)
        database.queries.run_named("late_payments", {"ticker": "AAPL"})
        database.queries.run_named("late_payments", {})
        rdl_engine.api.top_anomalies(None, 3)
    assert evidence.kg_relations == ["operates_in_sector"]
    by_source = {r.source: r for r in evidence.records if r.source != "sql"}
    assert (by_source["rag"].name, by_source["rag"].ticker) == (PASSAGE.context_id, PASSAGE.ticker)
    assert "Passage about devices." in by_source["rag"].text
    assert by_source["kg"] == scoring.Record(
        "kg", "operates_in_sector", None, f"Apple Inc. operates_in_sector {SECTOR}"
    )
    sql = [r for r in evidence.records if r.source == "sql"]
    assert [(r.name, r.ticker) for r in sql] == [("late_payments", "AAPL"), ("late_payments", None)]
    assert any("Contoso Supplies" in r.text and "4" in r.text for r in sql)
    assert all("total_rows" not in r.text for r in sql)
    assert not any("Volt Parts" in r.text for r in evidence.records)
    after = (
        rag_engine.api.search,
        atlas_kv.api.lookup,
        database.queries.run_named,
        rdl_engine.api.top_anomalies,
    )
    assert after == before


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


def _search_script(monkeypatch, replies) -> list[int]:
    """Replace search: the n-th call gives replies[n] (the last repeats); exceptions are raised."""
    calls: list[int] = []

    def search(*args, **kwargs):
        calls.append(1)
        reply = replies[min(len(calls), len(replies)) - 1]
        if isinstance(reply, BaseException):
            raise reply
        return reply

    monkeypatch.setattr(rag_engine.api, "search", search)
    return calls


def _fresh_stub(monkeypatch, counter: list[int]):
    def before() -> None:
        counter.append(1)
        script(monkeypatch, [plan_json(), draft_json("none", "not_found")])

    return before


def test_errored_ask_is_never_a_hit_even_with_the_gold_recorded(engines, monkeypatch) -> None:
    """Fails if an error outcome still counts the recorded KG gold as an evidence hit."""
    engines.search_reply = RetrievalError("down")
    script(monkeypatch, [plan_json(), draft_json("x")])
    got = harness.ask(graph.build_graphs(None), question(), "kg_on")
    assert got.outcome == "error"
    assert got.error == "RetrievalError"
    assert got.route == ()
    assert got.evidence_hit is False
    assert got.answer_hit is False
    assert got.kg_relations == ("operates_in_sector",)
    assert got.citations == ()
    assert got.answer == ""


def test_errored_asks_make_the_retrieval_verdict_not_valid(engines) -> None:
    """Fails if errored asks count as hits or the verdict ignores errors."""
    engines.search_reply = RetrievalError("down")
    outcomes = harness.run_retrieval(graph.build_graphs(None), [question()])
    text = report.render(outcomes, [], {})
    assert "KG on beats KG off (retrieval): not valid" in text
    assert "Errors on | Errors off" in text
    row = next(line for line in text.splitlines() if line.startswith("| all |"))
    cells = [c.strip() for c in row.strip("|").split("|")]
    assert cells[2] == "0/1 (0.0%)"
    assert cells[5] == "1"


def test_ask_takes_citations_answer_excerpt_and_kg_relations_from_the_reply(
    engines, monkeypatch
) -> None:
    """Fails if citations or their texts are dropped, the answer is cut, or the kg relations and
    fact texts are lost."""

    def canned(graphs, request, deadline):
        atlas_kv.api.lookup("q", None, nodes.KG_K)
        cites = [
            Citation(id=i, source=s, ticker=None, text=t)
            for i, s, t in (("kg:1", "kg", "first text"), ("rag:2", "rag", "second text"))
        ]
        return AskResponse(
            answer="a" * 300,
            outcome="answered",
            citations=cites,
            chart=None,
            route=["rag", "kg"],
            latency_ms=1,
            mode="cloud",
            warnings=[],
        )

    monkeypatch.setattr(graph, "answer", canned)
    got = harness.ask(graph.build_graphs(None), question(), "kg_on")
    assert got.citations == ("kg:1", "rag:2")
    assert got.citation_texts == ("first text", "second text")
    assert got.answer == "a" * 300
    assert got.attempts == 1
    assert got.kg_relations == ("operates_in_sector",)
    assert got.kg_facts == (f"Apple Inc. operates_in_sector {SECTOR}",)


def test_ask_retries_one_qdrant_timeout(engines, monkeypatch) -> None:
    """Fails if a timeout is not retried, or before() is not called for each attempt."""
    calls = _search_script(monkeypatch, [RetrievalError(store.QDRANT_TIMEOUT), []])
    befores: list[int] = []
    got = harness.ask(
        graph.build_graphs(None), question(), "kg_on", before=_fresh_stub(monkeypatch, befores)
    )
    assert got.outcome != "error"
    assert got.attempts == 2
    assert len(befores) == 2
    assert len(calls) == 2


def test_ask_gives_up_after_two_qdrant_timeouts(engines, monkeypatch) -> None:
    """Fails if a third attempt is made or the second timeout is not an error outcome."""
    calls = _search_script(monkeypatch, [RetrievalError(store.QDRANT_TIMEOUT)])
    got = harness.ask(
        graph.build_graphs(None), question(), "kg_on", before=_fresh_stub(monkeypatch, [])
    )
    assert (got.outcome, got.attempts, got.error) == ("error", 2, "RetrievalError")
    assert len(calls) == 2


def test_ask_does_not_retry_qdrant_down(engines, monkeypatch) -> None:
    """Fails if any RetrievalError, not only the timeout, is retried."""
    calls = _search_script(monkeypatch, [RetrievalError(store.QDRANT_DOWN)])
    got = harness.ask(
        graph.build_graphs(None), question(), "kg_on", before=_fresh_stub(monkeypatch, [])
    )
    assert (got.outcome, got.attempts) == ("error", 1)
    assert len(calls) == 1


def test_run_retrieval_installs_a_fresh_stub_for_the_retry(engines, monkeypatch) -> None:
    """Fails if the stub is installed once per ask: the retry would find it used up."""
    _search_script(monkeypatch, [RetrievalError(store.QDRANT_TIMEOUT), []])
    got = harness.run_retrieval(graph.build_graphs(None), [question()])
    assert got[0].outcome != "error"
    assert got[0].attempts == 2


def test_run_retrieval_calls_on_outcome_once_per_ask_in_order(engines) -> None:
    """Fails if on_outcome is skipped, repeated or not given the returned outcomes."""
    seen: list[harness.Outcome] = []
    got = harness.run_retrieval(graph.build_graphs(None), [question()], on_outcome=seen.append)
    assert seen == got
    assert len(seen) == 2


def test_nonsense_control_looks_up_once_per_group_and_counts_hits_per_relation(
    monkeypatch,
) -> None:
    """Fails if it asks once per question, uses another query or k, or counts hits wrongly."""
    calls = []

    def lookup(*args, **kwargs):
        calls.append(args)
        return [FACT]

    monkeypatch.setattr(atlas_kv.api, "lookup", lookup)

    def make(relation, ticker, head, gold):
        return [
            KGQuestion(f"{relation}:{ticker}:{i}", relation, head, ticker, "q", gold)
            for i in range(3)
        ]

    items = (
        make("operates_in_sector", "AAPL", "Apple Inc.", (SECTOR,))
        + make("operates_in_sector", "MSFT", "Microsoft", ("Utilities",))
        + make("supplied_by", "AAPL", "Apple Inc.", ("Acme",))
    )
    got = harness.nonsense_control(items)
    assert got == {"operates_in_sector": (1, 2), "supplied_by": (0, 1)}
    assert sorted(calls) == [("hello", ["AAPL"], 8)] * 2 + [("hello", ["MSFT"], 8)]
    assert nodes.KG_K == 8


def test_sql_record_text_leaves_out_the_total_rows_value(engines, monkeypatch) -> None:
    """Catches a row text that includes the total_rows count (it is no part of the answer)."""
    row = {"vendor_name": "Contoso", "late_count": 4, "total_rows": 777}
    monkeypatch.setattr(database.queries, "run_named", lambda *a, **k: [row])
    with harness.evidence_recorder() as evidence:
        database.queries.run_named("late_payments", {"ticker": "AAPL"})
    assert evidence.records == [scoring.Record("sql", "late_payments", "AAPL", "Contoso 4")]


def test_ask_records_the_question_its_company_and_citation_fields_in_citation_order(
    engines, monkeypatch
) -> None:
    """Catches lost or reordered question fields: sources and tickers must follow the citations."""

    def canned(graphs, request, deadline):
        cites = [
            Citation(id=i, source=s, ticker=t, text=i)
            for i, s, t in (("z1", "sql", "AAPL"), ("a2", "kg", None), ("m3", "rag", "MSFT"))
        ]
        return AskResponse(
            answer="x",
            outcome="answered",
            citations=cites,
            chart=None,
            route=["rag"],
            latency_ms=1,
            mode="cloud",
            warnings=[],
        )

    monkeypatch.setattr(graph, "answer", canned)
    ask = question(gold=("Beta", "Alpha"))
    got = harness.ask(graph.build_graphs(None), ask, "kg_off")
    assert got.question == ask.question
    assert (got.head, got.ticker, got.gold) == ("Apple Inc.", "AAPL", ("Beta", "Alpha"))
    assert got.citations == ("z1", "a2", "m3")
    assert got.citation_sources == ("sql", "kg", "rag")
    assert got.citation_tickers == ("AAPL", None, "MSFT")


def _clock(monkeypatch, ticks: list[float]) -> None:
    """Give harness.perf_counter the scripted readings; the other clocks stay real."""
    readings = iter(ticks)
    fake = SimpleNamespace(perf_counter=lambda: next(readings), monotonic=time.monotonic)
    monkeypatch.setattr(harness, "time", fake)


def test_ask_latency_is_the_last_attempts_time_in_whole_milliseconds(engines, monkeypatch) -> None:
    """Catches a latency of the first attempt, of all attempts together, or one not rounded."""
    _search_script(monkeypatch, [RetrievalError(store.QDRANT_TIMEOUT), []])
    _clock(monkeypatch, [0.0, 5.0, 10.0, 10.2504])
    got = harness.ask(
        graph.build_graphs(None), question(), "kg_on", before=_fresh_stub(monkeypatch, [])
    )
    assert got.attempts == 2
    assert got.latency_ms == 250


def test_ask_records_latency_on_an_error_too(engines, monkeypatch) -> None:
    """Catches a latency left None when the ask ends in an error."""
    engines.search_reply = RetrievalError("down")
    script(monkeypatch, [plan_json(), draft_json("x")])
    _clock(monkeypatch, [1.0, 1.5])
    got = harness.ask(graph.build_graphs(None), question(), "kg_on")
    assert (got.outcome, got.latency_ms) == ("error", 500)
