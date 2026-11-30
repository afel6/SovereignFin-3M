"""Read-only dashboard routes: GET /api/dashboard/<shape>, /api/dashboard/company/<ticker>, /app.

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
from fastapi.responses import HTMLResponse, JSONResponse, Response

from database.queries import QueryError
from orchestrator.api_contract import ErrorDetail
from orchestrator.dashboard import shapes

logger = logging.getLogger(__name__)

APP_PAGE = Path(__file__).resolve().parents[2] / "frontend" / "web" / "dist" / "index.html"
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
ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    status: {"model": ErrorDetail} for status in (404, 500, 503)
}


def _error(status: int, text: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": text})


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
        try:
            page = APP_PAGE.read_bytes()
        except FileNotFoundError:
            return _error(503, APP_NOT_BUILT)
        except OSError as exc:
            logger.error("GET /app failed: %s", type(exc).__name__)
            return _error(500, INTERNAL_ERROR)
        return HTMLResponse(page)

    return router
