"""Dashboard data shapes: red flags, data panels, results and the knowledge graph.

Every shape comes from a read-only source, so each number on screen traces to it: the named
dash_* queries (each panel names its query and parameters), the knowledge-graph triples file
and the committed evaluation results with the claims of verify.py. The live routes and the
snapshot command build the same shapes. Text is passed on exactly as stored.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from itertools import takewhile
from pathlib import Path
from typing import Any, Literal, get_args

from database import queries
from orchestrator import entities, evidence

ShapeName = Literal["summary", "redflags", "data", "results", "kg"]
SHAPE_NAMES: tuple[ShapeName, ...] = get_args(ShapeName)
ROOT = Path(__file__).resolve().parents[2]
TOP_FLAGS_LIMIT = 100
COMPANY_ROWS_LIMIT = 10
DATA_PANELS = {
    "spend_sector_month": "dash_spend_sector_month",
    "top_vendors": "dash_top_vendors",
    "late_rate": "dash_late_rate",
    "days_to_pay": "dash_days_to_pay",
}
RESULTS_FILES = (
    "evaluation/core/results.md",
    "evaluation/rdl/results.md",
    "evaluation/retrieval/results_test.md",
    "evaluation/retrieval/intervals_test.md",
    "evaluation/kg/results.md",
)
# Relations whose two ends are a company and a company, vendor or sector; the head is a company.
KG_TAIL_TYPES = {
    "operates_in_sector": "sector",
    "supplied_by": "vendor",
    "pays_late_to": "vendor",
    "shares_vendor_with": "company",
}
NODE_PREFIXES = {"company": "c", "vendor": "v", "sector": "s"}
KG_COLUMNS = ("head", "relation", "tail", "source_id")
KG_NOT_READABLE = "The knowledge graph is not built or cannot be read."
_TABLE_SEPARATOR = re.compile(r"^\|(?:\s*:?-+:?\s*\|)+\s*$")
_CELL_BORDER = re.compile(r"(?<!\\)\|")


class KGUnavailableError(Exception):
    """The knowledge-graph triples file is missing or cannot be read; one friendly line."""


def known_tickers() -> tuple[str, ...]:
    """The tickers of the reference list, sorted: the companies the dashboard knows."""
    return tuple(sorted(company.ticker for company in entities.companies()))


def _json_value(value: object) -> object:
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return evidence.json_safe(value)


def _panel(query: str, params: Mapping[str, object] | None = None) -> dict[str, Any]:
    """One named query's rows, JSON-safe, with the query and parameters that gave them."""
    bound = dict(params or {})
    rows = queries.run_named(query, bound)
    return {
        "query": query,
        "params": bound,
        "rows": [{key: _json_value(value) for key, value in row.items()} for row in rows],
    }


def _summary() -> dict[str, Any]:
    return {"totals": _panel("dash_summary")}


def _redflags() -> dict[str, Any]:
    return {
        "heatmap": _panel("dash_flag_heatmap"),
        "top_flags": _panel("dash_top_flags", {"limit": TOP_FLAGS_LIMIT, "ticker": None}),
        "reasons": _panel("dash_flag_reasons"),
    }


def _data() -> dict[str, Any]:
    return {key: _panel(query) for key, query in DATA_PANELS.items()}


def _cells(line: str) -> list[str]:
    inner = line.strip().removeprefix("|").removesuffix("|")
    return [cell.strip() for cell in _CELL_BORDER.split(inner)]


def _is_table_start(lines: list[str], i: int) -> bool:
    follows_table = i > 0 and lines[i - 1].startswith("|")
    has_separator = i + 1 < len(lines) and _TABLE_SEPARATOR.match(lines[i + 1]) is not None
    return lines[i].startswith("|") and has_separator and not follows_table


def _tables(relative: str) -> list[dict[str, Any]]:
    """Every Markdown table of a committed results file, under the heading above it."""
    lines = (ROOT / relative).read_text(encoding="utf-8").splitlines()
    tables: list[dict[str, Any]] = []
    title = ""
    for i, line in enumerate(lines):
        if line.startswith("#"):
            title = line.lstrip("#").strip()
        elif _is_table_start(lines, i):
            body = takewhile(lambda row: row.startswith("|"), lines[i + 2 :])
            tables.append(
                {
                    "source": relative,
                    "title": title,
                    "columns": _cells(line),
                    "rows": [_cells(row) for row in body],
                }
            )
    return tables


def _results() -> dict[str, Any]:
    import verify  # the repository root holds verify.py beside this package

    claims = [{**dataclasses.asdict(c), "pending": False} for c in verify.CLAIMS]
    pending = [{**dataclasses.asdict(c), "pending": True} for c in verify.PENDING_CLAIMS]
    return {
        "claims": claims + pending,
        "tables": [table for relative in RESULTS_FILES for table in _tables(relative)],
    }


def _kg_rows() -> list[dict[str, Any]]:
    """The served triples (head, relation, tail, source_id); any read failure is one error."""
    import pyarrow.parquet as pq

    from atlas_kv import index

    try:
        table = pq.read_table(index.KG_DIR / index.TRIPLES_FILE, columns=list(KG_COLUMNS))
        rows = table.to_pylist()
    except Exception:  # a missing file, a damaged file, or text that is not UTF-8
        raise KGUnavailableError(KG_NOT_READABLE) from None
    if not all(isinstance(row[column], str) for row in rows for column in KG_COLUMNS):
        raise KGUnavailableError(KG_NOT_READABLE)
    return rows


def _node(node_id: str, kind: str, label: str, sectors: Mapping[str, str]) -> dict[str, str]:
    node = {"id": node_id, "label": label, "type": kind}
    if kind == "company" and label in sectors:
        node["sector"] = sectors[label]
    return node


def _kg() -> dict[str, Any]:
    """Nodes (one per company, vendor and sector) and one edge per triple between them."""
    rows = sorted(
        (row for row in _kg_rows() if row["relation"] in KG_TAIL_TYPES),
        key=lambda row: tuple(row[column] for column in KG_COLUMNS),
    )
    ends = [
        (("company", row["head"]), (KG_TAIL_TYPES[row["relation"]], row["tail"]), row)
        for row in rows
    ]
    labels = {
        kind: sorted({label for head, tail, _ in ends for k, label in (head, tail) if k == kind})
        for kind in NODE_PREFIXES
    }
    ids = {
        (kind, label): f"{NODE_PREFIXES[kind]}{i}"
        for kind, names in labels.items()
        for i, label in enumerate(names)
    }
    sectors = {row["head"]: row["tail"] for row in rows if row["relation"] == "operates_in_sector"}
    return {
        "nodes": [
            _node(ids[(kind, label)], kind, label, sectors)
            for kind, names in labels.items()
            for label in names
        ],
        "edges": [
            {
                "source": ids[head],
                "target": ids[tail],
                "relation": row["relation"],
                "source_ref": row["source_id"],
            }
            for head, tail, row in ends
        ],
    }


_BUILDERS: dict[str, Callable[[], dict[str, Any]]] = {
    "summary": _summary,
    "redflags": _redflags,
    "data": _data,
    "results": _results,
    "kg": _kg,
}


def build_shape(name: ShapeName, **params: object) -> dict[str, Any]:
    """Build one dashboard shape; the shapes take no parameters today, so any is an error."""
    if name not in _BUILDERS:
        raise ValueError(f"Unknown dashboard shape; expected one of {', '.join(SHAPE_NAMES)}.")
    if params:
        raise TypeError("Dashboard shapes take no parameters.")
    return _BUILDERS[name]()


def build_company(ticker: str) -> dict[str, Any]:
    """One company's detail: its figures, top flagged invoices, late payments and vendors."""
    unbounded = {"ticker": ticker, "start_date": None, "end_date": None}
    late = {**unbounded, "min_days_late": queries.LATE_MIN_DAYS, "limit": COMPANY_ROWS_LIMIT}
    return {
        "ticker": ticker,
        "company": _panel("dash_company", {"ticker": ticker}),
        "top_flags": _panel("dash_top_flags", {"limit": COMPANY_ROWS_LIMIT, "ticker": ticker}),
        "late_payments": _panel("late_payments", late),
        "vendors": _panel("vendor_payments", {**unbounded, "limit": COMPANY_ROWS_LIMIT}),
    }


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _code_version() -> str:
    from evaluation.core.runner import code_version

    return code_version()


def build_snapshot() -> dict[str, Any]:
    """Every shape, each known company's detail, the time it was made and the code version."""
    snapshot: dict[str, Any] = {name: build_shape(name) for name in SHAPE_NAMES}
    return {
        **snapshot,
        "companies": {ticker: build_company(ticker) for ticker in known_tickers()},
        "generated_at": _now(),
        "code_version": _code_version(),
    }
