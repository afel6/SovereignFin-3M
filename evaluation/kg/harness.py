"""Runs knowledge-graph questions through the answering graph with the graph route on or off."""

from __future__ import annotations

import contextlib
import dataclasses
import json
import os
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field

from atlas_kv import api as kg_api
from database import queries
from evaluation.kg import scoring
from evaluation.kg.questions import TEMPLATES, KGQuestion, gold_found
from orchestrator import graph, llm, nodes, routing
from orchestrator.api_contract import AskRequest, AskResponse
from orchestrator.evidence import TOTAL_ROWS
from rag_engine import api as rag_api
from rag_engine.store import QDRANT_TIMEOUT, RetrievalError

CONFIGS = ("kg_on", "kg_off")
DEADLINE_S = 88.0
CALLS_PER_QUESTION = 4  # two LLM calls per ask, two configs
MAX_ATTEMPTS = 2
NONSENSE_QUERY = "hello"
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
    citations: tuple[str, ...] = ()
    answer: str = ""
    kg_relations: tuple[str, ...] = ()
    attempts: int = 1
    kg_facts: tuple[str, ...] = ()
    citation_texts: tuple[str, ...] = ()
    question: str = ""
    head: str = ""
    ticker: str | None = None
    gold: tuple[str, ...] = ()
    latency_ms: int | None = None  # the last attempt's graph.answer time; None = not recorded
    evidence: tuple[scoring.Record, ...] = ()  # every fact, SQL row and passage the tools returned
    citation_sources: tuple[str, ...] = ()  # same order as citations
    citation_tickers: tuple[str | None, ...] = ()
    lenient_evidence_hit: bool = False
    lenient_answer_hit: bool = False
    previous: Mapping[str, object] | None = None  # this ask's fields in an earlier run, if given


def cited_records(outcome: Outcome) -> list[scoring.Record]:
    """The cited evidence as records; a SQL citation id starts with its query name."""
    records = []
    for cid, source, ticker, text in zip(
        outcome.citations,
        outcome.citation_sources,
        outcome.citation_tickers,
        outcome.citation_texts,
        strict=True,
    ):
        name = cid.split(":", 1)[0] if source == scoring.SQL else cid
        records.append(scoring.Record(source, name, ticker, text))
    return records


def rescored(outcome: Outcome) -> Outcome:
    """The outcome with its four hit flags computed from its evidence and citations."""
    if outcome.error is not None:
        return dataclasses.replace(
            outcome,
            evidence_hit=False,
            answer_hit=False,
            lenient_evidence_hit=False,
            lenient_answer_hit=False,
        )
    asked = scoring.Asked(outcome.relation, outcome.head, outcome.ticker, outcome.gold)
    cited = cited_records(outcome)
    return dataclasses.replace(
        outcome,
        evidence_hit=scoring.evidence_hit(asked, outcome.evidence),
        answer_hit=scoring.answer_hit(asked, outcome.outcome, outcome.answer, cited),
        lenient_evidence_hit=scoring.evidence_hit(asked, outcome.evidence, lenient=True),
        lenient_answer_hit=scoring.answer_hit(
            asked, outcome.outcome, outcome.answer, cited, lenient=True
        ),
    )


@dataclass
class Evidence:
    """Everything the search tools returned during one ask."""

    records: list[scoring.Record] = field(default_factory=list)
    kg_relations: list[str] = field(default_factory=list)
    kg_facts: list[str] = field(default_factory=list)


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


def _record(original: Callable, sink: Callable[[object, tuple, dict], None]) -> Callable:
    def wrapped(*args: object, **kwargs: object) -> object:
        result = original(*args, **kwargs)
        sink(result, args, kwargs)
        return result

    return wrapped


def _row_text(row: Mapping[str, object]) -> str:
    return " ".join(str(value) for key, value in row.items() if key != TOTAL_ROWS)


def _fact_text(fact: kg_api.Fact) -> str:
    return f"{fact.head} {fact.relation} {fact.tail}"


def _query_call(args: tuple, kwargs: dict) -> tuple[str, str | None]:
    """The query name and the ticker parameter (as text) of a run_named call."""
    name = args[0] if args else kwargs["name"]
    params = args[1] if len(args) > 1 else kwargs.get("params") or {}
    ticker = params.get("ticker")
    return str(name), None if ticker is None else str(ticker)


def _sinks(
    evidence: Evidence,
) -> tuple[tuple[object, str, Callable[[object, tuple, dict], None]], ...]:
    def passages(found: list, args: tuple, kwargs: dict) -> None:
        evidence.records.extend(
            scoring.Record(scoring.RAG, p.context_id, p.ticker, p.text) for p in found
        )

    def facts(found: list[kg_api.Fact], args: tuple, kwargs: dict) -> None:
        evidence.records.extend(
            scoring.Record(scoring.KG, f.relation, None, _fact_text(f)) for f in found
        )
        evidence.kg_facts.extend(_fact_text(f) for f in found)
        evidence.kg_relations.extend(f.relation for f in found)

    def rows(found: list[dict], args: tuple, kwargs: dict) -> None:
        name, ticker = _query_call(args, kwargs)
        evidence.records.extend(
            scoring.Record(scoring.SQL, name, ticker, _row_text(r)) for r in found
        )

    return (
        (rag_api, "search", passages),
        (kg_api, "lookup", facts),
        (queries, "run_named", rows),
    )


@contextmanager
def evidence_recorder() -> Iterator[Evidence]:
    """Collect every record the search tools return and the facts' relations."""
    evidence = Evidence()
    wraps = _sinks(evidence)
    originals = [(owner, name, getattr(owner, name)) for owner, name, _ in wraps]
    try:
        for owner, name, sink in wraps:
            setattr(owner, name, _record(getattr(owner, name), sink))
        yield evidence
    finally:
        for owner, name, original in originals:
            setattr(owner, name, original)


@contextmanager
def call_budget(
    max_calls: int,
    pace_s: float = 0.0,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> Iterator[Counter]:
    """Count LLM attempts, refuse past `max_calls`, and space attempts `pace_s` apart.

    The count and the refusal sit at the HTTP exchange; the wait sits around the whole attempt, so
    it never runs inside the attempt's time limit.
    """
    counter = Counter()
    count_lock = threading.Lock()
    attempt_lock = threading.Lock()
    last_end: float | None = None

    def count(exchange: Callable) -> Callable:
        def wrapped(*args: object, **kwargs: object) -> object:
            with count_lock:
                if counter.used >= max_calls:
                    raise llm.LLMError("http", BUDGET_SPENT)
                counter.used += 1
            return exchange(*args, **kwargs)

        return wrapped

    def pace(attempt: Callable) -> Callable:
        def wrapped(*args: object, **kwargs: object) -> object:
            nonlocal last_end
            with attempt_lock:  # one attempt at a time, paced from the end of the last one
                if last_end is not None and (elapsed := clock() - last_end) < pace_s:
                    sleep(pace_s - elapsed)
                try:
                    return attempt(*args, **kwargs)
                finally:
                    last_end = clock()

        return wrapped

    with _patched(llm, "_exchange", count), _patched(llm, "_attempt", pace):
        yield counter


def _outcome(
    question: KGQuestion,
    config: str,
    evidence: Evidence,
    latency_ms: int,
    attempts: int,
    **fields: object,
) -> Outcome:
    return rescored(
        Outcome(
            question_id=question.id,
            relation=question.relation,
            config=config,
            evidence_hit=False,
            answer_hit=False,
            kg_relations=tuple(evidence.kg_relations),
            attempts=attempts,
            kg_facts=tuple(evidence.kg_facts),
            question=question.question,
            head=question.head,
            ticker=question.ticker,
            gold=tuple(question.gold),
            latency_ms=latency_ms,
            evidence=tuple(evidence.records),
            **fields,  # type: ignore[arg-type]
        )
    )


def _failure(
    question: KGQuestion,
    config: str,
    error: Exception,
    evidence: Evidence,
    attempts: int,
    latency_ms: int,
) -> Outcome:
    name = error.kind if isinstance(error, llm.LLMError) else type(error).__name__
    return _outcome(
        question,
        config,
        evidence,
        latency_ms,
        attempts,
        outcome=ERROR,
        route=(),
        error=name,
    )


def _attempt(
    graphs: graph.Graphs, question: KGQuestion, config: str
) -> tuple[AskResponse | Exception, Evidence, float]:
    """One ask with its own evidence and its time in ms; an expected failure is returned."""
    request = AskRequest(question=question.question, mode="cloud")
    with evidence_recorder() as evidence:
        started = time.perf_counter()
        try:
            with kg_disabled() if config == "kg_off" else contextlib.nullcontext():
                result = graph.answer(graphs, request, time.monotonic() + DEADLINE_S)
        except (llm.LLMError, RetrievalError, queries.QueryError) as error:
            result = error
        return result, evidence, (time.perf_counter() - started) * 1000


def _timed_out(result: object) -> bool:
    return isinstance(result, RetrievalError) and str(result) == QDRANT_TIMEOUT


def ask(
    graphs: graph.Graphs,
    question: KGQuestion,
    config: str,
    before: Callable[[], None] | None = None,
) -> Outcome:
    """Answer one question under one configuration, asking once more after a Qdrant timeout.

    The outcome holds only what the last attempt found, and that attempt's time.
    """
    attempts = 0
    while True:
        attempts += 1
        if before is not None:
            before()
        response, evidence, elapsed_ms = _attempt(graphs, question, config)
        if not _timed_out(response) or attempts == MAX_ATTEMPTS:
            break
    latency_ms = round(elapsed_ms)
    if isinstance(response, Exception):
        return _failure(question, config, response, evidence, attempts, latency_ms)
    return _outcome(
        question,
        config,
        evidence,
        latency_ms,
        attempts,
        outcome=response.outcome,
        route=tuple(str(source) for source in response.route),
        error=None,
        citations=tuple(c.id for c in response.citations),
        answer=response.answer,
        citation_texts=tuple(c.text for c in response.citations),
        citation_sources=tuple(str(c.source) for c in response.citations),
        citation_tickers=tuple(c.ticker for c in response.citations),
    )


def _fresh_stub() -> None:
    llm.stub = llm.StubLLM([NEUTRAL_PLAN, NOT_FOUND_DRAFT])


def run_retrieval(
    graphs: graph.Graphs,
    questions: list[KGQuestion],
    on_outcome: Callable[[Outcome], None] | None = None,
) -> list[Outcome]:
    """Ask every question in both configurations with a scripted LLM that gives no answer."""
    saved_env = os.environ.get("SF_LLM_PROVIDER")
    saved_stub = llm.stub
    outcomes: list[Outcome] = []
    try:
        os.environ["SF_LLM_PROVIDER"] = "stub"
        for question in questions:
            for config in CONFIGS:
                outcome = ask(graphs, question, config, before=_fresh_stub)
                outcomes.append(outcome)
                if on_outcome is not None:
                    on_outcome(outcome)
    finally:
        llm.stub = saved_stub
        if saved_env is None:
            os.environ.pop("SF_LLM_PROVIDER", None)
        else:
            os.environ["SF_LLM_PROVIDER"] = saved_env
    return outcomes


def _group_order(questions: list[KGQuestion]) -> list[list[KGQuestion]]:
    groups: dict[tuple[str, str], list[KGQuestion]] = {}
    for q in sorted(questions, key=lambda q: q.id):
        if q.relation in TEMPLATES:
            groups.setdefault((q.head, q.relation), []).append(q)
    relations = list(TEMPLATES)
    companies = sorted({head for head, _ in groups})
    order = []
    for k in range(len(relations)):
        for i, company in enumerate(companies):
            group = groups.get((company, relations[(i + k) % len(relations)]))
            if group:
                order.append(group)
    return order


def sample(questions: list[KGQuestion], n: int) -> list[KGQuestion]:
    """The first `n` questions: one rewording of every group before any second one."""
    order = _group_order(questions)
    picked: list[KGQuestion] = []
    for p in range(max((len(group) for group in order), default=0)):
        picked.extend(
            group[(g + p) % len(group)] for g, group in enumerate(order) if p < len(group)
        )
    return picked[: max(n, 0)]


def run_live(
    graphs: graph.Graphs,
    questions: list[KGQuestion],
    pace_s: float,
    max_calls: int,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    on_outcome: Callable[[Outcome], None] | None = None,
) -> tuple[list[Outcome], int]:
    """Ask each question in both configurations with the real LLM, within a call budget."""
    outcomes: list[Outcome] = []
    with call_budget(max_calls, pace_s, sleep, clock) as counter:
        for question in questions:
            if max_calls - counter.used < CALLS_PER_QUESTION:
                break
            for config in CONFIGS:
                outcome = ask(graphs, question, config)
                outcomes.append(outcome)
                if on_outcome is not None:
                    on_outcome(outcome)
    return outcomes, counter.used


def nonsense_control(questions: list[KGQuestion]) -> dict[str, tuple[int, int]]:
    """Per relation: (groups whose gold a lookup for a nonsense query returns, groups)."""
    groups = {(q.head, q.ticker, q.relation): q.gold for q in questions}
    counts: dict[str, tuple[int, int]] = {}
    for (_, ticker, relation), gold in groups.items():
        facts = kg_api.lookup(NONSENSE_QUERY, [ticker] if ticker else None, nodes.KG_K)
        hit = gold_found(gold, " ".join(_fact_text(f) for f in facts))
        hits, total = counts.get(relation, (0, 0))
        counts[relation] = (hits + hit, total + 1)
    return counts
