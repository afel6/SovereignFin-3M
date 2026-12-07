"""Dashboard routes through the real app with a fake database and a tiny knowledge graph."""

import csv
import json
import logging
import re
from pathlib import Path
from typing import Any, NamedTuple

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import atlas_kv.index
from database.queries import DatabaseUnavailableError
from orchestrator.dashboard import __main__ as dash_main
from orchestrator.dashboard import routes, shapes
from orchestrator.tests.conftest import FakeEngines
from orchestrator.tests.test_dashboard_redflags import KINDS, redflag_rows

ROOT = Path(__file__).resolve().parents[2]
TICKERS_CSV = ROOT / "data_pipeline" / "reference" / "tickers.csv"
HOSTILE_TEXT = "<b>x</b> **y** [link](http://example.com)"
EVIL_HOST = {"Host": "evil.example"}
NOT_BUILT = {"detail": "The app page is not built: run npm run build in frontend/web."}
FINANCE_NOT_BUILT = {
    "detail": "The finance page is not built: run uv run python frontend/finance-preview/build.py."
}
PAGES = {"/app": ("APP_PAGE", NOT_BUILT), "/finance": ("FINANCE_PAGE", FINANCE_NOT_BUILT)}
TRIPLES = [
    ("AAPL", "operates_in_sector", "Information Technology", "s1"),
    ("AAPL", "supplied_by", "Contoso", "s2"),
    ("MSFT", "shares_vendor_with", "AAPL", "s3"),
]


def _rows(name: str, params: dict) -> list[dict[str, Any]]:
    if name in ("dash_exhibit", "dash_flag_windows"):
        return redflag_rows(name, params)
    if name == "dash_top_flags":
        return [{"txn_id": 1, "ticker": "AAPL", "vendor_name": HOSTILE_TEXT}]
    return [{"query_name": name, "ticker": params.get("ticker")}]


@pytest.fixture
def kg_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A knowledge-graph folder holding a small triples file."""
    folder = tmp_path / "kg"
    folder.mkdir()
    columns = list(zip(*TRIPLES, strict=True))
    table = pa.table(dict(zip(shapes.KG_COLUMNS, columns, strict=True)))
    pq.write_table(table, folder / atlas_kv.index.TRIPLES_FILE)
    monkeypatch.setattr(atlas_kv.index, "KG_DIR", folder)
    return folder


@pytest.fixture
def served(fake_engines: FakeEngines, kg_dir: Path, app_client: Any) -> Any:
    """The app client with every dashboard source answering from fakes."""
    fake_engines.returns["run_named"] = _rows
    return app_client


def _run_named_calls(fakes: FakeEngines) -> int:
    return sum(1 for name, _, _ in fakes.calls if name == "run_named")


@pytest.mark.parametrize("name", shapes.SHAPE_NAMES)
def test_shape_route_equals_live_shape_and_snapshot_part(served: Any, name: str) -> None:
    """A route that builds its body differently from shapes.build_shape fails."""
    reply = served.get(f"/api/dashboard/{name}")
    expected = shapes.build_shape(name)
    assert reply.status_code == 200
    assert reply.headers["content-type"].startswith("application/json")
    assert reply.json() == expected
    assert reply.json() == json.loads(dash_main.render(expected))


def test_unknown_shape_is_404_and_post_is_405(served: Any) -> None:
    """A catch-all shape route or a writable one fails."""
    assert served.get("/api/dashboard/other").status_code == 404
    assert served.post("/api/dashboard/summary").status_code == 405


@pytest.mark.parametrize("ticker", ["aapl", "AAPL1", "ABCDEF", "BRK_A", "BRK-AB"])
def test_malformed_ticker_is_422_without_echo(served: Any, ticker: str) -> None:
    """A loose ticker pattern, case folding, or an error list echoing the input fails."""
    reply = served.get(f"/api/dashboard/company/{ticker}")
    assert reply.status_code == 422
    errors = reply.json()["detail"]
    assert errors
    assert all("input" not in e and "ctx" not in e for e in errors)


def test_unknown_company_is_404_without_a_query(served: Any, fake_engines: FakeEngines) -> None:
    """A company route that queries before checking the reference list fails."""
    reply = served.get("/api/dashboard/company/ZZZZ")
    assert reply.status_code == 404
    assert reply.json() == {"detail": "Unknown company"}
    assert _run_named_calls(fake_engines) == 0


@pytest.mark.parametrize("ticker", ["AAPL", "BRK-A"])
def test_known_company_equals_live_company(served: Any, ticker: str) -> None:
    """A company body that differs from shapes.build_company fails."""
    reply = served.get(f"/api/dashboard/company/{ticker}")
    assert reply.status_code == 200
    assert reply.json() == shapes.build_company(ticker)


def test_every_reference_ticker_matches_the_pattern() -> None:
    """A pattern that rejects a company of the reference list fails."""
    with TICKERS_CSV.open(encoding="utf-8", newline="") as handle:
        tickers = [row["ticker"] for row in csv.DictReader(handle)]
    assert tickers
    assert all(re.match(routes.TICKER_PATTERN, t) for t in tickers)


@pytest.mark.parametrize("path", ["/api/dashboard/summary", "/api/dashboard/company/AAPL"])
def test_database_down_is_503_without_the_ticker(
    served: Any, fake_engines: FakeEngines, path: str
) -> None:
    """A database failure that is not one fixed 503 line fails."""
    fake_engines.returns["run_named"] = DatabaseUnavailableError("The database is unavailable.")
    reply = served.get(path)
    assert reply.status_code == 503
    assert reply.json() == {"detail": "Postgres unavailable"}


def test_missing_graph_is_503(served: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A missing knowledge-graph file that gives 500 or a path in the body fails."""
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setattr(atlas_kv.index, "KG_DIR", empty)
    reply = served.get("/api/dashboard/kg")
    assert reply.status_code == 503
    assert reply.json() == {"detail": "Knowledge graph unavailable"}


def test_unexpected_error_is_500_and_logged_once_without_message(
    served: Any, fake_engines: FakeEngines, caplog: pytest.LogCaptureFixture
) -> None:
    """A 500 that leaks the exception text, or logs it twice or not at all, fails."""
    fake_engines.returns["run_named"] = RuntimeError("password=hunter2")
    with caplog.at_level(logging.DEBUG):
        reply = served.get("/api/dashboard/company/AAPL")
    assert reply.status_code == 500
    assert reply.json() == {"detail": "Internal error"}
    assert "AAPL" not in reply.text
    errors = [
        r
        for r in caplog.records
        if r.name == "orchestrator.dashboard.routes" and r.levelno == logging.ERROR
    ]
    assert len(errors) == 1
    assert "RuntimeError" in errors[0].getMessage()
    assert "hunter2" not in errors[0].getMessage()
    assert errors[0].exc_info is None
    assert "hunter2" not in caplog.text


def test_shape_is_cached(served: Any, fake_engines: FakeEngines) -> None:
    """A route that rebuilds the shape on every request fails."""
    served.get("/api/dashboard/summary")
    after_first = _run_named_calls(fake_engines)
    assert after_first > 0
    served.get("/api/dashboard/summary")
    assert _run_named_calls(fake_engines) == after_first


def test_failed_build_is_not_kept(served: Any, fake_engines: FakeEngines) -> None:
    """A cache that keeps an error reply fails."""
    fake_engines.returns["run_named"] = DatabaseUnavailableError("The database is unavailable.")
    assert served.get("/api/dashboard/summary").status_code == 503
    fake_engines.returns["run_named"] = _rows
    assert served.get("/api/dashboard/summary").status_code == 200


def test_company_replies_are_cached_per_ticker(served: Any, fake_engines: FakeEngines) -> None:
    """One cache slot for all companies, or none, fails."""
    first = served.get("/api/dashboard/company/AAPL")
    other = served.get("/api/dashboard/company/MSFT")
    calls = _run_named_calls(fake_engines)
    assert served.get("/api/dashboard/company/AAPL").json() == first.json()
    assert served.get("/api/dashboard/company/MSFT").json() == other.json()
    assert _run_named_calls(fake_engines) == calls
    assert first.json()["ticker"] == "AAPL"
    assert other.json()["ticker"] == "MSFT"


@pytest.mark.parametrize(
    "path", ["/api/dashboard/summary", "/api/dashboard/company/AAPL", "/app", "/finance", "/"]
)
def test_foreign_host_is_400(served: Any, path: str) -> None:
    """A dashboard route or page outside the Host check fails."""
    assert served.get(path, headers=EVIL_HOST).status_code == 400


class Page(NamedTuple):
    """A built page: its route, the temporary file it is read from, its not-built reply."""

    route: str
    file: Path
    not_built: dict[str, str]


@pytest.fixture(params=sorted(PAGES))
def page(request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Page:
    """/app or /finance with its page path pointed at a temporary file."""
    attr, not_built = PAGES[request.param]
    target = tmp_path / "index.html"
    monkeypatch.setattr(routes, attr, target)
    return Page(request.param, target, not_built)


@pytest.fixture
def both_pages(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, bytes]:
    """Both pages built, each from its own temporary file with its own bytes, by route."""
    bodies = {}
    for route, (attr, _) in PAGES.items():
        target = tmp_path / f"{attr}.html"
        bodies[route] = f"<p>{route}</p>".encode()
        target.write_bytes(bodies[route])
        monkeypatch.setattr(routes, attr, target)
    return bodies


def test_page_is_served_from_the_file(served: Any, page: Page) -> None:
    """A page served as another type or with other bytes fails."""
    html = "<!doctype html><title>Dash é</title>".encode()
    page.file.write_bytes(html)
    reply = served.get(page.route)
    assert reply.status_code == 200
    assert reply.content == html
    assert reply.headers["content-type"] == "text/html; charset=utf-8"


def test_missing_page_is_503(served: Any, page: Page) -> None:
    """A missing build that gives 500, another line or a path in the body fails."""
    reply = served.get(page.route)
    assert reply.status_code == 503
    assert reply.json() == page.not_built


def test_unreadable_page_is_500_not_missing(
    served: Any, page: Page, caplog: pytest.LogCaptureFixture
) -> None:
    """A page that exists but cannot be read reported as not built, or not logged, fails."""
    page.file.mkdir()  # a folder in the page's place: reading it raises an OSError, not missing
    with caplog.at_level(logging.ERROR):
        reply = served.get(page.route)
    assert reply.status_code == 500
    assert reply.json() == {"detail": "Internal error"}
    records = [r for r in caplog.records if r.name == routes.logger.name]
    assert len(records) == 1
    # By type only: the error's repr or a traceback would name the path or its errno text.
    assert re.fullmatch(rf"GET {re.escape(page.route)} failed: [A-Za-z]+", records[0].getMessage())
    assert records[0].exc_info is None


def test_page_is_not_cached(served: Any, page: Page) -> None:
    """A page cached between two requests fails."""
    page.file.write_bytes(b"<p>one</p>")
    assert served.get(page.route).content == b"<p>one</p>"
    page.file.write_bytes(b"<p>two</p>")
    assert served.get(page.route).content == b"<p>two</p>"


def test_each_page_is_served_from_its_own_file(served: Any, both_pages: dict[str, bytes]) -> None:
    """/finance serving the app page, or /app the finance page, fails."""
    for route, body in both_pages.items():
        assert served.get(route).content == body


def test_finance_page_is_the_console_build() -> None:
    """/finance reading another file than the build output of the finance Console fails."""
    assert routes.FINANCE_PAGE == ROOT / "frontend" / "finance-preview" / "index.html"


def test_root_redirects_to_the_finance_page(
    served: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another status, an absolute or other Location, or a redirect that reads the page fails."""
    monkeypatch.setattr(routes, "FINANCE_PAGE", tmp_path / "missing.html")
    reply = served.get("/", follow_redirects=False)
    assert reply.status_code == 307
    assert reply.headers["location"] == "/finance"


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "127.0.0.1:8020", "localhost:8000"])
def test_pages_answer_a_local_host(served: Any, both_pages: dict[str, bytes], host: str) -> None:
    """A page or the redirect refused for a Host the host check allows fails."""
    headers = {"Host": host}
    for route, body in both_pages.items():
        assert served.get(route, headers=headers).content == body
    assert served.get("/", headers=headers, follow_redirects=False).status_code == 307


def test_pages_are_not_in_the_schema(app_client: Any) -> None:
    """A page or the redirect listed in the OpenAPI schema fails."""
    assert {"/", "/app", "/finance"}.isdisjoint(app_client.app.openapi()["paths"])


def test_text_is_passed_on_verbatim(served: Any) -> None:
    """Escaping, stripping or Markdown handling of stored text fails."""
    rows = served.get("/api/dashboard/redflags").json()["top_flags"]["rows"]
    assert rows[0]["vendor_name"] == HOSTILE_TEXT


def test_redflags_route_sends_the_new_fields(served: Any) -> None:
    """A red-flags reply without event months, windows, per-kind panels or the exhibit fails."""
    body = served.get("/api/dashboard/redflags").json()
    assert body["heatmap"]["month_basis"] == "event"
    assert [row["window"] for row in body["windows"]["rows"]] == ["train", "validation", "test"]
    assert set(body["top_by_kind"]) == set(KINDS)
    assert body["exhibit"]["anchor_txn_id"] == 41
    assert body["exhibit"]["threshold"] == 10000
    assert "exhibit_note" not in body


def test_only_get_routes_under_dashboard() -> None:
    """Any write method on a dashboard route fails."""
    from langgraph.checkpoint.memory import InMemorySaver

    from orchestrator.app import create_app

    app = create_app(checkpointer=InMemorySaver(), warm_up=False)
    paths = {p: m for p, m in app.openapi()["paths"].items() if p.startswith("/api/dashboard")}
    assert len(paths) == len(shapes.SHAPE_NAMES) + 1
    assert all(set(methods) == {"get"} for methods in paths.values())
