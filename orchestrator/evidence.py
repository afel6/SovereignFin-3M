"""Turns engine results into citable evidence, chart rows, prompt labels and citation windows."""

from __future__ import annotations

import datetime
import hashlib
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

from database.queries import QUERY_PARAMS
from orchestrator.state import Evidence

if TYPE_CHECKING:
    from atlas_kv.api import Fact
    from rag_engine.api import Passage
    from rdl_engine.api import AnomalyHit

MAX_EVIDENCE_TEXT = 4000
MAX_EVIDENCE_ITEMS = 24
MAX_SQL_ROWS = 20  # evidence rows per SQL call (all rows still go to the chart)
MAX_ROW_CHARS = 300
MAX_ANOMALY_ITEMS = 10
WINDOW_CHARS = 500
KG_ID_HEX_CHARS = 16
KG_FIELD_SEPARATOR = "\x1f"
ALL_YEARS = "across all years"
_DATE_PARAMS = frozenset({"start_date", "end_date"})
TOTAL_ROWS = "total_rows"
SCORE_DECIMALS = 8
WEEKEND_REASON = "Paid on a weekend"
ABBREVIATIONS = {"avg": "average", "max": "maximum", "min": "minimum", "txn": "transaction"}
_SCOPE_SUFFIXES = (":header", ":empty")


@dataclass(frozen=True)
class Ties:
    """Hits sharing the top anomaly score: how many, the score, and whether the count is exact."""

    count: int
    score: float
    exact: bool


def is_scope_item(evidence_id: str) -> bool:
    """Tell whether an evidence id is a query's scope line (header or empty result)."""
    return evidence_id.endswith(_SCOPE_SUFFIXES)


def fmt_value(value: object) -> str:
    """Render a database or model value as the text shown to the language model."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "none"
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return ", ".join(fmt_value(item) for item in value)
    return str(value)


def fmt_amount(amount: float) -> str:
    """Render a money amount with two decimals."""
    return f"{amount:.2f}"


def fmt_score(score: float) -> str:
    """Render an anomaly score with up to eight decimals, without trailing zeros.

    Stored scores differ in the fifth to eighth decimal, so three decimals would print distinct
    top scores alike (0.99975413 as "1.000").
    """
    return (
        f"{score:.{SCORE_DECIMALS}f}".rstrip("0").rstrip(".")
        if math.isfinite(score)
        else str(score)
    )


def _finite_or_none(number: float) -> float | None:
    return number if math.isfinite(number) else None


def json_safe(value: object) -> str | int | float | None:
    """Convert a value to a string, int, finite float or None so it can go in a JSON reply."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return _finite_or_none(value)
    if isinstance(value, Decimal):
        return _finite_or_none(float(value)) if value.is_finite() else None
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return "; ".join(fmt_value(item) for item in value)
    if isinstance(value, str):
        return value
    return str(value)


def chart_row(row: Mapping[str, object]) -> dict[str, str | int | float | None]:
    """Return a new chart row whose values are all JSON-safe."""
    return {key: json_safe(value) for key, value in row.items()}


def passages_evidence(passages: Sequence[Passage]) -> list[Evidence]:
    """Make one retrieval evidence item per passage, text cut to the evidence limit."""
    return [
        Evidence(
            id=p.context_id,
            source="rag",
            ticker=p.ticker,
            text=p.text[:MAX_EVIDENCE_TEXT],
        )
        for p in passages
    ]


def keep_tickers(passages: Sequence[Passage], tickers: Sequence[str]) -> tuple[list[Passage], bool]:
    """Keep only passages of the named companies; the flag says whether any was dropped."""
    if not tickers:
        return list(passages), False
    kept = [p for p in passages if p.ticker in tickers]
    return kept, len(kept) != len(passages)


def _scope_text(name: str, params: Mapping[str, object]) -> str:
    """The period a query covers: every year when it takes no date parameters."""
    declared = QUERY_PARAMS.get(name, frozenset())
    if not declared & _DATE_PARAMS:
        return ALL_YEARS
    return f"invoices {params.get('start_date') or 'any'} to {params.get('end_date') or 'any'}"


def without_total(rows: Sequence[Mapping[str, object]]) -> tuple[list[dict], int | None]:
    """Return new rows without the total_rows column and the total the first row carries."""
    total = rows[0].get(TOTAL_ROWS) if rows else None
    return [{k: v for k, v in row.items() if k != TOTAL_ROWS} for row in rows], total  # type: ignore[return-value]


def sql_header_text(
    name: str,
    ticker: str | None,
    params: Mapping[str, object],
    n_rows: int,
    total_rows: int | None = None,
) -> str:
    """Describe a named query's scope so the answer can state what the rows cover."""
    shown = (
        f"showing {n_rows} of {total_rows}"
        if total_rows is not None and total_rows > n_rows
        else str(n_rows)
    )
    text = f"{name} for {ticker or 'all companies'}, {_scope_text(name, params)}: {shown} rows"
    if name == "late_payments":
        text += f"; late means paid more than {params.get('min_days_late')} days after the due date"
    elif name == "anomaly_summary":
        text += f"; flagged means an anomaly score of at least {params.get('min_score')}"
    return text


def _row_ticker(ticker: str | None, row: Mapping[str, object]) -> str | None:
    row_ticker = row.get("ticker")
    return row_ticker if isinstance(row_ticker, str) and row_ticker else ticker


def sql_row_id(name: str, ticker: str | None, row: Mapping[str, object]) -> str:
    """Build the citation id of one query row."""
    if name == "company_overview":
        return f"company_overview:{fmt_value(_row_ticker(ticker, row))}"
    if name == "vendor_payments":
        return f"vendor_payments:{fmt_value(ticker)}:{fmt_value(row.get('vendor_id'))}"
    if name == "late_payments":
        return (
            f"late_payments:{fmt_value(_row_ticker(ticker, row))}:{fmt_value(row.get('vendor_id'))}"
        )
    if name == "top_transactions":
        return f"top_transactions:{fmt_value(row.get('txn_id'))}"
    if name == "anomaly_summary":
        return f"anomaly_summary:{ticker or 'all'}:{fmt_value(row.get('model_version'))}"
    raise ValueError(f"unknown query name: {name}")


def _row_label(column: str) -> str:
    return " ".join(ABBREVIATIONS.get(word, word) for word in column.split("_"))


def _row_text(row: Mapping[str, object]) -> str:
    text = "; ".join(f"{_row_label(col)} {fmt_value(v)}" for col, v in row.items())
    return text[:1].upper() + text[1:]


def sql_evidence(
    name: str,
    ticker: str | None,
    params: Mapping[str, object],
    rows: Sequence[Mapping[str, object]],
    total_rows: int | None = None,
) -> list[Evidence]:
    """Make a header item plus one item per row (first rows only); an empty result gets one item."""
    scope = f"{name}:{ticker or 'all'}"
    header = sql_header_text(name, ticker, params, len(rows), total_rows)
    if not rows:
        return [Evidence(id=f"{scope}:empty", source="sql", ticker=ticker, text=header)]
    items = [Evidence(id=f"{scope}:header", source="sql", ticker=ticker, text=header)]
    for row in rows[:MAX_SQL_ROWS]:
        text = _row_text(row)
        items.append(
            Evidence(
                id=sql_row_id(name, ticker, row),
                source="sql",
                ticker=_row_ticker(ticker, row),
                text=text[:MAX_ROW_CHARS],
            )
        )
    return items


def _reason_text(hit: AnomalyHit, reason: str) -> str:
    if reason == WEEKEND_REASON and hit.paid_on is not None:
        return f"{reason} (paid on {hit.paid_on.isoformat()})"
    return reason


def anomaly_text(hit: AnomalyHit) -> str:
    """Describe one flagged transaction, saying the score is a rank and not a probability."""
    reasons = "; ".join(_reason_text(hit, r) for r in hit.reasons) or "none listed"
    return (
        f"Transaction {hit.transaction_id} ({hit.ticker}, vendor {hit.vendor_name}, "
        f"invoice {hit.invoice_date.isoformat()}): amount {fmt_amount(hit.amount)}, "
        f"anomaly score {fmt_score(hit.score)} "
        f"(rank score, not a probability, model {hit.model_version}). Reasons: {reasons}."
    )


def _period_part(period: tuple[str | None, str | None]) -> str:
    start, end = period
    if start is None and end is None:
        return ""
    return f" with invoices {start or 'any'} to {end or 'any'}"


def _tie_item(
    hits: Sequence[AnomalyHit],
    ticker: str | None,
    period: tuple[str | None, str | None],
    ties: Ties,
) -> Evidence:
    text = (
        f"{'' if ties.exact else 'At least '}{ties.count} transactions of "
        f"{ticker or 'all companies'}{_period_part(period)} share the top anomaly score "
        f"{fmt_score(ties.score)}"
    )
    if ties.count > len(hits):
        text += f"; showing {len(hits)} by transaction id"
    return Evidence(
        id=f"anomaly:{ticker or 'all'}:header", source="anomaly", ticker=ticker, text=text + "."
    )


def anomaly_evidence(
    hits: Sequence[AnomalyHit],
    ticker: str | None,
    period: tuple[str | None, str | None],
    ties: Ties | None = None,
) -> list[Evidence]:
    """Make a tie line (when hits tie), one item per top hit, or one item saying none are stored."""
    if hits:
        items = [
            Evidence(id=h.transaction_id, source="anomaly", ticker=h.ticker, text=anomaly_text(h))
            for h in hits[:MAX_ANOMALY_ITEMS]
        ]
        return [_tie_item(hits, ticker, period, ties), *items] if ties else items
    text = f"No stored anomaly scores for {ticker or 'all companies'}{_period_part(period)}."
    return [
        Evidence(id=f"anomaly:{ticker or 'all'}:empty", source="anomaly", ticker=ticker, text=text)
    ]


def kg_evidence(facts: Sequence[Fact]) -> list[Evidence]:
    """Make one evidence item per knowledge-graph fact with a content-derived id."""
    items = []
    for f in facts:
        key = KG_FIELD_SEPARATOR.join([f.head, f.relation, f.tail, f.source])
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:KG_ID_HEX_CHARS]
        items.append(
            Evidence(
                id=f"kg:{digest}",
                source="kg",
                ticker=None,
                text=f"{f.head} {f.relation} {f.tail} (source: {f.source})",
            )
        )
    return items


def label(
    evidence: Sequence[Evidence], limit: int | None = MAX_EVIDENCE_ITEMS
) -> dict[str, Evidence]:
    """Number evidence E1..En, keeping scope items first when over the limit (None: no limit)."""
    items = list(evidence)
    if limit is not None and len(items) > limit:
        special = [i for i, e in enumerate(items) if is_scope_item(e["id"])]
        keep = set(special[:limit])
        for i in range(len(items)):
            if len(keep) >= limit:
                break
            keep.add(i)
        items = [e for i, e in enumerate(items) if i in keep]
    return {f"E{n}": e for n, e in enumerate(items, start=1)}


def window(text: str, position: int | None) -> str:
    """Cut a citation window of at most 500 characters, centred on a position when given."""
    if len(text) <= WINDOW_CHARS:
        return text
    if position is None:
        return text[:WINDOW_CHARS]
    start = min(max(position - WINDOW_CHARS // 2, 0), len(text) - WINDOW_CHARS)
    return text[start : start + WINDOW_CHARS]
