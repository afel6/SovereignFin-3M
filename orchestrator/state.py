"""Graph state, per-run context and the records the graph nodes pass to each other.

Every state value is a JSON primitive, list or dict, so any checkpointer can store it.
"""

import threading
from dataclasses import dataclass, field
from typing import Literal, TypedDict

from orchestrator.api_contract import (
    ChartValue,
    Mode,
    Outcome,
    Source,
    TraceStatus,
    TraceStepName,
)


class Evidence(TypedDict):
    """One citable item; the same text feeds the prompt, the guard and the citation."""

    id: str
    source: Source
    ticker: str | None
    text: str


class ToolResult(TypedDict):
    """What one tool node found: evidence, JSON-safe chart rows and its own warnings."""

    evidence: list[Evidence]
    rows: list[dict[str, ChartValue]]
    chart_kind: str | None  # a named query, "anomaly", or None for rag and kg
    warnings: list[str]


class SqlCall(TypedDict):
    """One named-query run with exactly the query's parameter keys."""

    name: str
    params: dict[str, str | int | float | None]


class AnomalyCall(TypedDict):
    """One top_anomalies run: `fetch` hits are read first, hits dated within the period are kept
    and at most `k` are shown; a period bound is None when the question names no year."""

    ticker: str | None
    k: int
    fetch: int
    start_date: str | None
    end_date: str | None


class DraftDict(TypedDict):
    """A draft answer before guard_out checks it."""

    outcome: Literal["answered", "not_found"]
    answer: str


class CitationDict(TypedDict):
    """A Citation as a plain dict."""

    id: str
    source: Source
    ticker: str | None
    text: str


class ChartDict(TypedDict):
    """A ChartSpec as a plain dict."""

    chart_type: Literal["bar", "line", "pie", "table"]
    title: str
    x_field: str | None
    y_fields: list[str]
    data: list[dict[str, ChartValue]]


class Result(TypedDict):
    """The reply fields an exit node decides; finish adds the route and seals it."""

    answer: str
    outcome: Outcome
    citations: list[CitationDict]
    chart: ChartDict | None
    route: list[Source]
    warnings: list[str]


class AskState(TypedDict, total=False):
    """State of one graph run; only pending_question carries over between turns."""

    question: str
    pending_question: str | None
    effective_question: str
    tickers: list[str]
    years: list[int]
    unknown_names: list[str]
    routes: list[Source]
    sql_calls: list[SqlCall]
    anomaly_calls: list[AnomalyCall]
    rag: ToolResult | None
    sql: ToolResult | None
    anomaly: ToolResult | None
    kg: ToolResult | None
    labels: dict[str, Evidence] | None
    draft: DraftDict | None
    warnings: list[str]
    result: Result | None


@dataclass(frozen=True)
class RunContext:
    """Per-run settings, never checkpointed; deadline is an absolute time.monotonic() value.

    `trace` collects (milliseconds, status) per trace step name as the graph's steps finish;
    once `cancelled` is set, the run sends no further LLM request and stops before its next step.
    """

    mode: Mode
    deadline: float
    trace: dict[TraceStepName, tuple[int, TraceStatus]] = field(
        default_factory=dict, compare=False, repr=False
    )
    cancelled: threading.Event | None = field(default=None, compare=False, repr=False)
