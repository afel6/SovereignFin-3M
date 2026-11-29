"""Dashboard against the real PostgreSQL and the git-ignored knowledge-graph files."""

import datetime
from pathlib import Path
from typing import Any

import pytest

import rdl_engine.data
import rdl_engine.features
from database import queries
from orchestrator.dashboard import __main__ as dash_main
from orchestrator.dashboard import shapes
from orchestrator.tests.test_dashboard_redflags import KINDS, held_out

pytestmark = [pytest.mark.integration, pytest.mark.needs_data]

FIXED_TIME = "2026-01-01T00:00:00+00:00"
SUMMARY_COLUMNS = [
    "model_version",
    "scored_count",
    "flagged_count",
    "flagged_amount",
    "flagged_companies",
    "company_count",
    "txn_count",
    "total_amount",
    "first_invoice_date",
    "last_invoice_date",
    "min_score",
]


@pytest.fixture(scope="module")
def snapshot() -> dict[str, Any]:
    """One snapshot of the real sources with a constant time."""
    original = shapes._now
    shapes._now = lambda: FIXED_TIME
    try:
        return shapes.build_snapshot()
    finally:
        shapes._now = original


@pytest.mark.parametrize("path", [*(f"/api/dashboard/{n}" for n in shapes.SHAPE_NAMES)])
def test_real_shape_routes_answer_200(app_client: Any, path: str) -> None:
    """A shape that cannot be built from the real sources fails."""
    assert app_client.get(path).status_code == 200


def test_real_company_route_answers_200(app_client: Any) -> None:
    """A company detail that cannot be built from the real database fails."""
    assert app_client.get("/api/dashboard/company/AAPL").status_code == 200


def test_snapshot_is_small_and_repeatable(
    monkeypatch: pytest.MonkeyPatch, snapshot: dict[str, Any]
) -> None:
    """A snapshot over budget or with unstable bytes fails."""
    monkeypatch.setattr(shapes, "_now", lambda: FIXED_TIME)
    first = dash_main.render(snapshot)
    assert len(first) < dash_main.MAX_SNAPSHOT_BYTES
    assert dash_main.render(shapes.build_snapshot()) == first


def test_every_known_company_has_one_company_row(snapshot: dict[str, Any]) -> None:
    """A missing company or a company panel with another row count fails."""
    companies = snapshot["companies"]
    assert set(companies) == set(shapes.known_tickers())
    for ticker, detail in companies.items():
        rows = detail["company"]["rows"]
        assert len(rows) == 1
        assert rows[0]["ticker"] == ticker


def test_summary_totals_columns_in_order(snapshot: dict[str, Any]) -> None:
    """A summary row with other columns or another order fails."""
    rows = snapshot["summary"]["totals"]["rows"]
    assert len(rows) == 1
    assert list(rows[0]) == SUMMARY_COLUMNS


def test_snapshot_command_writes_a_small_file(tmp_path: Path) -> None:
    """A command that fails or writes an oversize file fails."""
    out = tmp_path / "s.json"
    assert dash_main.main(["snapshot", "--out", str(out)]) == 0
    assert 0 < out.stat().st_size < dash_main.MAX_SNAPSHOT_BYTES


def _flagged_count(snapshot: dict[str, Any]) -> int:
    return snapshot["summary"]["totals"]["rows"][0]["flagged_count"]


def _event_day(row: dict[str, Any]) -> str:
    return row["paid_on"] or row["invoice_date"]


def test_real_heatmap_counts_every_flag_by_event_month(snapshot: dict[str, Any]) -> None:
    """A heatmap that drops or double-counts a flagged invoice, or names no month basis, fails."""
    heatmap = snapshot["redflags"]["heatmap"]
    assert heatmap["month_basis"] == "event"
    assert sum(row["flagged_count"] for row in heatmap["rows"]) == _flagged_count(snapshot)


def test_real_windows_are_the_training_split(snapshot: dict[str, Any]) -> None:
    """Windows with other bounds, another order, or flags lost outside every window fail."""
    windows = snapshot["redflags"]["windows"]
    rows = windows["rows"]
    assert [row["window"] for row in rows] == ["train", "validation", "test"]
    bounds = [
        (None if w.start is None else w.start.isoformat(), w.end.isoformat())
        for w in rdl_engine.data.WINDOWS
    ]
    assert [(row["start"], row["end"]) for row in rows] == bounds
    outside = windows.get("outside", {"flagged": 0})["flagged"]
    assert sum(row["flagged"] for row in rows) + outside == _flagged_count(snapshot)


def test_real_top_by_kind(snapshot: dict[str, Any]) -> None:
    """A kind panel over 25 rows, out of order, with other kinds or a wrong total fails."""
    redflags = snapshot["redflags"]
    counts = {row["reason_kind"]: row["invoice_count"] for row in redflags["reasons"]["rows"]}
    assert set(redflags["top_by_kind"]) == set(KINDS)
    for kind, panel in redflags["top_by_kind"].items():
        rows = panel["rows"]
        assert len(rows) <= 25
        assert all(kind in row["reason_kinds"] for row in rows)
        assert rows == sorted(rows, key=lambda row: (-row["score"], row["txn_id"]))
        assert {row["total_rows"] for row in rows} <= {counts.get(kind, 0)}


def test_real_exhibit_is_the_top_split_case_of_the_test_window(snapshot: dict[str, Any]) -> None:
    """An exhibit with another anchor, rows outside its 3 days or unflagged rows dropped fails."""
    exhibit = snapshot["redflags"]["exhibit"]
    test = held_out(rdl_engine.data.WINDOWS)
    params = {"limit": queries.MAX_LIMIT, "ticker": None, "kind": "split_payment"}
    split = queries.run_named("dash_top_flags", params)
    first = next(r for r in split if test.start <= (r["paid_on"] or r["invoice_date"]) <= test.end)
    assert exhibit["anchor_txn_id"] == first["txn_id"]
    assert exhibit["threshold"] == int(rdl_engine.features.APPROVAL_THRESHOLD)
    rows = exhibit["rows"]
    anchor = next(row for row in rows if row["txn_id"] == exhibit["anchor_txn_id"])
    assert anchor["flagged"] and "split_payment" in anchor["reason_kinds"]
    assert test.start.isoformat() <= _event_day(anchor) <= test.end.isoformat()
    day = datetime.date.fromisoformat(anchor["invoice_date"])
    days = [datetime.date.fromisoformat(row["invoice_date"]) for row in rows]
    assert exhibit["window_days"] == 3
    assert all(abs((d - day).days) <= 3 for d in days)
    assert rows == sorted(rows, key=lambda row: (row["invoice_date"], row["txn_id"]))
    assert any(not row["flagged"] for row in rows)
