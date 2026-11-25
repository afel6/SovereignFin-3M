"""Runs knowledge-graph questions through the answering graph with the graph route on or off."""

from __future__ import annotations

import contextlib
import dataclasses
import json
import os
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from atlas_kv import api as kg_api
from database import queries
from evaluation.kg.questions import TEMPLATES, KGQuestion, gold_found
from orchestrator import graph, llm, routing
from orchestrator.api_contract import AskRequest
from rag_engine import api as rag_api
from rag_engine.store import RetrievalError
from rdl_engine import api as rdl_api

CONFIGS = ("kg_on", "kg_off")
DEADLINE_S = 88.0
CALLS_PER_QUESTION = 4  # two LLM calls per ask, two configs
BUDGET_SPENT = "The LLM call budget for this run is spent."
ANSWERED = "answered"
ERROR = "error"
NEUTRAL_PLAN = json.dumps(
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
NOT_FOUND_DRAFT = json.dumps({"outcome": "not_found", "answer": ""})


@dataclass(frozen=True)
class Outcome:
    """What one question gave under one configuration."""

    question_id: str
    relation: str
    config: str
    outcome: str
    route: tuple[str, ...]
    evidence_hit: bool
    answer_hit: bool
    error: str | None


class Counter:
    """Number of LLM calls made so far."""

    def __init__(self) -> None:
        self.used = 0


@contextmanager
def _patched(owner: object, name: str, make: Callable[[Callable], Callable]) -> Iterator[None]:
    original = getattr(owner, name)
    setattr(owner, name, make(original))
    try:
        yield
    finally:
        setattr(owner, name, original)


@contextmanager
def kg_disabled() -> Iterator[None]:
    """Make the router drop the knowledge-graph route."""

    def make(decide: Callable) -> Callable:
        def wrapped(*args: object, **kwargs: object) -> routing.Decision:
            decision = decide(*args, **kwargs)
            routes = tuple(route for route in decision.routes if route != "kg")
            return dataclasses.replace(decision, routes=routes)

        return wrapped

    with _patched(routing, "decide", make):
        yield


def _record(
    texts: list[str], original: Callable, to_texts: Callable[[object], list[str]]
) -> Callable:
    def wrapped(*args: object, **kwargs: object) -> object:
        result = original(*args, **kwargs)
        texts.extend(to_texts(result))  # list.extend is atomic under the GIL
        return result

    return wrapped


def _row_text(row: object) -> str:
    values = row.values() if isinstance(row, dict) else row
    return " ".join(str(value) for value in values)  # type: ignore[attr-defined]


def _fact_text(fact: kg_api.Fact) -> str:
    return f"{fact.head} {fact.relation} {fact.tail}"


@contextmanager
def evidence_recorder() -> Iterator[list[str]]:
    """Collect the text of every record the search tools return."""
    texts: list[str] = []
    wraps = (
        (rag_api, "search", lambda found: [p.text for p in found]),
        (kg_api, "lookup", lambda found: [_fact_text(f) for f in found]),
        (queries, "run_named", lambda rows: [_row_text(row) for row in rows]),
        (
            rdl_api,
            "top_anomalies",
            lambda hits: [" ".join([h.vendor_name, *h.reasons]) for h in hits],
        ),
    )
    originals = [(owner, name, getattr(owner, name)) for owner, name, _ in wraps]
    try:
        for owner, name, to_texts in wraps:
            setattr(owner, name, _record(texts, getattr(owner, name), to_texts))
        yield texts
    finally:
        for owner, name, original in originals:
            setattr(owner, name, original)


@contextmanager
def call_budget(max_calls: int) -> Iterator[Counter]:
    """Count every HTTP attempt to the LLM and refuse once `max_calls` have been made."""
    counter = Counter()
    lock = threading.Lock()

    def make(exchange: Callable) -> Callable:
        def wrapped(*args: object, **kwargs: object) -> object:
            with lock:
                if counter.used >= max_calls:
                    raise llm.LLMError("http", BUDGET_SPENT)
                counter.used += 1
            return exchange(*args, **kwargs)

        return wrapped

    with _patched(llm, "_exchange", make):
        yield counter


def _failure(question: KGQuestion, config: str, error: Exception, texts: list[str]) -> Outcome:
    name = error.kind if isinstance(error, llm.LLMError) else type(error).__name__
    hit = gold_found(question.gold, " ".join(texts))
    return Outcome(question.id, question.relation, config, ERROR, (), hit, False, name)


def ask(graphs: graph.Graphs, question: KGQuestion, config: str) -> Outcome:
    """Answer one question under one configuration and record what it found."""
    request = AskRequest(question=question.question, mode="cloud")
    with evidence_recorder() as texts:
        try:
            with kg_disabled() if config == "kg_off" else contextlib.nullcontext():
                response = graph.answer(graphs, request, time.monotonic() + DEADLINE_S)
        except (llm.LLMError, RetrievalError, queries.QueryError) as error:
            return _failure(question, config, error, texts)
    answered = response.outcome == ANSWERED
    return Outcome(
        question.id,
        question.relation,
        config,
        response.outcome,
        tuple(str(source) for source in response.route),
        gold_found(question.gold, " ".join(texts)),
        answered and gold_found(question.gold, response.answer),
        None,
    )


def run_retrieval(graphs: graph.Graphs, questions: list[KGQuestion]) -> list[Outcome]:
    """Ask every question in both configurations with a scripted LLM that gives no answer."""
    saved_env = os.environ.get("SF_LLM_PROVIDER")
    saved_stub = llm.stub
    outcomes: list[Outcome] = []
    try:
        os.environ["SF_LLM_PROVIDER"] = "stub"
        for question in questions:
            for config in CONFIGS:
                llm.stub = llm.StubLLM([NEUTRAL_PLAN, NOT_FOUND_DRAFT])
                outcomes.append(ask(graphs, question, config))
    finally:
        llm.stub = saved_stub
        if saved_env is None:
            os.environ.pop("SF_LLM_PROVIDER", None)
        else:
            os.environ["SF_LLM_PROVIDER"] = saved_env
    return outcomes


def sample(questions: list[KGQuestion], n: int) -> list[KGQuestion]:
    """The first `n` questions taking one relation after another, each in id order."""
    queues = [
        sorted((q for q in questions if q.relation == relation), key=lambda q: q.id)
        for relation in TEMPLATES
    ]
    picked: list[KGQuestion] = []
    for rank in range(max((len(queue) for queue in queues), default=0)):
        picked.extend(queue[rank] for queue in queues if rank < len(queue))
    return picked[: max(n, 0)]


def run_live(
    graphs: graph.Graphs,
    questions: list[KGQuestion],
    pace_s: float,
    max_calls: int,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[list[Outcome], int]:
    """Ask each question in both configurations with the real LLM, within a call budget."""
    outcomes: list[Outcome] = []
    first = True
    with call_budget(max_calls) as counter:
        for question in questions:
            if max_calls - counter.used < CALLS_PER_QUESTION:
                break
            for config in CONFIGS:
                if not first:
                    sleep(pace_s)
                first = False
                outcomes.append(ask(graphs, question, config))
    return outcomes, counter.used
