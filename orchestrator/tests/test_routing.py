"""Routing decision: keyword rules, route merging, period checks, clarify, and query calls."""

import pytest

from orchestrator import messages
from orchestrator.routing import Decision, decide, question_years, rule_query, rule_routes
from orchestrator.schemas import Plan

DEFAULT_MIN_DAYS = 15
ANOMALY_CAP = 20
YEAR_FETCH = 2000
NEUTRAL = "Describe the risk factors."
LATE_Q = "Which vendors paid late?"
VENDOR_Q = "Which vendors received payments?"


def make_plan(routes=(), **fields) -> Plan:
    """A Plan with the given routes; other fields default to a harmless plan."""
    fields.setdefault("companies", [])
    fields.setdefault("harmful", False)
    return Plan(routes=list(routes), **fields)


def sql(name: str, **params) -> dict:
    return {"name": name, "params": params}


def late(ticker="AAPL", start=None, end=None, days=DEFAULT_MIN_DAYS, limit=10) -> dict:
    return sql(
        "late_payments",
        ticker=ticker,
        start_date=start,
        end_date=end,
        min_days_late=days,
        limit=limit,
    )


def dec(
    routes=("rag",), sql_calls=(), anomaly=(), years=(), warnings=(), exit=None, message=""
) -> Decision:
    return Decision(
        exit=exit,
        message=message,
        routes=tuple(routes),
        sql_calls=tuple(sql_calls),
        anomaly_calls=tuple(anomaly),
        years=tuple(years),
        warnings=tuple(warnings),
    )


def not_found(years, warnings=(messages.W_PERIOD_NOT_COVERED,)) -> Decision:
    return dec(
        routes=(),
        years=years,
        warnings=warnings,
        exit="not_found",
        message=messages.PERIOD_NOT_COVERED,
    )


def clarify(years=()) -> Decision:
    return dec(routes=(), years=years, exit="clarify", message=messages.CLARIFY)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("FY2023 and 2022", (2022, 2023)),
        ("1899", ()),
        ("12023", ()),
        ("2022-2023", (2022, 2023)),
        ("March 15, 2023", (2023,)),
        ("2023-03-15", (2023,)),
        ("in 21 days", ()),
        ("FY2021", (2021,)),
        ("$2000", ()),
        ("$ 2000", ()),
        ("US$2000", ()),
        ("€2020", ()),
        ("£2000", ()),
        ("¥2000", ()),
        ("2050 million", ()),
        ("2000M", ()),
        ("2000%", ()),
        ("2000 bn", ()),
        ("2000.5", ()),
        ("2000 dollars", ()),
        ("2000 USD", ()),
        ("2000 Euros", ()),
        ("2000 gbp", ()),
        ("2000 yen", ()),
        ("FY21", (2021,)),
        ("fy21", (2021,)),
        ("FY 21", (2021,)),
        ("FY'21", (2021,)),
        ("in '21", (2021,)),
        ("during ’21", (2021,)),
        ("Q1'22", (2022,)),
        ("Q1 '22", (2022,)),
        ("from '20 to '22", (2020, 2022)),
        ("between '20 and '22", (2020, 2022)),
        ("'21", ()),
        ("'10 largest vendors", ()),
        ("Which were the '10 largest vendors' of Apple in 2023?", (2023,)),
        ("the '90s", ()),
        ("'215", ()),
        ("Which vendors did Apple pay more than $2000 in 2023?", (2023,)),
        ("Which vendors did Apple pay late in 2023 by more than 2000 dollars?", (2023,)),
        ("Did Apple's 2023 revenue exceed $2050 million?", (2023,)),
        ("What is in Apple's '10-K'?", ()),
        ("Apple's '10-Q filing", ()),
        ("FY21-FY22", (2021, 2022)),
        ("in '21-'22", (2021, 2022)),
        ("FY21-Q3 results", (2021,)),
        ("Apple's 2019 M&A payments", (2019,)),
    ],
)
def test_question_years(text, expected) -> None:
    """Sorted unique years; amounts and longer digit runs are not years, FY and 'yy forms are."""
    assert question_years(text) == expected


ANOMALY_RANKED_QUESTIONS = (
    "What are the top suspicious transactions for Tesla?",
    "Show the biggest anomalous invoices of Apple",
    "List the highest fraudulent transactions",
    "Show the largest outlier invoices",
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Which vendors paid late?", "late_payments"),
        ("Who pays late?", "late_payments"),
        ("Any overdue bills?", "late_payments"),
        ("List past-due items", "late_payments"),
        ("What are the largest transactions?", "top_transactions"),
        ("Show the biggest invoices", "top_transactions"),
        ("Show the top 3 transactions", "top_transactions"),
        ("Which suppliers were paid?", "vendor_payments"),
        (VENDOR_Q, "vendor_payments"),
        ("Which vendors have amounts due?", "vendor_payments"),
        ("How many vendors are there?", "company_overview"),
        ("What is the number of vendors?", "company_overview"),
        ("Give the vendor count.", "company_overview"),
        ("Are there unpaid invoices?", "company_overview"),
        ("What was the total spend?", "company_overview"),
        ("How many transactions are flagged?", "anomaly_summary"),
        ("Number of anomalies?", "anomaly_summary"),
    ],
)
def test_rule_query_positive(text, expected) -> None:
    """Each keyword rule fires on its phrase, on the casefolded question."""
    assert rule_query(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Describe the latest payment terms",
        "the top three big invoices",
        "How much was spent on suppliers?",
        "Which transactions are flagged?",
        *ANOMALY_RANKED_QUESTIONS,
    ],
)
def test_rule_query_near_miss(text) -> None:
    """Close wording that no rule matches gives None."""
    assert rule_query(text) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("How many late payments are flagged as anomalies?", "late_payments"),
        ("How many vendors were flagged?", "company_overview"),
    ],
)
def test_rule_query_first_rule_wins(text, expected) -> None:
    """When several rules match, the earlier rule in the list wins."""
    assert rule_query(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (LATE_Q, {"sql"}),
        ("Any suspicious activity?", {"anomaly"}),
        ("Any red flags?", {"anomaly"}),
        ("Any fraudulent invoices?", {"anomaly"}),
        ("ANOMALOUS behaviour?", {"anomaly"}),
        ("How many anomalies are flagged?", {"sql", "anomaly"}),
        (NEUTRAL, set()),
        ("Which transactions are flagged?", set()),
        *[(q, {"anomaly"}) for q in ANOMALY_RANKED_QUESTIONS],
    ],
)
def test_rule_routes(text, expected) -> None:
    """sql when a query rule matches, anomaly when the anomaly rule matches."""
    assert rule_routes(text) == frozenset(expected)


L23 = late(start="2023-01-01", end="2023-12-31")
TIE_FETCH = 100
NO_PERIOD = {"start_date": None, "end_date": None}
ANOM_NONE = {"ticker": None, "k": 10, "fetch": TIE_FETCH, **NO_PERIOD}
ANOM_AAPL = {"ticker": "AAPL", "k": 10, "fetch": TIE_FETCH, **NO_PERIOD}
TOP_AAPL = sql("top_transactions", ticker="AAPL", start_date=None, end_date=None, limit=10)
NO_QUERY = (messages.W_NO_MATCHING_QUERY,)
SUSPICIOUS = "Any suspicious activity?"
CANNED = make_plan(
    ["sql"], sql_query="late_payments", start_date="2023-01-01", end_date="2023-12-31"
)
ALL4 = make_plan(["kg", "anomaly", "sql", "rag"], sql_query="late_payments")
HARMFUL = make_plan(["rag", "sql"], harmful=True, sql_query="late_payments")
REFUSED = dec(routes=(), exit="refused", message=messages.REFUSED)
ALL4_DEC = dec(routes=("rag", "sql", "anomaly", "kg"), sql_calls=[late()], anomaly=[ANOM_AAPL])

MERGE_CASES = {
    "harmful_refused": (LATE_Q, HARMFUL, ["AAPL"], REFUSED),
    "canned_sql_flow": (
        "Which vendors did Apple pay late in 2023?",
        CANNED,
        ["AAPL"],
        dec(routes=("sql",), sql_calls=[L23], years=(2023,)),
    ),
    "plan_query_beats_rule": (
        LATE_Q,
        make_plan(["sql"], sql_query="top_transactions"),
        ["AAPL"],
        dec(routes=("sql",), sql_calls=[late()]),
    ),
    "union_rule_sql": (
        LATE_Q,
        make_plan(["rag"]),
        ["AAPL"],
        dec(routes=("rag", "sql"), sql_calls=[late()]),
    ),
    "union_rule_anomaly": (
        SUSPICIOUS,
        make_plan(["rag"]),
        ["AAPL"],
        dec(routes=("rag", "anomaly"), anomaly=[ANOM_AAPL]),
    ),
    "plan_sql_query_alone": (
        NEUTRAL,
        make_plan(["rag"], sql_query="top_transactions"),
        ["AAPL"],
        dec(routes=("rag", "sql"), sql_calls=[TOP_AAPL]),
    ),
    "kg_without_rag": (NEUTRAL, make_plan(["kg"]), [], dec(routes=("rag", "kg"))),
    "clarify_never_on_rag_only": (NEUTRAL, make_plan(["rag"]), [], dec()),
    "empty_plan_routes": (NEUTRAL, make_plan([]), [], dec(routes=("rag",))),
    "route_order": (NEUTRAL, ALL4, ["AAPL"], ALL4_DEC),
    "no_plan_rules_only": (
        "Which vendors paid late in 2023?",
        None,
        ["AAPL"],
        dec(routes=("sql",), sql_calls=[L23], years=(2023,)),
    ),
    "no_plan_anomaly": (SUSPICIOUS, None, [], dec(routes=("anomaly",), anomaly=[ANOM_NONE])),
    "no_matching_query": (NEUTRAL, make_plan(["sql"]), [], dec(warnings=NO_QUERY)),
    "rag_default_only_if_empty": (
        NEUTRAL,
        make_plan(["sql", "anomaly"]),
        [],
        dec(routes=("anomaly",), anomaly=[ANOM_NONE], warnings=NO_QUERY),
    ),
    "ticker_without_query": (
        NEUTRAL,
        make_plan(["sql"]),
        ["AAPL"],
        dec(routes=("sql",), sql_calls=[sql("company_overview", ticker="AAPL")]),
    ),
}


@pytest.mark.parametrize(
    ("question", "plan", "tickers", "expected"),
    list(MERGE_CASES.values()),
    ids=list(MERGE_CASES),
)
def test_decide_routes_and_calls(question, plan, tickers, expected) -> None:
    """The whole Decision matches: routes, calls, years, warnings and exit."""
    assert decide(question, plan, tickers) == expected


Q23 = "Which vendors paid late in 2023?"


@pytest.mark.parametrize(
    ("question", "dates", "bounds", "warned"),
    [
        (Q23, ("2021-01-01", "2021-12-31"), ("2023-01-01", "2023-12-31"), True),
        (Q23, ("2023-03-01", "2021-12-31"), ("2023-03-01", "2023-12-31"), True),
        (LATE_Q, ("2023-01-01", "2023-12-31"), (None, None), True),
        (Q23, ("2023-03-01", "2023-06-30"), ("2023-03-01", "2023-06-30"), False),
        (Q23, ("2023-09-01", "2023-02-01"), ("2023-02-01", "2023-09-01"), False),
        (Q23, (None, None), ("2023-01-01", "2023-12-31"), False),
        (LATE_Q, (None, None), (None, None), False),
        ("Show late payments in 2023 and 2022", (None, None), ("2022-01-01", "2023-12-31"), False),
    ],
    ids=[
        "dates_not_grounded",
        "one_bound_grounded",
        "dates_without_question_year",
        "grounded_kept",
        "reversed_swapped",
        "year_bounds",
        "no_year_open",
        "min_to_max_year",
    ],
)
def test_date_bounds(question, dates, bounds, warned) -> None:
    """Plan dates count only when their year is in the question; the warning shows once."""
    plan = make_plan(["sql"], sql_query="late_payments", start_date=dates[0], end_date=dates[1])
    got = decide(question, plan, ["AAPL"])
    assert got.sql_calls == (late(start=bounds[0], end=bounds[1]),)
    assert got.warnings == ((messages.W_DATES_IGNORED,) if warned else ())


@pytest.mark.parametrize(
    ("question", "years"),
    [
        ("Show late payments in 2019", (2019,)),
        ("Show late payments in 2021", (2021,)),
        ("Show late payments in 2024", (2024,)),
        ("Show late payments in 2022 and 2021", (2021, 2022)),
        ("Any anomalies in 2019?", (2019,)),
    ],
)
def test_db_routes_outside_db_period_are_not_found(question, years) -> None:
    """unbounded_sql_for_out_of_db_year: no sql or anomaly call for a year the data lacks."""
    assert decide(question, None, ["AAPL"]) == not_found(years)


SQL_LATE_PLAN = make_plan(["sql"], sql_query="late_payments")


def test_fiscal_year_outside_db_period_is_not_found() -> None:
    """Catches a fiscal year FY21 that is ignored, so sql runs for a year the data lacks."""
    got = decide("Which vendors did Apple pay late in FY21?", SQL_LATE_PLAN, ["AAPL"])
    assert got == not_found((2021,))
    assert got.sql_calls == ()


@pytest.mark.parametrize(
    "question",
    [
        "Which vendors did Apple pay late in 2023 by more than 2000 dollars?",
        "Which vendors did Apple pay late in 2023, more than $2000?",
    ],
)
def test_amount_is_not_a_period(question) -> None:
    """Catches an amount read as the year 2000, which would exit with the period not covered."""
    got = decide(question, SQL_LATE_PLAN, ["AAPL"])
    assert got.exit is None
    assert got.years == (2023,)
    assert got.sql_calls == (late(start="2023-01-01", end="2023-12-31"),)


PERIOD_WARN = (messages.W_PERIOD_NOT_COVERED,)
DROPPED = dec(years=(2021,), warnings=PERIOD_WARN)
KG_KEPT = dec(routes=("rag", "kg"), years=(2021,), warnings=PERIOD_WARN)


@pytest.mark.parametrize(
    ("question", "plan", "expected"),
    [
        ("Late vendor payments in 2021", make_plan(["rag", "sql"]), DROPPED),
        ("Any anomalies in 2021?", make_plan(["rag", "anomaly"]), DROPPED),
        ("Late payments in 2021", make_plan(["kg", "sql"]), KG_KEPT),
        ("Describe the risk factors in 2019.", make_plan(["rag"]), dec(years=(2019,))),
    ],
    ids=["sql_dropped", "anomaly_dropped", "kg_stays", "rag_only_no_exit_no_warning"],
)
def test_period_outside_db_on_mixed_or_rag_routes(question, plan, expected) -> None:
    """period_exit_drops_rag / rag_default_on_period_exit: rag and kg stay, sql and anomaly go."""
    assert decide(question, plan, ["AAPL"]) == expected


@pytest.mark.parametrize(
    ("question", "plan"),
    [
        ("How much did the company pay vendors?", make_plan(["sql"], sql_query="vendor_payments")),
        (NEUTRAL, make_plan(["sql"], sql_query="company_overview")),
        ("How many vendors are there?", None),
        (VENDOR_Q, None),
        (VENDOR_Q, make_plan(["rag", "sql", "anomaly"], sql_query="vendor_payments")),
    ],
)
def test_clarify_for_company_queries_without_ticker(question, plan) -> None:
    """clarify_missing: company_overview and vendor_payments need a company."""
    assert decide(question, plan, []) == clarify()


def test_out_of_db_year_vendor_question_is_not_found_not_clarify() -> None:
    """Period check comes before the clarify check."""
    plan = make_plan(["sql"], sql_query="vendor_payments")
    assert decide("Which vendors received payments in 2019?", plan, []) == not_found((2019,))


TOP_PARAMS = {"start_date": None, "end_date": None, "limit": 10}


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Show the largest transactions", sql("top_transactions", ticker=None, **TOP_PARAMS)),
        ("How many anomalies are flagged?", sql("anomaly_summary", ticker=None, min_score=0.5)),
        (LATE_Q, late(ticker=None)),
    ],
)
def test_nullable_queries_run_without_ticker(question, expected) -> None:
    assert decide(question, None, []).sql_calls == (expected,)


@pytest.mark.parametrize(
    ("question", "plan", "expected"),
    [
        ("How many vendors are there?", None, sql("company_overview", ticker="AAPL")),
        (
            "Which vendors received payments in 2023?",
            make_plan(["sql"], limit=7),
            sql(
                "vendor_payments",
                ticker="AAPL",
                start_date="2023-01-01",
                end_date="2023-12-31",
                limit=7,
            ),
        ),
    ],
    ids=["company_overview", "vendor_payments"],
)
def test_query_params_have_exactly_the_query_keys(question, plan, expected) -> None:
    assert expected in decide(question, plan, ["AAPL"]).sql_calls


def test_one_sql_call_per_ticker_in_order() -> None:
    plan = make_plan(["sql"], sql_query="late_payments")
    assert decide(NEUTRAL, plan, ["AAPL", "MSFT"]).sql_calls == (late("AAPL"), late("MSFT"))


def test_one_anomaly_call_per_ticker_in_order() -> None:
    got = decide(NEUTRAL, make_plan(["anomaly"]), ["AAPL", "MSFT"])
    assert got.anomaly_calls == (ANOM_AAPL, {**ANOM_AAPL, "ticker": "MSFT"})


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({}, late(days=DEFAULT_MIN_DAYS)),
        ({"min_days_late": 30}, late(days=30)),
        ({"min_days_late": 0}, late(days=0)),
        ({"limit": 25}, late(limit=25)),
    ],
    ids=["default", "override", "zero_kept", "limit"],
)
def test_late_payments_settings(fields, expected) -> None:
    plan = make_plan(["sql"], sql_query="late_payments", **fields)
    assert decide(NEUTRAL, plan, ["AAPL"]).sql_calls == (expected,)


@pytest.mark.parametrize(
    ("limit", "question", "k", "fetch"),
    [
        (50, NEUTRAL, ANOMALY_CAP, TIE_FETCH),
        (5, NEUTRAL, 5, TIE_FETCH),
        (5, "Anomalies in 2023", 5, YEAR_FETCH),
        (50, "Anomalies in 2022", ANOMALY_CAP, YEAR_FETCH),
    ],
    ids=["capped_no_year", "small_limit", "year_fetch", "capped_year_fetch"],
)
def test_anomaly_k_and_fetch(limit, question, k, fetch) -> None:
    """k is min(limit, 20); fetch is 2000 with a year, else 100 so a top-score tie can be read."""
    got = decide(question, make_plan(["anomaly"], limit=limit), ["AAPL"])
    (call,) = got.anomaly_calls
    assert (call["k"], call["fetch"]) == (k, fetch)
    assert got.sql_calls == ()


@pytest.mark.parametrize(
    ("question", "dates", "bounds"),
    [
        ("Anomalies in 2022", (None, None), ("2022-01-01", "2022-12-31")),
        ("Anomalies in 2023", ("2023-01-01", "2023-03-31"), ("2023-01-01", "2023-03-31")),
        ("Anomalies in 2022 and 2023", (None, None), ("2022-01-01", "2023-12-31")),
    ],
    ids=["one_year", "plan_dates_narrow", "two_years"],
)
def test_anomaly_calls_carry_the_period(question, dates, bounds) -> None:
    """Fails if the anomaly calls ignore the question's years or the plan dates inside them."""
    plan = make_plan(["anomaly"], start_date=dates[0], end_date=dates[1])
    (call,) = decide(question, plan, ["AAPL"]).anomaly_calls
    assert (call["start_date"], call["end_date"]) == bounds
    assert call["fetch"] == YEAR_FETCH


def test_dates_ignored_on_an_anomaly_only_question() -> None:
    """Fails if plan dates outside the question's years are dropped silently on anomaly calls."""
    plan = make_plan(["anomaly"], start_date="2021-01-01", end_date="2021-12-31")
    got = decide("Anomalies in 2023", plan, ["AAPL"])
    assert got.warnings == (messages.W_DATES_IGNORED,)
    assert (got.anomaly_calls[0]["start_date"], got.anomaly_calls[0]["end_date"]) == (
        "2023-01-01",
        "2023-12-31",
    )


def test_no_dates_ignored_warning_for_anomaly_without_years() -> None:
    """Fails if the warning is added when the question names no year, so no period applies."""
    plan = make_plan(["anomaly"], start_date="2021-01-01", end_date="2021-12-31")
    assert decide(NEUTRAL, plan, ["AAPL"]).warnings == ()


REDFLAG_TEMPLATE = "What are the 5 biggest red flags in the payments of {}?"
REDFLAG_CASES = [
    (REDFLAG_TEMPLATE.format("Alphabet Inc."), "GOOGL"),
    (REDFLAG_TEMPLATE.format("Comcast Corporation"), "CMCSA"),
    (REDFLAG_TEMPLATE.format("Intuit Inc."), "INTU"),
    (REDFLAG_TEMPLATE.format("Gilead Sciences, Inc."), "GILD"),
    (REDFLAG_TEMPLATE.format("Hilton Worldwide Holdings Inc."), "HLT"),
    ("What are the top 5 red flags for Apple?", "AAPL"),
    ("What are Apple's biggest anomalies?", "AAPL"),
    ("What are the most suspicious invoices of Apple?", "AAPL"),
]
TOP5_ROUTE_SETS = [["sql"], ["sql", "anomaly"], ["anomaly"], []]
RED_FLAG_LIMIT = 5


@pytest.mark.parametrize("with_ticker", [True, False], ids=["ticker", "no_ticker"])
@pytest.mark.parametrize("routes", TOP5_ROUTE_SETS, ids=["sql", "sql_anomaly", "anomaly", "none"])
@pytest.mark.parametrize(("question", "ticker"), REDFLAG_CASES)
def test_anomaly_question_ignores_plan_top_transactions(
    question, ticker, routes, with_ticker
) -> None:
    """Catches a router keeping the plan's top_transactions call on a red-flag question."""
    plan = make_plan(routes, sql_query="top_transactions", limit=RED_FLAG_LIMIT)
    tickers = [ticker] if with_ticker else []
    anomaly = {
        "ticker": ticker if with_ticker else None,
        "k": RED_FLAG_LIMIT,
        "fetch": TIE_FETCH,
        **NO_PERIOD,
    }
    assert decide(question, plan, tickers) == dec(routes=("anomaly",), anomaly=[anomaly])


def test_anomaly_question_top_transactions_keeps_rag() -> None:
    """Catches dropping the plan's rag route together with its ignored SQL part."""
    plan = make_plan(["rag", "sql"], sql_query="top_transactions", limit=RED_FLAG_LIMIT)
    got = decide(REDFLAG_CASES[0][0], plan, ["GOOGL"])
    assert got.routes == ("rag", "anomaly")
    assert got.sql_calls == ()


def test_explicit_invoice_request_keeps_sql_and_anomaly() -> None:
    """Catches the override also dropping SQL the keyword rule asks for (largest invoices)."""
    plan = make_plan(["anomaly"], sql_query="top_transactions", limit=RED_FLAG_LIMIT)
    question = "What are the red flags and the 5 largest invoices of Apple?"
    top5 = sql("top_transactions", ticker="AAPL", start_date=None, end_date=None, limit=5)
    anomaly = {"ticker": "AAPL", "k": 5, "fetch": TIE_FETCH, **NO_PERIOD}
    expected = dec(routes=("sql", "anomaly"), sql_calls=[top5], anomaly=[anomaly])
    assert decide(question, plan, ["AAPL"]) == expected


def test_other_plan_queries_kept_on_anomaly_question() -> None:
    """Catches the override dropping every plan query (late_payments) on anomaly questions."""
    plan = make_plan(["sql", "anomaly"], sql_query="late_payments")
    got = decide("Any red flags for Apple?", plan, ["AAPL"])
    assert got == dec(routes=("sql", "anomaly"), sql_calls=[late()], anomaly=[ANOM_AAPL])
