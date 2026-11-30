"""Builds the chart for an answered query or anomaly result."""

from __future__ import annotations

from collections.abc import Collection, Sequence

from orchestrator.api_contract import MAX_CHART_ROWS
from orchestrator.state import ChartDict, ToolResult

# The tool results a chart may show, in the order the first usable one is taken.
SOURCE_ORDER = ("sql", "anomaly")

# kind -> (chart_type, x_field, y_field, title); titles hold no digit
CHARTS: dict[str, tuple[str, str | None, str, str]] = {
    "late_payments": (
        "bar",
        "vendor_name",
        "late_count",
        "Late payments by vendor (synthetic ERP data)",
    ),
    "vendor_payments": (
        "bar",
        "vendor_name",
        "total_amount",
        "Payments by vendor (synthetic ERP data)",
    ),
    "top_transactions": ("table", None, "amount", "Largest transactions (synthetic ERP data)"),
    "company_overview": ("table", None, "total_amount", "Company overview (synthetic ERP data)"),
    "anomaly_summary": (
        "table",
        None,
        "flagged_count",
        "Flagged transactions by model (synthetic ERP data)",
    ),
    "anomaly": ("table", None, "score", "Highest anomaly scores (synthetic ERP data)"),
}


def _usable(result: ToolResult | None, cited_ids: Collection[str]) -> bool:
    return (
        result is not None
        and result["chart_kind"] in CHARTS
        and bool(result["rows"])
        and any(e["id"] in cited_ids for e in result["evidence"])
    )


def build(results: Sequence[ToolResult | None], cited_ids: Collection[str]) -> ChartDict | None:
    """Chart the first result that has rows and a cited evidence item, else return None."""
    for result in results:
        if not _usable(result, cited_ids):
            continue
        chart_type, x_field, y_field, title = CHARTS[str(result["chart_kind"])]
        return ChartDict(
            chart_type=chart_type,  # type: ignore[typeddict-item]
            title=title,
            x_field=x_field,
            y_fields=[y_field],
            data=[dict(row) for row in result["rows"][:MAX_CHART_ROWS]],
        )
    return None
