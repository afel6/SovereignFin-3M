"""Shared fixtures for orchestrator tests: scripted LLM, fake engines, canned flows, graphs, app,
the graph.answer stand-in and a stepped step clock."""

import json
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, Literal

import pytest

import atlas_kv.api
import database.queries
import orchestrator.llm
import rag_engine.api
import rdl_engine.api
from orchestrator import graph
from orchestrator.llm import LLMError, StubLLM
from orchestrator.tests.backend_fakes import Recorder
from rag_engine.api import Passage
from rdl_engine.api import AnomalyHit

STEP_MS = 7  # what each traced step takes on the stepped clock
ENGINE_TARGETS = {
    "search": rag_engine.api,
    "run_named": database.queries,
    "top_anomalies": rdl_engine.api,
    "lookup": atlas_kv.api,
}


@dataclass
class FakeEngines:
    """Records engine calls as (name, args, kwargs) and answers from `returns`.

    A return is a value (returned as is), an exception instance (raised) or a callable
    (called with the same arguments; its result is returned).
    """

    calls: list[tuple[str, tuple, dict]] = field(default_factory=list)
    returns: dict[str, object] = field(default_factory=dict)

    def _handler(self, name: str) -> Callable[..., Any]:
        def handle(*args: Any, **kwargs: Any) -> Any:
            self.calls.append((name, args, kwargs))
            reply = self.returns[name]
            if isinstance(reply, BaseException):
                raise reply
            if callable(reply):
                return reply(*args, **kwargs)
            return reply

        return handle


@pytest.fixture
def stub_llm(monkeypatch: pytest.MonkeyPatch) -> Callable[[list[str | LLMError]], StubLLM]:
    """Factory: make(replies) selects the stub provider and installs a scripted StubLLM."""

    def make(replies: list[str | LLMError]) -> StubLLM:
        monkeypatch.setenv("SF_LLM_PROVIDER", "stub")
        stub = StubLLM(replies)
        monkeypatch.setattr(orchestrator.llm, "stub", stub)
        return stub

    return make


@pytest.fixture
def fake_engines(monkeypatch: pytest.MonkeyPatch) -> FakeEngines:
    """Patch the four engine functions; defaults are [] and NotImplementedError for lookup."""
    fakes = FakeEngines(
        returns={
            "search": [],
            "run_named": [],
            "top_anomalies": [],
            "lookup": NotImplementedError(atlas_kv.api.LOOKUP_NOT_IMPLEMENTED),
        }
    )
    for name, module in ENGINE_TARGETS.items():
        monkeypatch.setattr(module, name, fakes._handler(name))
    return fakes


@dataclass(frozen=True)
class CannedFlow:
    """One scripted question: LLM replies, engine returns and what the answer must show."""

    question: str
    replies: tuple[str, ...]
    returns: dict[str, object]
    expected_ids: tuple[str, ...]
    expected_route: tuple[str, ...]
    llm_calls: int


def plan_json(**fields: object) -> str:
    """A Plan reply with the schema defaults, overridden by `fields`."""
    plan = {
        "routes": [],
        "companies": [],
        "harmful": False,
        "sql_query": None,
        "start_date": None,
        "end_date": None,
        "limit": 10,
        "min_days_late": None,
    }
    return json.dumps({**plan, **fields})


def draft_json(answer: str, outcome: str = "answered") -> str:
    """A Draft reply."""
    return json.dumps({"outcome": outcome, "answer": answer})


APPLE_PASSAGE = Passage(
    context_id="0f3a9c1d2e4b5a69",
    ticker="AAPL",
    filing="10-K 2023",
    text=(
        "Total net sales were $383,285 million in 2023, compared to $394,328 million in 2022, "
        "a decrease of 3%."
    ),
    score=0.0325,
    row_ids=["0001-3f9a0c1d2e4b"],
)
LATE_ROWS = [
    {
        "ticker": "AAPL",
        "vendor_id": 17,
        "vendor_name": "Northwind Logistics",
        "late_count": 4,
        "avg_days_late": Decimal("21.50"),
        "max_days_late": 30,
        "late_amount": Decimal("48210.75"),
    },
    {
        "ticker": "AAPL",
        "vendor_id": 42,
        "vendor_name": "Contoso Supplies",
        "late_count": 2,
        "avg_days_late": Decimal("18.00"),
        "max_days_late": 19,
        "late_amount": Decimal("9120.00"),
    },
]
TESLA_HITS = [
    AnomalyHit(
        transaction_id="90211",
        ticker="TSLA",
        vendor_id=310,
        vendor_name="Volt Parts",
        amount=125000.0,
        invoice_date=date(2023, 11, 2),
        score=0.981,
        reasons=["Amount is 14.2x the median of recent invoices from this vendor"],
        model_version="gnn-v1",
    ),
    AnomalyHit(
        transaction_id="90388",
        ticker="TSLA",
        vendor_id=311,
        vendor_name="Range Components",
        amount=9950.0,
        invoice_date=date(2023, 11, 6),
        score=0.912,
        reasons=["Paid on a weekend"],
        model_version="gnn-v1",
    ),
]

CANNED: dict[Literal["rag", "sql", "anomaly"], CannedFlow] = {
    "rag": CannedFlow(
        question="What were Apple's total net sales in 2023?",
        replies=(
            plan_json(routes=["rag"], companies=["Apple"]),
            draft_json("Apple's total net sales were $383.3 billion in 2023 [E1]."),
        ),
        returns={"search": [APPLE_PASSAGE]},
        expected_ids=(APPLE_PASSAGE.context_id,),
        expected_route=("rag",),
        llm_calls=2,
    ),
    "sql": CannedFlow(
        question="Which vendors did Apple pay late in 2023?",
        replies=(
            plan_json(
                routes=["sql"],
                companies=["Apple"],
                sql_query="late_payments",
                start_date="2023-01-01",
                end_date="2023-12-31",
            ),
        ),
        returns={"run_named": LATE_ROWS},
        expected_ids=(
            "late_payments:AAPL:header",
            "late_payments:AAPL:17",
            "late_payments:AAPL:42",
        ),
        expected_route=("sql",),
        llm_calls=1,
    ),
    "anomaly": CannedFlow(
        question="Show the top anomalies for Tesla",
        replies=(plan_json(routes=["anomaly"], companies=["Tesla"]),),
        returns={"top_anomalies": TESLA_HITS},
        expected_ids=("90211", "90388"),
        expected_route=("anomaly",),
        llm_calls=1,
    ),
}


@pytest.fixture
def answer(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    """graph.answer replaced by a Recorder that returns the default reply."""
    recorder = Recorder()
    monkeypatch.setattr(graph, "answer", recorder)
    return recorder


@pytest.fixture
def stepped_clock(monkeypatch: pytest.MonkeyPatch) -> int:
    """The graph's step clock advanced STEP_MS per reading on each thread, so every traced step
    that runs records exactly STEP_MS, also while two tools run at once; returns STEP_MS."""
    readings = threading.local()

    def perf_counter() -> float:
        readings.now = getattr(readings, "now", 0.0) + STEP_MS / 1000
        return readings.now

    clock = SimpleNamespace(perf_counter=perf_counter, monotonic=time.monotonic)
    monkeypatch.setattr(graph, "time", clock)
    return STEP_MS


@pytest.fixture
def memory_graphs() -> graph.Graphs:
    """The graphs compiled over an in-memory checkpointer."""
    from langgraph.checkpoint.memory import InMemorySaver

    return graph.build_graphs(InMemorySaver())


@pytest.fixture
def app_client() -> Iterator[Any]:
    """A TestClient on the real app (lifespan run, in-memory checkpointer, no warm-up)."""
    from fastapi.testclient import TestClient
    from langgraph.checkpoint.memory import InMemorySaver

    from orchestrator.app import create_app

    app = create_app(checkpointer=InMemorySaver(), warm_up=False)
    with TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False) as client:
        yield client


def evidence_item(id: str, text: str, source: str = "rag", ticker: str | None = None) -> dict:
    """A minimal evidence item."""
    return {"id": id, "source": source, "ticker": ticker, "text": text}
