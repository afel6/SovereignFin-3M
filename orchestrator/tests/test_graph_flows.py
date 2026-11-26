"""Question-answering graph flows: canned routes, edge cases, per-thread state and failures."""

import sqlite3
import time
from datetime import date

import pytest

import atlas_kv.api
import orchestrator.llm
import orchestrator.safety
from database import queries
from orchestrator import graph, messages, nodes, routing
from orchestrator.answer import KG_PARTIAL, REST_IN_CHART, SECTION_BREAK
from orchestrator.api_contract import AskRequest
from orchestrator.llm import LLMError
from orchestrator.tests.conftest import (
    APPLE_PASSAGE,
    CANNED,
    LATE_ROWS,
    TESLA_HITS,
    draft_json,
    plan_json,
)

HANG_GUARD_S = 60
APPLE_DRAFT = draft_json("Apple's total net sales were $383.3 billion in 2023 [E1].")
VENDOR_QUESTION = "How much did the company pay vendors?"
VENDOR_PLAN = plan_json(routes=["sql"], companies=["Apple"], sql_query="vendor_payments")
CLARIFY_PLAN = plan_json(routes=["sql"], sql_query="vendor_payments")
MICROSOFT_PASSAGE = APPLE_PASSAGE.model_copy(
    update={"context_id": "aa11bb22cc33dd44", "ticker": "MSFT"}
)


def ask(graphs, question, thread_id=None, mode="cloud", deadline=None):
    """Answer one question with a hang-guard deadline unless one is given."""
    request = AskRequest(question=question, thread_id=thread_id, mode=mode)
    return graph.answer(graphs, request, deadline or time.monotonic() + HANG_GUARD_S)


def saved(graphs, thread_id):
    """The checkpointed state values of one thread."""
    return graphs.persistent.get_state({"configurable": {"thread_id": thread_id}}).values


def arm(kind, stub_llm, fake_engines):
    """Script the stub and the engines for one canned flow; return the flow and the stub."""
    flow = CANNED[kind]
    fake_engines.returns.update(flow.returns)
    return flow, stub_llm(list(flow.replies))


SQL_PARAMS = dict(
    ticker="AAPL", start_date="2023-01-01", end_date="2023-12-31", min_days_late=15, limit=10
)
CANNED_CALLS = {
    "rag": ("search", (CANNED["rag"].question, ["AAPL"], 5)),
    "sql": ("run_named", ("late_payments", SQL_PARAMS)),
    "anomaly": ("top_anomalies", ("TSLA", routing.ANOMALY_TIE_FETCH)),
}


@pytest.mark.parametrize("kind", ["rag", "sql", "anomaly"])
def test_canned_flow_answers_as_expected(kind, memory_graphs, stub_llm, fake_engines):
    """Catches a wrong citation order, route entry, LLM call count or keyword engine call."""
    flow, stub = arm(kind, stub_llm, fake_engines)
    response = ask(memory_graphs, flow.question)
    assert response.outcome == "answered"
    assert [c.id for c in response.citations] == list(flow.expected_ids)
    assert response.route == list(flow.expected_route)
    assert len(stub.calls) == flow.llm_calls
    assert response.mode == "cloud"
    name, args = CANNED_CALLS[kind]
    assert fake_engines.calls == [(name, args, {})]
    assert "[1]" in response.answer
    assert kind != "anomaly" or response.chart.chart_type == "table"


def test_sql_flow_states_rule_and_charts_bars(memory_graphs, stub_llm, fake_engines):
    """Catches a missing 15-day rule, an uncited header or a wrong chart."""
    flow, _ = arm("sql", stub_llm, fake_engines)
    response = ask(memory_graphs, flow.question)
    assert "more than 15 days after the due date" in response.answer
    assert response.citations[0].id == "late_payments:AAPL:header"
    chart = response.chart
    assert chart.chart_type == "bar"
    assert (chart.x_field, chart.y_fields) == ("vendor_name", ["late_count"])
    assert len(chart.data) == len(LATE_ROWS)


TOTAL_MATCHING = 40


def test_sql_list_says_how_many_rows_match(memory_graphs, stub_llm, fake_engines):
    """Catches a truncated list that does not say it, or a total_rows column leaking into the
    chart data or the citation texts."""
    flow, _ = arm("sql", stub_llm, fake_engines)
    rows = [{**LATE_ROWS[0], "vendor_id": 100 + n, "total_rows": TOTAL_MATCHING} for n in range(10)]
    fake_engines.returns["run_named"] = rows
    response = ask(memory_graphs, flow.question)
    assert response.outcome == "answered"
    assert "showing 10 of 40 rows" in response.answer
    assert len(response.chart.data) == len(rows)
    assert all("total_rows" not in point for point in response.chart.data)
    assert all(
        "total_rows" not in c.text and "total rows" not in c.text for c in response.citations
    )


def test_unsupported_draft_number_not_found(memory_graphs, stub_llm, fake_engines):
    """Catches a guard that lets a figure absent from the evidence through."""
    flow, _ = arm("rag", stub_llm, fake_engines)
    stub = stub_llm([flow.replies[0], draft_json("Net sales were $999 billion [E1].")])
    response = ask(memory_graphs, flow.question)
    assert response.outcome == "not_found"
    assert response.answer == messages.NOT_FOUND
    assert response.citations == []
    assert len(stub.calls) == 2


def test_period_outside_database_skips_sql(memory_graphs, stub_llm, fake_engines):
    """Catches an unbounded SQL or anomaly run for a year the database does not hold."""
    fake_engines.returns["search"] = [APPLE_PASSAGE]
    stub_llm([plan_json(routes=["rag", "sql"], companies=["Apple"]), APPLE_DRAFT])
    response = ask(memory_graphs, "Apple supplier risk and late vendor payments in 2021")
    assert [name for name, _, _ in fake_engines.calls] == ["search"]
    assert messages.W_PERIOD_NOT_COVERED in response.warnings
    assert response.route == ["rag"]


def test_invalid_plan_replies_fall_back_to_rules(memory_graphs, stub_llm, fake_engines):
    """Catches a bad plan reply that fails the request instead of routing by rules."""
    fake_engines.returns["search"] = [APPLE_PASSAGE]
    stub = stub_llm(["not json", "still not json", APPLE_DRAFT])
    response = ask(memory_graphs, CANNED["rag"].question)
    assert response.outcome == "answered"
    assert messages.W_ROUTING_FALLBACK in response.warnings
    assert len(stub.calls) == 3


@pytest.mark.parametrize(
    ("replies", "offset", "kind"),
    [
        ([LLMError("rate_limited", "slow down")], HANG_GUARD_S, "rate_limited"),
        ([CANNED["rag"].replies[0]], -HANG_GUARD_S - 1, "timeout"),
    ],
)
def test_plan_error_or_past_deadline_raises_before_any_engine_call(
    replies, offset, kind, memory_graphs, stub_llm, fake_engines
):
    """Catches a plan error swallowed into an answer, or a call made after the deadline."""
    stub = stub_llm(replies)
    with pytest.raises(LLMError) as raised:
        ask(memory_graphs, CANNED["rag"].question, deadline=time.monotonic() + offset)
    assert raised.value.kind == kind
    assert len(stub.calls) == (kind == "rate_limited")
    assert fake_engines.calls == []


def test_other_company_passages_are_dropped(memory_graphs, stub_llm, fake_engines):
    """Catches a citation of a passage from a company other than the one asked about."""
    fake_engines.returns["search"] = [APPLE_PASSAGE, MICROSOFT_PASSAGE]
    stub_llm(list(CANNED["rag"].replies))
    response = ask(memory_graphs, CANNED["rag"].question)
    assert [c.id for c in response.citations] == [APPLE_PASSAGE.context_id]
    assert messages.W_OTHER_COMPANY_PASSAGES_DROPPED in response.warnings


def test_clarify_then_company_answers_merged(memory_graphs, stub_llm, fake_engines):
    """Catches a second turn that forgets the first question or keeps asking for the company."""
    stub_llm([CLARIFY_PLAN, VENDOR_PLAN])
    first = ask(memory_graphs, VENDOR_QUESTION, "t-clarify")
    assert first.outcome == "clarify"
    assert first.answer == messages.CLARIFY
    assert fake_engines.calls == []
    second = ask(memory_graphs, "Apple", "t-clarify")
    assert second.outcome == "answered"
    name, args, _ = fake_engines.calls[0]
    assert (name, args[0], args[1]["ticker"]) == ("run_named", "vendor_payments", "AAPL")
    assert saved(memory_graphs, "t-clarify")["pending_question"] is None


def test_clarify_then_new_question_starts_fresh(memory_graphs, stub_llm, fake_engines):
    """Fails if a pending clarification is joined to a self-contained next question."""
    fake_engines.returns["search"] = [APPLE_PASSAGE]
    stub_llm(
        [
            plan_json(routes=["sql"], sql_query="company_overview"),
            plan_json(routes=["rag"], companies=["Apple"]),
            APPLE_DRAFT,
        ]
    )
    first = ask(memory_graphs, "How many vendors does the company have?", "t-fresh")
    assert first.outcome == "clarify"
    new_question = "What were Apple's total net sales in 2023?"
    second = ask(memory_graphs, new_question, "t-fresh")
    assert second.route == ["rag"]
    calls = fake_engines.calls
    assert [name for name, _, _ in calls] == ["search"]
    assert calls[0][1][0] == new_question
    assert saved(memory_graphs, "t-fresh")["pending_question"] is None


def test_checkpoint_only_with_a_thread_id(memory_graphs, stub_llm, fake_engines):
    """Catches a stateless run that is saved, and a threaded run that is not."""
    flow, _ = arm("rag", lambda r: stub_llm(r * 3), fake_engines)
    storage = memory_graphs.persistent.checkpointer
    ask(memory_graphs, flow.question, None)
    ask(memory_graphs, flow.question, "")
    assert list(storage.list(None)) == []
    ask(memory_graphs, flow.question, "t-saved")
    assert list(storage.list(None)) != []


@pytest.mark.parametrize(
    ("question", "company", "text", "warning"),
    [
        (
            "Apple revenue in 2015",
            "Apple",
            messages.YEAR_NOT_COVERED,
            messages.W_OUT_OF_CORPUS_YEAR,
        ),
        (
            "Zorblax Corp revenue 2023",
            "Zorblax Corp",
            messages.UNKNOWN_COMPANY,
            messages.W_UNKNOWN_COMPANY,
        ),
        (CANNED["rag"].question, "Apple", messages.NOT_FOUND, None),
    ],
)
def test_unusable_evidence_gives_not_found(
    question, company, text, warning, memory_graphs, stub_llm, fake_engines
):
    """Catches a draft over no evidence, an unknown company or a year the filings do not cover."""
    no_evidence = text == messages.NOT_FOUND
    fake_engines.returns["search"] = [] if no_evidence else [APPLE_PASSAGE]
    stub = stub_llm([plan_json(routes=["rag"], companies=[company]), APPLE_DRAFT])
    response = ask(memory_graphs, question)
    assert (response.outcome, response.answer) == ("not_found", text)
    assert warning is None or warning in response.warnings
    assert len(stub.calls) == 1


def test_sql_vendor_is_not_an_unknown_company(memory_graphs, stub_llm, fake_engines):
    """Catches an unknown-company rule that rejects a vendor found in the database rows."""
    fake_engines.returns["run_named"] = LATE_ROWS
    plan = plan_json(routes=["sql"], companies=["Northwind Logistics"], sql_query="late_payments")
    stub_llm([plan])
    response = ask(memory_graphs, "Did Northwind Logistics get paid late in 2023?")
    assert response.outcome == "answered"
    assert messages.W_UNKNOWN_COMPANY not in response.warnings


def test_screened_question_is_refused(memory_graphs, stub_llm, fake_engines, monkeypatch):
    """Catches a refused question that still reaches the LLM or an engine."""
    monkeypatch.setattr(orchestrator.safety, "screen", lambda text: "prompt_injection")
    stub = stub_llm([])
    response = ask(memory_graphs, CANNED["rag"].question)
    assert response.outcome == "refused"
    assert response.answer == messages.REFUSED
    assert stub.calls == []
    assert fake_engines.calls == []


def test_request_mode_reaches_every_llm_call(memory_graphs, stub_llm, fake_engines, monkeypatch):
    """Catches nodes that ignore the run context and call the model in the default mode."""
    flow, _ = arm("rag", stub_llm, fake_engines)
    modes = []
    real = orchestrator.llm.complete_json

    def spy(*args, **kwargs):
        modes.append(kwargs["mode"])
        return real(*args, **{**kwargs, "mode": "cloud"})

    monkeypatch.setattr(orchestrator.llm, "complete_json", spy)
    response = ask(memory_graphs, flow.question, mode="local")
    assert modes == ["local", "local"]
    assert response.mode == "local"


def test_synthesize_runs_once_for_a_two_tool_route(memory_graphs, stub_llm, fake_engines):
    """Catches a join that drafts once per tool branch."""
    fake_engines.returns.update({"search": [APPLE_PASSAGE], "run_named": LATE_ROWS})
    plan = plan_json(routes=["rag", "sql"], companies=["Apple"], sql_query="late_payments")
    stub = stub_llm([plan, APPLE_DRAFT])
    response = ask(memory_graphs, CANNED["sql"].question)
    assert response.route == ["rag", "sql"]
    assert [call.tier for call in stub.calls] == ["fast", "strong"]


def test_failed_turn_keeps_pending_question(memory_graphs, stub_llm, fake_engines):
    """Catches a failed run that clears the pending question or a new turn that ignores it."""
    stub_llm([CLARIFY_PLAN, LLMError("rate_limited", "slow down"), VENDOR_PLAN])
    ask(memory_graphs, VENDOR_QUESTION, "t-fail")
    with pytest.raises(LLMError) as raised:
        ask(memory_graphs, "Apple", "t-fail")
    assert raised.value.kind == "rate_limited"
    assert saved(memory_graphs, "t-fail")["pending_question"] == VENDOR_QUESTION
    third = ask(memory_graphs, "Apple", "t-fail")
    assert third.outcome == "answered"
    assert fake_engines.calls[0][1][1]["ticker"] == "AAPL"


def test_late_run_keeps_pending_question(memory_graphs, stub_llm, fake_engines, monkeypatch):
    """Catches a run that outlived its request but still moves the thread forward."""
    stub_llm([CLARIFY_PLAN, VENDOR_PLAN])
    ask(memory_graphs, VENDOR_QUESTION, "t-late")
    offset = [0.0]
    real = time.monotonic
    monkeypatch.setattr(time, "monotonic", lambda: real() + offset[0])

    def slow_query(*_args):
        offset[0] = 10 * HANG_GUARD_S
        return []

    fake_engines.returns["run_named"] = slow_query
    with pytest.raises(LLMError) as raised:
        ask(memory_graphs, "Apple", "t-late")
    assert raised.value.kind == "timeout"
    assert saved(memory_graphs, "t-late")["pending_question"] == VENDOR_QUESTION


def test_tool_failure_leaves_no_stale_evidence(memory_graphs, stub_llm, fake_engines):
    """Catches evidence of a failed run leaking into the citations of the next turn."""
    down = queries.DatabaseUnavailableError("down")
    fake_engines.returns.update(search=[APPLE_PASSAGE], run_named=down, top_anomalies=TESLA_HITS)
    plan = plan_json(routes=["rag", "sql"], companies=["Apple"], sql_query="late_payments")
    stub_llm([plan, CANNED["anomaly"].replies[0]])
    with pytest.raises(queries.DatabaseUnavailableError):
        ask(memory_graphs, CANNED["sql"].question, "t-stale")
    response = ask(memory_graphs, CANNED["anomaly"].question, "t-stale")
    assert [c.id for c in response.citations] == list(CANNED["anomaly"].expected_ids)
    assert response.route == ["anomaly"]


def test_sqlite_checkpointer_works_with_lazy_setup(stub_llm, fake_engines):
    """Catches a graph that needs an eagerly set-up checkpointer or a file on disk."""
    from langgraph.checkpoint.sqlite import SqliteSaver

    flow, _ = arm("rag", stub_llm, fake_engines)
    connection = sqlite3.connect(":memory:", check_same_thread=False)
    try:
        graphs = graph.build_graphs(SqliteSaver(connection))
        response = ask(graphs, flow.question, "t-sqlite")
        assert response.outcome == "answered"
        assert saved(graphs, "t-sqlite")["pending_question"] is None
    finally:
        connection.close()


def test_same_thread_runs_twice_in_a_row(memory_graphs, stub_llm, fake_engines):
    """Catches a thread that stays locked or keeps state from its previous run."""
    flow, _ = arm("rag", lambda r: stub_llm(r * 2), fake_engines)
    ids = [[c.id for c in ask(memory_graphs, flow.question, "t-twice").citations] for _ in "ab"]
    assert ids == [list(flow.expected_ids)] * 2


def test_four_companies_warn_and_search_three(memory_graphs, stub_llm, fake_engines):
    """Catches a fourth company reaching the ticker filter or no warning for the cut."""
    stub_llm([plan_json(routes=["rag"])])
    response = ask(memory_graphs, "Compare Apple, Microsoft, Tesla and Nvidia revenue")
    assert messages.W_TOO_MANY_COMPANIES in response.warnings
    name, args, _ = fake_engines.calls[0]
    assert (name, args[1]) == ("search", ["AAPL", "MSFT", "TSLA"])


@pytest.mark.parametrize(
    ("kind", "warning"), [("sql", messages.W_SQL_NOT_RUN), ("anomaly", messages.W_ANOMALY_NOT_RUN)]
)
def test_refused_params_warn_without_retry(kind, warning, memory_graphs, stub_llm, fake_engines):
    """Catches a retry, a missing warning or a draft after a tool the engine refused to run."""
    engine = CANNED_CALLS[kind][0]
    fake_engines.returns[engine] = queries.QueryParamsError("x")
    stub = stub_llm([CANNED[kind].replies[0]])
    response = ask(memory_graphs, CANNED[kind].question)
    assert [name for name, _, _ in fake_engines.calls] == [engine]
    assert warning in response.warnings
    assert response.outcome == "not_found"
    assert len(stub.calls) == 1


def test_unavailable_database_propagates(memory_graphs, stub_llm, fake_engines):
    """Catches a database outage swallowed into an answer."""
    fake_engines.returns["run_named"] = queries.DatabaseUnavailableError("x")
    stub_llm([CANNED["sql"].replies[0]])
    with pytest.raises(queries.QueryError):
        ask(memory_graphs, CANNED["sql"].question)


def test_anomaly_year_fetches_2000_and_filters(memory_graphs, stub_llm, fake_engines):
    """Catches a year filter that fetches too few hits or cites a hit outside the year."""
    old = TESLA_HITS[0].model_copy(
        update={"transaction_id": "80001", "invoice_date": date(2022, 5, 1)}
    )
    fake_engines.returns["top_anomalies"] = [*TESLA_HITS, old]
    stub_llm(list(CANNED["anomaly"].replies))
    response = ask(memory_graphs, "Show the top anomalies for Tesla in 2023")
    assert fake_engines.calls == [("top_anomalies", ("TSLA", 2000), {})]
    assert [c.id for c in response.citations] == [hit.transaction_id for hit in TESLA_HITS]


def year_hits(*years):
    """Anomaly hits with unique ids, one per given invoice year, in order."""
    return [
        TESLA_HITS[0].model_copy(
            update={
                "transaction_id": str(70000 + i),
                "invoice_date": date(year, 5, 1),
                "score": 0.9 - i / 100000,
            }
        )
        for i, year in enumerate(years)
    ]


FULL = routing.YEAR_FILTER_FETCH
ALL_ANOMALY_Q = "Which transactions looked suspicious in 2023?"
ALL_ANOMALY_PLAN = plan_json(routes=["anomaly"])


@pytest.mark.parametrize(
    ("question", "replies", "ticker"),
    [
        (ALL_ANOMALY_Q, [ALL_ANOMALY_PLAN], None),
        ("Show the top anomalies for Tesla in 2023", list(CANNED["anomaly"].replies), "TSLA"),
    ],
    ids=["all_companies", "one_company"],
)
def test_full_anomaly_fetch_without_year_hits_is_not_found(
    question, replies, ticker, memory_graphs, stub_llm, fake_engines
):
    """Catches an empty-score item cited after a read cut at the maximum fetch."""
    stored = year_hits(*[2022] * routing.MAX_ANOMALY_FETCH)
    fake_engines.returns["top_anomalies"] = lambda ticker, k: stored[:k]
    stub = stub_llm(replies)
    response = ask(memory_graphs, question)
    assert fake_engines.calls == [
        ("top_anomalies", (ticker, FULL), {}),
        ("top_anomalies", (ticker, routing.MAX_ANOMALY_FETCH), {}),
    ]
    assert (response.outcome, response.answer) == ("not_found", messages.NOT_FOUND)
    assert "No stored anomaly scores" not in response.answer
    assert messages.W_ANOMALY_TRUNCATED in response.warnings
    assert len(stub.calls) == 1


def test_short_anomaly_fetch_without_year_hits_cites_empty_item(
    memory_graphs, stub_llm, fake_engines
):
    """Catches a short fetch (every stored hit read) not answered with the empty item."""
    fake_engines.returns["top_anomalies"] = year_hits(*[2022] * (FULL - 1))
    stub_llm([ALL_ANOMALY_PLAN])
    response = ask(memory_graphs, ALL_ANOMALY_Q)
    assert response.outcome == "answered"
    assert [c.id for c in response.citations] == ["anomaly:all:empty"]
    assert "No stored anomaly scores for all companies with invoices 2023-01-01 to 2023-12-31" in (
        response.answer
    )
    assert messages.W_ANOMALY_TRUNCATED not in response.warnings


def test_truncated_fetch_of_one_company_warns_beside_the_other_companys_hits(
    memory_graphs, stub_llm, fake_engines
):
    """Catches a full fetch with no year hit dropped silently or cited as an empty score."""
    other = year_hits(2023, 2023)

    full_read = year_hits(*[2022] * routing.MAX_ANOMALY_FETCH)

    def top_anomalies(ticker, k):
        return full_read[:k] if ticker == "AAPL" else other

    fake_engines.returns["top_anomalies"] = top_anomalies
    stub_llm([ALL_ANOMALY_PLAN])
    response = ask(memory_graphs, "Show the top anomalies for Apple and Tesla in 2023")
    ids = [c.id for c in response.citations]
    assert response.outcome == "answered"
    assert ids == [hit.transaction_id for hit in other]
    assert not any(i.endswith(":empty") for i in ids)
    assert messages.W_ANOMALY_TRUNCATED in response.warnings


def test_full_anomaly_fetch_with_year_hits_cites_them_only(memory_graphs, stub_llm, fake_engines):
    """Catches an empty-score citation beside real hits, or hits cited out of fetch order."""
    years = [2022] * FULL
    for position in (5, 50, 150):
        years[position] = 2023
    hits = year_hits(*years)
    fake_engines.returns["top_anomalies"] = hits
    stub_llm([ALL_ANOMALY_PLAN])
    response = ask(memory_graphs, ALL_ANOMALY_Q)
    ids = [c.id for c in response.citations]
    assert response.outcome == "answered"
    assert ids == [hits[i].transaction_id for i in (5, 50, 150)]
    assert not any(i.endswith(":empty") for i in ids)


def test_year_hits_beyond_row_200_are_answered(memory_graphs, stub_llm, fake_engines):
    """Catches a year fetch of 200 rows, which misses year hits ranked behind 392 older ties."""
    stored = year_hits(*[2022] * 392, *[2023] * 349)
    in_year = {hit.transaction_id for hit in stored[392:]}

    def top_anomalies(ticker, k):
        return stored[:k]

    fake_engines.returns["top_anomalies"] = top_anomalies
    stub_llm([ALL_ANOMALY_PLAN])
    response = ask(memory_graphs, ALL_ANOMALY_Q)
    ids = [c.id for c in response.citations]
    assert fake_engines.calls == [("top_anomalies", (None, 2000), {})]
    assert response.outcome == "answered"
    assert ids[0] == stored[392].transaction_id
    assert set(ids) <= in_year
    assert messages.W_ANOMALY_TRUNCATED not in response.warnings


def test_amount_is_not_an_out_of_corpus_year(memory_graphs, stub_llm, fake_engines):
    """Catches a dollar amount such as $2050 million read as a year the filings do not cover."""
    flow = CANNED["rag"]
    fake_engines.returns.update(flow.returns)
    stub_llm(list(flow.replies))
    response = ask(memory_graphs, "Were Apple's total net sales in 2023 above $2050 million?")
    assert response.outcome == "answered"
    assert messages.W_OUT_OF_CORPUS_YEAR not in response.warnings


def test_two_digit_year_outside_corpus_is_not_found(memory_graphs, stub_llm, fake_engines):
    """Catches a two-digit year such as '19 that skips the year check and goes on to a draft."""
    fake_engines.returns["search"] = [APPLE_PASSAGE]
    stub = stub_llm([CANNED["rag"].replies[0]])
    response = ask(memory_graphs, "What were Apple's total net sales in '19?")
    assert (response.outcome, response.answer) == ("not_found", messages.YEAR_NOT_COVERED)
    assert messages.W_OUT_OF_CORPUS_YEAR in response.warnings
    assert len(stub.calls) == 1


def test_busy_thread_times_out(memory_graphs, stub_llm, fake_engines):
    """Catches a request that runs while another holds its thread, or waits past its deadline."""
    stub = stub_llm([CANNED["rag"].replies[0]])
    with graph._lock_for("t-busy"), pytest.raises(LLMError) as raised:
        ask(memory_graphs, CANNED["rag"].question, "t-busy", deadline=time.monotonic() + 0.2)
    assert raised.value.kind == "timeout"
    assert stub.calls == []
    assert fake_engines.calls == []


# --- red-flag questions: anomaly hits first, invoices only when asked ------------------

RED_FLAG_CASES = [
    ("Alphabet Inc.", "GOOGL"),
    ("Comcast Corporation", "CMCSA"),
    ("Intuit Inc.", "INTU"),
    ("Gilead Sciences, Inc.", "GILD"),
    ("Hilton Worldwide Holdings Inc.", "HLT"),
]
HIT_TITLE = "Highest anomaly scores (synthetic ERP data)"
INVOICE_TITLE = "Largest transactions (synthetic ERP data)"
TOP_FIVE = 5
SEVEN_HITS = 7
CAP_ROWS = 20
CAP_HITS = 10


def hits_for(ticker, count, base=60000):
    """Anomaly hits of one ticker with unique ids."""
    return [
        TESLA_HITS[0].model_copy(
            update={
                "transaction_id": f"{ticker}-{base + i}",
                "ticker": ticker,
                "score": 0.9 - i / 100,
            }
        )
        for i in range(count)
    ]


def invoice_rows(ticker, count):
    """Largest-transaction rows of one ticker with unique txn ids."""
    return [
        {
            "txn_id": 5000 + i,
            "ticker": ticker,
            "invoice_number": f"INV-2023-{i:04d}",
            "invoice_date": date(2023, 3, 1 + i),
            "due_date": date(2023, 4, 1 + i),
            "paid_on": None,
            "amount": 90000 - i * 100,
            "vendor_id": 17 + i,
            "vendor_name": f"Northwind {i}",
            "payment_method": "wire",
        }
        for i in range(count)
    ]


@pytest.mark.parametrize(("name", "ticker"), RED_FLAG_CASES)
def test_red_flag_question_answers_from_anomaly_hits_only(
    name, ticker, memory_graphs, stub_llm, fake_engines
):
    """Catches a plan top_transactions call that adds invoices and hides the anomaly hits."""
    stub = stub_llm(
        [
            plan_json(
                routes=["sql", "anomaly"],
                companies=[name],
                sql_query="top_transactions",
                limit=TOP_FIVE,
            )
        ]
    )
    hits = hits_for(ticker, SEVEN_HITS)
    fake_engines.returns["top_anomalies"] = hits
    fake_engines.returns["run_named"] = invoice_rows(ticker, TOP_FIVE)
    response = ask(memory_graphs, f"What are the 5 biggest red flags in the payments of {name}?")
    assert response.outcome == "answered"
    assert response.route == ["anomaly"]
    assert [c.id for c in response.citations] == [h.transaction_id for h in hits[:TOP_FIVE]]
    assert fake_engines.calls == [("top_anomalies", (ticker, routing.ANOMALY_TIE_FETCH), {})]
    assert len(stub.calls) == 1
    assert response.chart.title == HIT_TITLE


def test_red_flags_and_invoices_asked_together_quote_hits_then_rows(
    memory_graphs, stub_llm, fake_engines
):
    """Catches an answer that drops the asked invoices or writes them before the hits."""
    stub_llm(
        [
            plan_json(
                routes=["anomaly"],
                companies=["Apple"],
                sql_query="top_transactions",
                limit=TOP_FIVE,
            )
        ]
    )
    hits = hits_for("AAPL", SEVEN_HITS)
    rows = invoice_rows("AAPL", TOP_FIVE + 1)
    fake_engines.returns["top_anomalies"] = hits
    fake_engines.returns["run_named"] = rows
    question = "What are the red flags and the 5 largest invoices of Apple?"
    response = ask(memory_graphs, question)
    expected = [
        *[h.transaction_id for h in hits[:TOP_FIVE]],
        "top_transactions:AAPL:header",
        *[f"top_transactions:{r['txn_id']}" for r in rows[:TOP_FIVE]],
    ]
    assert response.route == ["sql", "anomaly"]
    assert [c.id for c in response.citations] == expected
    assert response.answer.endswith(" " + REST_IN_CHART)
    assert response.chart.title == INVOICE_TITLE


def test_hits_survive_the_prompt_cap_with_three_tickers_of_sql_rows(
    memory_graphs, stub_llm, fake_engines
):
    """Catches the 24-item evidence cap dropping the anomaly hits behind many SQL rows."""
    stub_llm(
        [
            plan_json(
                routes=["sql", "anomaly"],
                companies=["Apple", "Microsoft", "Tesla"],
                sql_query="top_transactions",
                limit=CAP_ROWS,
            )
        ]
    )
    fake_engines.returns["run_named"] = lambda name, params: invoice_rows(
        params["ticker"], CAP_ROWS
    )
    fake_engines.returns["top_anomalies"] = lambda ticker, fetch: hits_for(ticker, CAP_HITS)
    question = "What are the red flags and the largest invoices of Apple, Microsoft and Tesla?"
    response = ask(memory_graphs, question)
    rows = invoice_rows("AAPL", CAP_ROWS)
    expected = [
        *[h.transaction_id for h in hits_for("AAPL", CAP_HITS)[:TOP_FIVE]],
        "top_transactions:AAPL:header",
        *[f"top_transactions:{r['txn_id']}" for r in rows[:TOP_FIVE]],
        "top_transactions:MSFT:header",
        "top_transactions:TSLA:header",
    ]
    assert [c.id for c in response.citations] == expected
    assert response.answer.endswith(" " + REST_IN_CHART)


def test_anomaly_summary_header_says_it_covers_all_years(memory_graphs, stub_llm, fake_engines):
    """Catches a header that claims a period for a count the query makes over every year."""
    stub_llm(
        [
            plan_json(
                routes=["sql", "anomaly"], companies=["Microsoft"], sql_query="anomaly_summary"
            ),
        ]
    )
    summary = {"ticker": "MSFT", "flagged_count": 37, "model_version": "gnn-v1"}
    hit = TESLA_HITS[0].model_copy(
        update={"ticker": "MSFT", "invoice_date": date(2022, 5, 4), "transaction_id": "70001"}
    )
    fake_engines.returns.update({"run_named": [summary], "top_anomalies": [hit]})
    response = ask(memory_graphs, "Any red flags in Microsoft invoices for 2022?")
    header = next(c for c in response.citations if c.id.endswith(":header"))
    assert header.id == "anomaly_summary:MSFT:header"
    assert "across all years" in header.text
    assert "across all years" in response.answer


SEGMENTS = ["Services", "iPhone", "Mac", "iPad", "Wearables", "Cloud", "Retail", "Music"]
KG_FULL = nodes.KG_K
TWO_FACTS = "Apple has segments Services [E2] and iPhone [E3]."
ONE_FACT = "Apple has a Services segment [E2]."


def kg_facts(count):
    """Distinct segment facts of Apple, source kg."""
    return [
        atlas_kv.api.Fact(
            head="Apple Inc.", relation="has_segment", tail=tail, source="kg", score=0.9
        )
        for tail in SEGMENTS[:count]
    ]


def ask_kg(memory_graphs, stub_llm, fake_engines, count, draft):
    """Run a rag+kg question whose lookup returns count facts; the passage is E1, facts E2.."""
    fake_engines.returns.update({"lookup": kg_facts(count), "search": [APPLE_PASSAGE]})
    stub_llm([plan_json(routes=["kg"], companies=["Apple"]), draft])
    return ask(memory_graphs, CANNED["rag"].question)


@pytest.mark.parametrize(
    ("count", "draft", "partial"),
    [
        (KG_FULL, draft_json(TWO_FACTS), True),
        (KG_FULL - 1, draft_json(TWO_FACTS), False),
        (KG_FULL, draft_json(ONE_FACT), False),
        (KG_FULL, draft_json("", "not_found"), False),
    ],
    ids=["full_fetch_two_facts", "short_fetch", "one_fact_cited", "not_found"],
)
def test_full_kg_fetch_with_two_cited_facts_says_the_list_may_be_incomplete(
    count, draft, partial, memory_graphs, stub_llm, fake_engines
):
    """Catches a sentence added on a short fetch, for one cited fact or to a not_found reply,
    or one missing from a full fetch that cites two facts."""
    response = ask_kg(memory_graphs, stub_llm, fake_engines, count, draft)
    assert response.answer.endswith(SECTION_BREAK + KG_PARTIAL) == partial
    assert (KG_PARTIAL in response.answer) == partial
    if partial:
        assert response.outcome == "answered"
        assert [c.source for c in response.citations] == ["kg", "kg"]
