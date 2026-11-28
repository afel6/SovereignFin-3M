"""Dashboard against the real PostgreSQL and the git-ignored knowledge-graph files."""

from pathlib import Path
from typing import Any

import pytest

from orchestrator.dashboard import __main__ as dash_main
from orchestrator.dashboard import shapes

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
