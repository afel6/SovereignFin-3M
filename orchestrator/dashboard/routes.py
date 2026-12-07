"""Read-only dashboard routes: GET /api/dashboard/<shape>, /api/dashboard/company/<ticker>, the
app page /app, the finance Console /finance, and / redirecting to /finance.

A shape is built once per app and kept in memory; a failed build is not kept, so the next
request tries again. Errors reply with one fixed line that names no value, apart from the 422
error list of a malformed ticker (type, loc and msg, never the input).
"""

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter
from fastapi import Path as PathParam
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from database.queries import QueryError
from orchestrator.api_contract import ErrorDetail
from orchestrator.dashboard import shapes

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
APP_PAGE = ROOT / "frontend" / "web" / "dist" / "index.html"
FINANCE_PAGE = ROOT / "frontend" / "finance-preview" / "index.html"
FINANCE_PATH = "/finance"
SHAPE_PATH = "/api/dashboard/{name}"
COMPANY_PATH = "/api/dashboard/company/{ticker}"
# Upper-case letters with an optional class suffix, as in the reference list (BRK-A).
TICKER_PATTERN = r"^[A-Z]{1,5}(?:-[A-Z])?$"
JSON_TYPE = "application/json"
POSTGRES_UNAVAILABLE = "Postgres unavailable"
KG_UNAVAILABLE = "Knowledge graph unavailable"
INTERNAL_ERROR = "Internal error"
UNKNOWN_COMPANY = "Unknown company"
APP_NOT_BUILT = "The app page is not built: run npm run build in frontend/web."
FINANCE_NOT_BUILT = (
    "The finance page is not built: run uv run python frontend/finance-preview/build.py."
)
ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    status: {"model": ErrorDetail} for status in (404, 500, 503)
}


def _error(status: int, text: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": text})


def _page(page: Path, not_built: str, route: str) -> Response:
    """The built page at page, read from disk on every request."""
    try:
        body = page.read_bytes()
    except FileNotFoundError:
        return _error(503, not_built)
    except OSError as exc:
        logger.error("GET %s failed: %s", route, type(exc).__name__)
        return _error(500, INTERNAL_ERROR)
    return HTMLResponse(body)


def _shape_route(name: str, reply: Callable[[str, Callable[[], dict]], Response]) -> Callable:
    def get_shape() -> Response:
        return reply(name, lambda: shapes.build_shape(name))

    return get_shape


def make_router() -> APIRouter:
    """The dashboard routes with their own in-memory cache of built shapes."""
    router = APIRouter()
    cache: dict[str, bytes] = {}

    def reply(key: str, build: Callable[[], dict]) -> Response:
        try:
            if key not in cache:  # ponytail: two first requests may both build; same bytes
                cache[key] = JSONResponse(build()).body
        except QueryError:
            return _error(503, POSTGRES_UNAVAILABLE)
        except shapes.KGUnavailableError:
            return _error(503, KG_UNAVAILABLE)
        except Exception as exc:
            logger.error("GET dashboard data failed: %s", type(exc).__name__)
            return _error(500, INTERNAL_ERROR)
        return Response(cache[key], media_type=JSON_TYPE)

    for name in shapes.SHAPE_NAMES:
        router.add_api_route(
            SHAPE_PATH.format(name=name),
            _shape_route(name, reply),
            methods=["GET"],
            name=f"dashboard_{name}",
            responses=ERROR_RESPONSES,
        )

    @router.get(COMPANY_PATH, responses=ERROR_RESPONSES)
    def dashboard_company(ticker: Annotated[str, PathParam(pattern=TICKER_PATTERN)]) -> Response:
        if ticker not in shapes.known_tickers():
            return _error(404, UNKNOWN_COMPANY)
        return reply(f"company:{ticker}", lambda: shapes.build_company(ticker))

    @router.get("/app", include_in_schema=False)
    def app_page() -> Response:
        return _page(APP_PAGE, APP_NOT_BUILT, "/app")

    @router.get(FINANCE_PATH, include_in_schema=False)
    def finance_page() -> Response:
        return _page(FINANCE_PAGE, FINANCE_NOT_BUILT, FINANCE_PATH)

    @router.get("/", include_in_schema=False)
    def front_door() -> RedirectResponse:
        return RedirectResponse(FINANCE_PATH, status_code=307)

    return router
