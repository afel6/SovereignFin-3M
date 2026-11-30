"""Routing decision: which tools answer a question, with which typed query settings.

The decision combines the language model's plan (or nothing when the plan failed) with keyword
rules and the linked companies. It either lists the tools to run or ends the request early.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from orchestrator import messages, numbers
from orchestrator.schemas import DEFAULT_LIMIT, Plan, QueryName, Route
from orchestrator.state import AnomalyCall, SqlCall

DB_YEARS = frozenset({2022, 2023})
KNOWN_YEARS = frozenset(range(2021, 2025))
ROUTE_ORDER: tuple[Route, ...] = ("rag", "sql", "anomaly", "kg")
DEFAULT_MIN_DAYS_LATE = 15
ANOMALY_FLAG_SCORE = 0.5
MAX_ANOMALY_K = 20
YEAR_FILTER_FETCH = 2000
ANOMALY_TIE_FETCH = 100  # first read with no period: enough to read past a top-score tie group
MAX_ANOMALY_FETCH = 8000  # more scores than any one company holds
ANOMALY_FETCH_GROWTH = 4
CLARIFY_QUERIES = frozenset({"company_overview", "vendor_payments"})

# Words that make a ranked transaction an anomaly ("the top suspicious transactions"): that
# ranking is the anomaly score, not the invoice amount.
_ANOMALY_WORD = r"(anomal\w*|suspicious|fraudulent|outliers?)"
SQL_RULES: tuple[tuple[QueryName, re.Pattern[str]], ...] = (
    ("late_payments", re.compile(r"paid late|pays? late|late payments?|overdue|past[- ]due")),
    (
        "top_transactions",
        re.compile(
            rf"(largest|biggest|top|highest) (?!{_ANOMALY_WORD} )(\w+ )?(transactions?|invoices?)"
        ),
    ),
    (
        "vendor_payments",
        re.compile(r"(vendors?|suppliers?).*(spend|spent|paid|payments?|amounts?)"),
    ),
    (
        "company_overview",
        re.compile(r"how many vendors|number of vendors|vendor count|unpaid invoices?|total spend"),
    ),
    ("anomaly_summary", re.compile(r"(how many|number of|count of).*(flagged|anomal\w*)")),
)
ANOMALY_RULE = re.compile(
    r"anomal\w*|suspicious|fraudulent (transactions?|invoices?|payments?)|outliers?|red flags?"
)
# Questions about how companies relate: sector, competitors, suppliers, shared vendors, and
# whom a company buys from.
KG_RULE = re.compile(
    r"\b(sectors?|industry|industries|competitors?|rivals?)\b"
    r"|\b(suppliers?|vendors?)\s+(of|for|to|used\s+by)\b"
    r"|(\w['’]s|\bits|\btheir)\s+(suppliers?|vendors?)\b"
    r"|\b(who|which\s+\w+)\s+suppl(y|ies)\b|\bsupplied\s+by\b"
    r"|\b(shared?|common|same)\s+(vendors?|suppliers?)\b"
    r"|\bshares?\s+(\w+\s+)?(vendors?|suppliers?)\b"
    r"|\b(buys?|bought|purchases?|purchased)\s+from\b"
)
_YEAR_PATTERN = re.compile(
    rf"(?<!\d)(?<![{numbers.CURRENCY_SIGNS}])(?<![{numbers.CURRENCY_SIGNS}] )"
    r"(19\d{2}|20\d{2})(?!\d)"
)
# "FY21", "FY'21", "Q1'22", "in '21" and "'20 to '22" name a year of this century. A quoted
# two-digit number with no year word or label before it ("the '10 largest") is no year, and
# "'10-K" names a form.
_SHORT_YEAR_PATTERN = re.compile(
    r"(?:(?<![a-z])fy ?['‘’]?"
    r"|(?:\b(?:in|for|during|since|of|from|to|through|until|by|between|and|fiscal|year)\s+"
    r"|\b(?:q[1-4]|h[12]) ?|[-–] ?)['‘’])"
    r"(\d{2})(?!\w|-[a-z](?!\w))",
    re.IGNORECASE,
)
_CURRENCY_WORD_AFTER = re.compile(
    r"\s*(?:dollars?|usd|euros?|eur|pounds?|gbp|yen|jpy)(?![a-z])", re.IGNORECASE
)
SHORT_YEAR_CENTURY = 2000

Exit = Literal["refused", "not_found", "clarify"]


@dataclass(frozen=True)
class Decision:
    """The routing outcome: an early exit with its fixed text, or the tools and their calls."""

    exit: Exit | None
    message: str
    routes: tuple[Route, ...]
    sql_calls: tuple[SqlCall, ...]
    anomaly_calls: tuple[AnomalyCall, ...]
    years: tuple[int, ...]
    warnings: tuple[str, ...]


def _reads_as_amount(match: re.Match[str], text: str, amounts: Sequence[tuple[int, int]]) -> bool:
    inside = any(start <= match.start() < end for start, end in amounts)
    return inside or _CURRENCY_WORD_AFTER.match(text, match.end()) is not None


def question_years(text: str) -> tuple[int, ...]:
    """Return the sorted, unique years named in the text.

    A four-digit 19xx or 20xx number is a year unless it is written as an amount: after a
    currency sign, or with a scale, percent, decimal part or currency word after it. "FY21",
    "FY'21" and "'21" name 2021.
    """
    folded = numbers.fold(text)
    amounts = [
        (n.start, n.start + len(n.raw)) for n in numbers.extract(folded).numbers if not n.is_year
    ]
    years = {
        int(m.group(1))
        for m in _YEAR_PATTERN.finditer(folded)
        if not _reads_as_amount(m, folded, amounts)
    }
    years |= {SHORT_YEAR_CENTURY + int(m.group(1)) for m in _SHORT_YEAR_PATTERN.finditer(folded)}
    return tuple(sorted(years))


def rule_query(text: str) -> QueryName | None:
    """Return the named query the keyword rules pick for the text, first match wins."""
    folded = text.casefold()
    for name, pattern in SQL_RULES:
        if pattern.search(folded):
            return name
    return None


def rule_routes(text: str) -> frozenset[Route]:
    """Return the tools the keyword rules call for.

    The knowledge-graph rule applies only when no SQL or anomaly rule matched, so those keep the
    routes they had before it.
    """
    routes: set[Route] = set()
    folded = text.casefold()
    if rule_query(text) is not None:
        routes.add("sql")
    if ANOMALY_RULE.search(folded):
        routes.add("anomaly")
    if not routes and KG_RULE.search(folded):
        routes.add("kg")
    return frozenset(routes)


def _exit(kind: Exit, message: str, years: tuple[int, ...], warnings: Sequence[str]) -> Decision:
    return Decision(kind, message, (), (), (), years, tuple(warnings))


def _without_amount_ranking(question: str, plan: Plan | None) -> Plan | None:
    """Drop a plan's largest-transactions query from a question about anomalies.

    When no keyword rule names a query and the anomaly rule matches, "top" or "biggest" asks for
    the highest anomaly scores, which the anomaly tool ranks; the plan's SQL part is left out.
    """
    if plan is None or plan.sql_query != "top_transactions" or rule_query(question):
        return plan
    if not ANOMALY_RULE.search(question.casefold()):
        return plan
    routes = [route for route in plan.routes if route != "sql"]
    return plan.model_copy(update={"routes": routes, "sql_query": None})


def _initial_routes(
    question: str, plan: Plan | None, rule_query_name: QueryName | None
) -> set[Route]:
    routes: set[Route] = set(plan.routes if plan else ()) | set(rule_routes(question))
    if rule_query_name or (plan and plan.sql_query):
        routes.add("sql")
    if "kg" in routes:
        routes.add("rag")
    return routes or {"rag"}


def _resolve_query(
    rule_query_name: QueryName | None, plan: Plan | None, tickers: Sequence[str]
) -> QueryName | None:
    if rule_query_name:
        return rule_query_name
    if plan and plan.sql_query:
        return plan.sql_query
    return "company_overview" if tickers else None


def _drop_unmatched_sql(
    routes: set[Route], query: QueryName | None
) -> tuple[set[Route], tuple[str, ...]]:
    if "sql" not in routes or query is not None:
        return routes, ()
    kept = routes - {"sql"}
    return kept or {"rag"}, (messages.W_NO_MATCHING_QUERY,)


def _drop_uncovered_period(
    routes: set[Route], years: tuple[int, ...]
) -> tuple[set[Route], tuple[str, ...]]:
    if all(year in DB_YEARS for year in years):
        return routes, ()
    kept = routes - {"sql", "anomaly"}
    warnings = (messages.W_PERIOD_NOT_COVERED,) if kept != routes else ()
    return kept, warnings


def _date_bounds(
    plan: Plan | None, years: tuple[int, ...]
) -> tuple[str | None, str | None, tuple[str, ...]]:
    given = [d for d in (plan.start_date, plan.end_date) if d] if plan else []
    start = plan.start_date if plan and plan.start_date and plan.start_date.year in years else None
    end = plan.end_date if plan and plan.end_date and plan.end_date.year in years else None
    counted = [d for d in (start, end) if d]
    warnings = (messages.W_DATES_IGNORED,) if len(counted) < len(given) else ()
    first = start.isoformat() if start else (f"{min(years)}-01-01" if years else None)
    last = end.isoformat() if end else (f"{max(years)}-12-31" if years else None)
    if first and last and first > last:
        first, last = last, first
    return first, last, warnings


def _sql_params(
    query: QueryName,
    ticker: str | None,
    dates: tuple[str | None, str | None],
    limit: int,
    days: int,
) -> dict[str, str | int | float | None]:
    start, end = dates
    if query == "company_overview":
        return {"ticker": ticker}
    if query == "vendor_payments":
        return {"ticker": ticker, "start_date": start, "end_date": end, "limit": limit}
    if query == "late_payments":
        return {
            "ticker": ticker,
            "start_date": start,
            "end_date": end,
            "min_days_late": days,
            "limit": limit,
        }
    if query == "top_transactions":
        return {"ticker": ticker, "start_date": start, "end_date": end, "limit": limit}
    return {"ticker": ticker, "min_score": ANOMALY_FLAG_SCORE}


def _sql_calls(
    query: QueryName,
    tickers: Sequence[str],
    dates: tuple[str | None, str | None],
    plan: Plan | None,
) -> tuple[SqlCall, ...]:
    limit = plan.limit if plan else DEFAULT_LIMIT
    days = plan.min_days_late if plan and plan.min_days_late is not None else DEFAULT_MIN_DAYS_LATE
    targets: Sequence[str | None] = tuple(tickers) or (None,)
    return tuple(
        {"name": query, "params": _sql_params(query, t, dates, limit, days)} for t in targets
    )


def _anomaly_calls(
    tickers: Sequence[str],
    plan: Plan | None,
    years: tuple[int, ...],
    dates: tuple[str | None, str | None],
) -> tuple[AnomalyCall, ...]:
    k = min(plan.limit if plan else DEFAULT_LIMIT, MAX_ANOMALY_K)
    fetch = YEAR_FILTER_FETCH if years else max(ANOMALY_TIE_FETCH, k + 1)
    start, end = dates if years else (None, None)
    targets: Sequence[str | None] = tuple(tickers) or (None,)
    return tuple(
        {"ticker": t, "k": k, "fetch": fetch, "start_date": start, "end_date": end} for t in targets
    )


def decide(question: str, plan: Plan | None, tickers: Sequence[str]) -> Decision:
    """Turn the question, the plan (None when planning failed) and tickers into a Decision."""
    if plan and plan.harmful:
        return _exit("refused", messages.REFUSED, (), ())
    plan = _without_amount_ranking(question, plan)
    rule_query_name = rule_query(question)
    routes = _initial_routes(question, plan, rule_query_name)
    query = _resolve_query(rule_query_name, plan, tickers) if "sql" in routes else None
    routes, warnings = _drop_unmatched_sql(routes, query)
    years = question_years(question)
    routes, period_warnings = _drop_uncovered_period(routes, years)
    warnings += period_warnings
    if not routes:
        return _exit("not_found", messages.PERIOD_NOT_COVERED, years, warnings)
    if "sql" in routes and query in CLARIFY_QUERIES and not tickers:
        return _exit("clarify", messages.CLARIFY, years, warnings)
    first, last, date_warnings = _date_bounds(plan, years)
    sql_calls = _sql_calls(query, tickers, (first, last), plan) if "sql" in routes and query else ()
    anomaly_calls = (
        _anomaly_calls(tickers, plan, years, (first, last)) if "anomaly" in routes else ()
    )
    if anomaly_calls and years or any("start_date" in call["params"] for call in sql_calls):
        warnings += date_warnings
    ordered = tuple(r for r in ROUTE_ORDER if r in routes)
    return Decision(None, "", ordered, sql_calls, anomaly_calls, years, warnings)
